const { app, BrowserWindow, dialog, Menu, session, shell } = require('electron')
const { randomUUID } = require('node:crypto')
const { readProfiles } = require('./endpoints.cjs')
const { hub, showExisting } = require('./hub.cjs')
const { spawn } = require('node:child_process')
const fs = require('node:fs')
const path = require('node:path')
const { createInterface } = require('node:readline')
const { bindLibrary } = require('./reference-window.cjs')
const {
  allowedApiFrame,
  localOptions,
  pythonPath,
  remoteConnection,
  requestHeaders,
  trustedURL,
} = require('./connection.cjs')
const { copyModel } = require('./bundled-model.cjs')
const { bindVault, currentWorkspace } = require('./workspaces.cjs')
const { bindOCR } = require('./ocr.cjs')
const { bindPreferences } = require('./preferences.cjs')

const root = path.resolve(__dirname, '..')
const title = '睿报 · RegPilot'
app.setName('RegPilot')
const userData = path.resolve(process.env.RESOFT_DESKTOP_DIR || path.join(app.getPath('appData'), 'RegPilot'))
fs.mkdirSync(userData, { recursive: true, mode: 0o700 })
app.setPath('userData', userData)

let win, sandbox, localConn, loading, center
const teams = new Map()
let vaultActive = () => false
let quitting = false
let failed = false

function fatal(message) {
  if (quitting || failed) return
  failed = true
  dialog.showErrorBox(title, message)
  app.quit()
}

async function startLocal() {
  if (!fs.existsSync(path.join(root, 'dist/index.html'))) {
    throw Error('未找到客户端页面。请运行 npm run build 后再启动。')
  }
  const { directory: base, token } = localOptions(process.env, userData)
  const space = await currentWorkspace(userData, base, !!process.env.RESOFT_DATA_DIR, dialog)
  if (!space) return null
  const { directory } = space
  const python = pythonPath(process.env, app.isPackaged ? process.resourcesPath : null)
  fs.mkdirSync(directory, { recursive: true, mode: 0o700 })
  const env = { ...process.env, RESOFT_TOKEN: token, RESOFT_DATA_DIR: directory }
  if (app.isPackaged && !env.RESOFT_MODEL && !env.RESOFT_OLLAMA_PORT && !env.RESOFT_MODELS_DIR) {
    const dest = path.join(userData, 'models')
    if (copyModel(path.join(process.resourcesPath, 'models'), dest)) env.RESOFT_MODELS_DIR = dest
  }
  const child = spawn(
    python,
    [
      '-B',
      '-Es',
      '-X',
      'utf8',
      '-u',
      '-m',
      'server.app',
      '--port',
      '0',
      '--host',
      '127.0.0.1',
      '--parent-pipe',
    ],
    {
      cwd: root,
      windowsHide: true,
      stdio: ['pipe', 'pipe', 'inherit'],
      env,
    },
  )
  child.stdin.on('error', () => {}) // An exiting child may close its read end first.
  sandbox = child
  // Only use the port assigned to our own child after bind. Do not scan ports or
  // connect to an existing service that happens to be running on localhost.
  const port = await new Promise((resolve, reject) => {
    const timeout = setTimeout(() => reject(Error('本机沙箱启动超时。')), 20000)
    const lines = createInterface({ input: child.stdout })
    lines.on('line', (line) => {
      const match = /^RESOFT_READY (\d+)$/.exec(line)
      if (!match || +match[1] < 1 || +match[1] > 65535) return
      clearTimeout(timeout)
      resolve(match[1])
    })
    child.once('error', () => {
      clearTimeout(timeout)
      reject(Error('无法启动本机沙箱。请检查 Python 路径和执行权限。'))
    })
    child.once('exit', () => {
      clearTimeout(timeout)
      const error = Error('本机沙箱已退出，请检查 Python 环境和数据目录权限。')
      reject(error)
      if (child !== sandbox || quitting) return
      sandbox = null
      if (localConn) {
        localConn = null
        const old = win
        void center.open(error.message).catch((e) => fatal(e.message))
        if (old && !old.isDestroyed()) old.destroy()
      }
    })
  })
  const origin = 'http://127.0.0.1:' + port
  const reply = await fetch(origin + '/api/health', {
    headers: { Authorization: 'Bearer ' + token },
    signal: AbortSignal.timeout(5000),
    redirect: 'error',
  }).catch(() => null)
  if (!reply?.ok || child !== sandbox) throw Error('无法连接本机沙箱，请检查启动日志。')
  await reply.body?.cancel()
  return { origin, token, space, python }
}

