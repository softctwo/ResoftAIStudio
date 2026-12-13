const { BrowserWindow, session } = require('electron')
const path = require('node:path')
const { realpathSync } = require('node:fs')
const { pathToFileURL } = require('node:url')
const { readProfiles, updateProfiles, probeTeam } = require('./endpoints.cjs')

function showExisting(win) {
  if (!win || win.isDestroyed()) return false
  if (win.isMinimized()) win.restore()
  win.show()
  win.focus()
  return true
}

function hub({ directory, active, local, remote }) {
  let center,
    acting = false,
    warning = ''
  // Canonicalize an 8.3 parent path before Chromium resolves local asset URLs.
  const base = realpathSync.native(__dirname)
  const url = pathToFileURL(path.join(base, 'hub.html')).href
  const required = new Set([
    url,
    pathToFileURL(path.join(base, 'hub.css')).href,
    pathToFileURL(path.join(base, '../dist/mark.svg')).href,
  ])
  const audits = session.fromPartition('regpilot-check-team', { cache: false })
  const ui = session.fromPartition('regpilot-address-book', { cache: false })
  for (const ses of [audits, ui]) {
    ses.setPermissionRequestHandler((_, __, done) => done(false))
    ses.setPermissionCheckHandler(() => false)
    ses.on('will-download', (e) => e.preventDefault())
  }
  ui.webRequest.onBeforeRequest((d, callback) => callback({ cancel: !required.has(d.url) }))
  let probeURL = ''
  audits.webRequest.onBeforeRequest((d, callback) =>
    callback({ cancel: d.method !== 'GET' || d.url !== probeURL }),
  )
  audits.webRequest.onBeforeSendHeaders((d, callback) => {
    const requestHeaders = Object.fromEntries(
      Object.entries(d.requestHeaders).filter(
        ([name]) => !['authorization', 'cookie'].includes(name.toLowerCase()),
      ),
    )
    callback({ cancel: d.url !== probeURL, requestHeaders })
  })
  async function check(origin) {
    try {
      return await probeTeam(origin, (input, init) => {
        probeURL = input
        return audits.fetch(input, init)
      })
    } finally {
      probeURL = ''
    }
  }
  function status() {
    const saved = readProfiles(directory)
    const snapshot = { ...saved, active: [...active()], warning }
    warning = ''
    return snapshot
  }
  async function invoke(op, data = {}, parent) {
    if (op === 'list') return status()
    if (acting) throw Error('正在处理其他连接操作，请稍后再试。')
    acting = true
    try {
      if (op === 'local') {
        await local()
        if (!parent.isDestroyed()) parent.close()
        return {}
      }
      if (op === 'test') return await check(data.origin)
      if (op === 'connect') {
        const row = readProfiles(directory).profiles.find((p) => p.id === data.id)
        if (!row) throw Error('未找到此地址，请重新选择。')
        if (!active().has(row.origin)) await check(row.origin)
        if (parent.isDestroyed()) return {}
        await remote(row)
        if (!parent.isDestroyed()) parent.close()
        return {}
      }
      updateProfiles(directory, op, data, active())
      return status()
    } finally {
      acting = false
    }
  }
  async function open(initialWarning = '') {
    if (showExisting(center)) {
      if (initialWarning) center.webContents.send('regpilot:notice', initialWarning)
      return
    }
    warning = initialWarning
    const win = new BrowserWindow({
      title: 'RegPilot · 连接中心',
      width: 875,
      height: 660,
      minWidth: 680,
      minHeight: 520,
      show: false,
      backgroundColor: '#f6f8fc',
      webPreferences: {
        session: ui,
        sandbox: true,
        contextIsolation: true,
        nodeIntegration: false,
        devTools: false,
        webviewTag: false,
        preload: path.join(__dirname, 'hub-preload.cjs'),
      },
    })
    center = win
    const contents = win.webContents
    contents.setWindowOpenHandler(() => ({ action: 'deny' }))
    for (const event of ['will-navigate', 'will-redirect', 'will-attach-webview'])
      contents.on(event, (e) => e.preventDefault())
    contents.ipc.handle('regpilot:address-book', async (e, op, data) => {
      if (
        win.isDestroyed() ||
        e.sender !== contents ||
        !e.senderFrame ||
        e.senderFrame !== contents.mainFrame ||
        e.senderFrame.url !== url
      )
        return { error: '此页面不可访问连接中心。' }
      try {
        return { ok: true, value: await invoke(op, data, win) }
      } catch (err) {
        return { error: err.message || '连接操作未完成。' }
      }
    })
    win.on('closed', () => {
      if (center === win) center = null
    })
    win.once('ready-to-show', () => win.show())
    try {
      await win.loadURL(url)
    } catch {
      if (!win.isDestroyed()) win.destroy()
      throw Error('连接中心页面不完整，请重新安装桌面端。')
    }
  }
  function activeChanged() {
    if (center && !center.isDestroyed()) center.webContents.send('regpilot:active-changed')
  }
  return { open, activeChanged }
}

module.exports = { hub, showExisting }
