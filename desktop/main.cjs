const { app, BrowserWindow, dialog, Menu, session, shell } = require('electron')
const { spawn } = require('node:child_process')
const fs = require('node:fs')
const path = require('node:path')
const { createInterface } = require('node:readline')
const { localOptions, pythonPath, remoteConnection, requestHeaders, trustedURL } = require('./connection.cjs')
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

let win, sandbox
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
  const python = pythonPath(process.env)
  fs.mkdirSync(directory, { recursive: true, mode: 0o700 })
  const env = { ...process.env, RESOFT_TOKEN: token, RESOFT_DATA_DIR: directory }
  if (app.isPackaged && !env.RESOFT_MODEL && !env.RESOFT_OLLAMA_PORT && !env.RESOFT_MODELS_DIR) {
    const dest = path.join(userData, 'models')
    if (copyModel(path.join(process.resourcesPath, 'models'), dest)) env.RESOFT_MODELS_DIR = dest
  }
  sandbox = spawn(python, ['-B', '-Es', '-u', '-m', 'server.app', '--port', '0', '--host', '127.0.0.1'], {
    cwd: root,
    windowsHide: true,
    stdio: ['ignore', 'pipe', 'inherit'],
    env,
  })
  // Only use the port assigned to our own child after bind. Do not scan ports or
  // connect to an existing service that happens to be running on localhost.
  const port = await new Promise((resolve, reject) => {
    const timeout = setTimeout(() => reject(Error('本机沙箱启动超时。')), 20000)
    const lines = createInterface({ input: sandbox.stdout })
    lines.on('line', (line) => {
      const match = /^RESOFT_READY (\d+)$/.exec(line)
      if (!match || +match[1] < 1 || +match[1] > 65535) return
      clearTimeout(timeout)
      resolve(match[1])
    })
    sandbox.once('error', () => {
      clearTimeout(timeout)
      reject(Error('无法启动本机沙箱。请检查 Python 路径和执行权限。'))
    })
    sandbox.once('exit', () => {
      clearTimeout(timeout)
      fatal('本机沙箱已退出。请检查 Python 环境和数据目录权限后重新启动。')
    })
  })
  const origin = 'http://127.0.0.1:' + port
  const reply = await fetch(origin + '/api/health', {
    headers: { Authorization: 'Bearer ' + token },
    signal: AbortSignal.timeout(5000),
    redirect: 'error',
  }).catch(() => null)
  if (!reply?.ok) throw Error('无法连接本机沙箱，请检查启动日志。')
  await reply.body?.cancel()
  return { origin, token, space, python }
}

function secureSession(conn) {
  const isolated = session.fromPartition('regpilot', { cache: false })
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
      (!win || details.frame !== win.webContents.mainFrame || details.initiatorOrigin !== origin)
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

async function launch() {
  const remote = remoteConnection(process.env)
  delete process.env.RESOFT_TOKEN
  const conn = remote || (await startLocal())
  if (!conn) return app.quit()
  if (quitting) return
  setMenus()
  win = new BrowserWindow({
    title,
    show: false,
    width: 1440,
    height: 940,
    minWidth: 880,
    minHeight: 620,
    backgroundColor: '#ffffff',
    webPreferences: {
      session: secureSession(conn),
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      devTools: false,
      webviewTag: false,
      ...(!remote && { preload: path.join(__dirname, 'preload.cjs') }),
    },
  })
  if (!remote) {
    const helper = app.isPackaged
      ? path.join(path.dirname(process.execPath), 'RegPilotOCR')
      : path.join(__dirname, 'release', 'RegPilotOCR')
    const ocr = process.platform === 'darwin' && fs.existsSync(helper)
    bindPreferences(win.webContents, conn.origin, userData, ocr)
    if (ocr) bindOCR(win.webContents, conn.origin, helper)
    vaultActive = bindVault({
      win,
      origin: conn.origin,
      appRoot: root,
      python: conn.python,
      space: conn.space,
      userData,
      dialog,
      shell,
    })
    win.on('close', (event) => {
      if (vaultActive()) event.preventDefault()
    })
  }
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  win.webContents.on('will-attach-webview', (event) => event.preventDefault())
  const restrict = (event, url) => {
    if (!trustedURL(url, conn.origin) || new URL(url).pathname.startsWith('/api/')) event.preventDefault()
  }
  win.webContents.on('will-navigate', restrict)
  win.webContents.on('will-redirect', restrict)
  win.webContents.on('render-process-gone', () => fatal('工作台页面已关闭，请重新启动应用。'))
  win.once('ready-to-show', () => win.show())
  win.on('closed', () => {
    win = null
  })
  try {
    await win.loadURL(conn.origin + '/')
  } catch {
    fatal(remote ? '无法加载远程工作台。请检查服务地址、网络和 HTTPS 证书。' : '无法加载本机工作台。')
  }
}

if (!app.requestSingleInstanceLock()) {
  app.quit()
} else {
  app.on('second-instance', () => {
    if (win?.isMinimized()) win.restore()
    win?.show()
    win?.focus()
  })
  app.on('window-all-closed', () => app.quit())
  app.on('before-quit', (event) => {
    if (vaultActive()) return event.preventDefault()
    quitting = true
    if (sandbox && sandbox.exitCode == null && !sandbox.killed) sandbox.kill()
  })
  for (const event of ['SIGINT', 'SIGTERM']) process.once(event, () => app.quit())
  app
    .whenReady()
    .then(launch)
    .catch((error) => fatal(error.message))
}