function secureSession(conn, contents, references) {
  const isolated = session.fromPartition('regpilot-' + randomUUID(), { cache: false })
  const { origin } = conn
  const isTrusted = (url) => trustedURL(url, origin, true)
  const permission = (contents, name) =>
    name === 'clipboard-sanitized-write' && !!contents && trustedURL(contents.getURL(), origin)
  isolated.setPermissionCheckHandler(permission)
  isolated.setPermissionRequestHandler((contents, name, callback) => callback(permission(contents, name)))
  isolated.webRequest.onBeforeRequest((details, callback) => {
    const image = details.resourceType === 'image' && details.url.startsWith('data:image/')
    const embedded =
      details.resourceType === 'subFrame' && ['about:srcdoc', 'about:blank'].includes(details.url)
    callback({ cancel: !image && !embedded && !isTrusted(details.url) })
  })
  isolated.webRequest.onBeforeSendHeaders({ urls: ['http://*/*', 'https://*/*'] }, (details, callback) => {
    // Sandboxed previews and other frames never receive API credentials.
    if (
      new URL(details.url).pathname.startsWith('/api/') &&
      !allowedApiFrame(details, contents(), references, origin)
    ) {
      return callback({ cancel: true })
    }
    callback(requestHeaders(details, conn))
  })
  isolated.on('will-download', (event, item) => {
    if (!isTrusted(item.getURL())) return event.preventDefault()
    item.setSaveDialogOptions({
      title: '导出项目文件',
      defaultPath: path.join(app.getPath('downloads'), path.basename(item.getFilename())),
    })
  })
  return isolated
}

function setMenus() {
  Menu.setApplicationMenu(
    Menu.buildFromTemplate([
      ...(process.platform === 'darwin'
        ? [
            {
              label: 'RegPilot',
              submenu: [
                { label: '关于 RegPilot', role: 'about' },
                { type: 'separator' },
                { label: '隐藏 RegPilot', role: 'hide' },
                { label: '退出 RegPilot', role: 'quit' },
              ],
            },
          ]
        : []),
      ...(center
        ? [
            {
              label: '工作空间',
              submenu: [
                {
                  label: '连接中心',
                  accelerator: 'CmdOrCtrl+Shift+J',
                  click: () => center.open().catch((e) => dialog.showErrorBox(title, e.message)),
                },
                {
                  label: '本机工作台',
                  click: () =>
                    openLocal().catch((e) =>
                      center.open(e.message).catch((err) => dialog.showErrorBox(title, err.message)),
                    ),
                },
              ],
            },
          ]
        : []),
      {
        label: '编辑',
        submenu: [
          { label: '撤销', role: 'undo' },
          { label: '重做', role: 'redo' },
          { type: 'separator' },
          { label: '剪切', role: 'cut' },
          { label: '复制', role: 'copy' },
          { label: '粘贴', role: 'paste' },
          { label: '全选', role: 'selectAll' },
        ],
      },
      {
        label: '视图',
        submenu: [
          { label: '刷新工作台', role: 'reload' },
          { type: 'separator' },
          { label: '实际大小', role: 'resetZoom' },
          { label: '放大', role: 'zoomIn' },
          { label: '缩小', role: 'zoomOut' },
          { label: '切换全屏', role: 'togglefullscreen' },
        ],
      },
      {
        label: '窗口',
        submenu: [
          { label: '最小化', role: 'minimize' },
          { label: '关闭窗口', role: 'close' },
        ],
      },
    ]),
  )
}

async function makeWindow(conn, local) {
  if (quitting) return
  let contents
  const references = new Set()
  const storage = secureSession(conn, () => contents, references)
  let libraryOCR
  const caption = local ? title + ' · 本机工作台' : title + ' · ' + new URL(conn.origin).host
  const view = new BrowserWindow({
    title: caption,
    show: false,
    width: 1440,
    height: 940,
    minWidth: 880,
    minHeight: 620,
    backgroundColor: '#ffffff',
    webPreferences: {
      session: storage,
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      devTools: false,
      webviewTag: false,
      ...(local && { preload: path.join(__dirname, 'preload.cjs') }),
    },
  })
  contents = view.webContents
  // The native title always identifies the destination, even when page JS sets a title.
  view.on('page-title-updated', (e) => e.preventDefault())
  if (local) {
    win = view
    contents.ipc.handle('regpilot:open-center', async (event) => {
      const frame = event.senderFrame
      if (
        event.sender !== contents ||
        !frame ||
        frame !== contents.mainFrame ||
        frame.url !== conn.origin + '/'
      )
        return { ok: false }
      try {
        await center.open()
        return { ok: true }
      } catch (e) {
        return { ok: false, error: e.message }
      }
    })
    const helper = app.isPackaged
      ? path.join(path.dirname(process.execPath), 'RegPilotOCR')
      : path.join(__dirname, 'release', 'RegPilotOCR')
    const ocr = process.platform === 'darwin' && fs.existsSync(helper)
    bindPreferences(win.webContents, conn.origin, userData, ocr)
    if (ocr) {
      bindOCR(win.webContents, conn.origin, helper)
      libraryOCR = helper
    }
    vaultActive = bindVault({
      win: view,
      origin: conn.origin,
      appRoot: root,
      python: conn.python,
      space: conn.space,
      userData,
      dialog,
      shell,
    })
    view.on('close', (event) => {
      if (vaultActive()) event.preventDefault()
    })
  } else teams.set(conn.origin, view)
  bindLibrary(view, conn.origin, storage, references, libraryOCR, caption)
  contents.on('will-attach-webview', (e) => e.preventDefault())
  const restrict = (event, url) => {
    if (!trustedURL(url, conn.origin) || new URL(url).pathname.startsWith('/api/')) event.preventDefault()
  }
  contents.on('will-navigate', restrict)
  contents.on('will-redirect', restrict)
  contents.on('render-process-gone', () => {
    if (quitting || view.isDestroyed()) return
    if (!center) return fatal('远程窗口异常退出。请重新启动应用。')
    void center.open('工作台窗口异常退出，请重新打开。').catch((e) => fatal(e.message))
    view.destroy()
  })
  view.once('ready-to-show', () => {
    if (!view.isDestroyed()) view.show()
  })
  view.on('closed', () => {
    if (view === win) win = null
    if (teams.get(conn.origin) === view) {
      teams.delete(conn.origin)
      center?.activeChanged()
    }
    storage.webRequest.onBeforeSendHeaders(null)
    storage.webRequest.onBeforeRequest(null)
    storage.removeAllListeners('will-download')
    void storage.clearStorageData().catch(() => {})
    void storage.closeAllConnections().catch(() => {})
  })
  try {
    await view.loadURL(conn.origin + '/')
    if (view.isDestroyed()) throw Error()
    view.setTitle(caption)
  } catch {
    if (!view.isDestroyed()) view.destroy()
    throw Error(local ? '无法加载本机工作台。' : '无法加载远程工作台。请检查服务地址、网络和 HTTPS 证书。')
  }
}

async function openLocal() {
  if (loading) return loading
  if (showExisting(win)) return
  loading = (async () => {
    if (!localConn) {
      try {
        localConn = await startLocal()
        if (!localConn) throw Error('已取消启动本机工作区。')
      } catch (e) {
        if (sandbox && !sandbox.killed) sandbox.kill()
        sandbox = null
        throw e
      }
    }
    await makeWindow(localConn, true)
  })()
  try {
    await loading
  } finally {
    loading = null
  }
}

async function launch() {
  const remote = remoteConnection(process.env)
  delete process.env.RESOFT_TOKEN
  if (remote) {
    setMenus()
    await makeWindow(remote, false)
    return
  }
  center = hub({
    directory: userData,
    active: () => new Set(teams.keys()),
    local: openLocal,
    remote: async (row) => {
      if (!showExisting(teams.get(row.origin))) await makeWindow({ origin: row.origin }, false)
    },
  })
  setMenus()
  try {
    if (readProfiles(userData).chooser) return center.open()
    await openLocal()
  } catch (e) {
    await center.open(e.message)
  }
}

if (!app.requestSingleInstanceLock()) {
  app.quit()
} else {
  app.on('second-instance', () => {
    showExisting(BrowserWindow.getFocusedWindow() || BrowserWindow.getAllWindows()[0])
  })
  app.on('window-all-closed', () => app.quit())
  app.on('before-quit', (event) => {
    if (vaultActive()) return event.preventDefault()
    quitting = true
    if (sandbox && sandbox.exitCode == null && !sandbox.killed) {
      const child = sandbox
      if (process.platform === 'win32') {
        // On Windows kill() terminates immediately. Let the service close SQLite and its model.
        event.preventDefault()
        if (child.stdin.writableEnded) return
        const timeout = setTimeout(() => {
          if (child.exitCode === null && !child.killed) child.kill()
        }, 15000)
        child.once('exit', () => {
          clearTimeout(timeout)
          sandbox = null
          app.quit()
        })
        child.stdin.end()
      } else child.kill()
    }
  })
  for (const event of ['SIGINT', 'SIGTERM']) process.once(event, () => app.quit())
  app
    .whenReady()
    .then(launch)
    .catch((error) => fatal(error.message))
}
