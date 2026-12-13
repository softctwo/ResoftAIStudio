// The library shares only its owning session. Never accept arbitrary popup options or a window.opener.
const { BrowserWindow, dialog } = require('electron')
const path = require('node:path')
const { referencePage } = require('./connection.cjs')
const { bindOCR } = require('./ocr.cjs')
const { showExisting } = require('./hub.cjs')

function bindLibrary(owner, origin, storage, references, helper, caption) {
  const contents = owner.webContents
  async function launch(url) {
    if (owner.isDestroyed() || !referencePage(url, origin)) return
    for (const existing of references) {
      if (!existing.isDestroyed() && existing.webContents.getURL() === url && showExisting(existing)) return
    }
    if (references.size >= 8) throw Error('已打开八个知识库窗口，请先关闭暂时不用的窗口。')
    const title = '专业知识库 · ' + caption
    const window = new BrowserWindow({
      title,
      show: false,
      width: 1260,
      height: 880,
      minWidth: 800,
      minHeight: 600,
      backgroundColor: '#f6f8fc',
      webPreferences: {
        session: storage,
        sandbox: true,
        contextIsolation: true,
        nodeIntegration: false,
        devTools: false,
        webviewTag: false,
        ...(helper && { preload: path.join(__dirname, 'reference-preload.cjs') }),
      },
    })
    references.add(window)
    window.on('closed', () => references.delete(window))
    window.on('page-title-updated', (e) => e.preventDefault())
    const page = window.webContents
    if (helper) bindOCR(page, origin, helper)
    page.setWindowOpenHandler(() => ({ action: 'deny' }))
    page.on('will-attach-webview', (event) => event.preventDefault())
    page.on('will-navigate', (event, next) => {
      if (referencePage(next, origin)) return
      event.preventDefault()
      if (next === origin + '/') {
        window.close()
        showExisting(owner)
      }
    })
    page.on('will-redirect', (event) => event.preventDefault())
    page.on('render-process-gone', () => {
      if (!window.isDestroyed()) window.destroy()
    })
    window.once('ready-to-show', () => {
      if (!window.isDestroyed()) window.show()
    })
    try {
      await window.loadURL(url)
    } catch {
      if (window.isDestroyed()) return
      window.destroy()
      throw Error('无法打开知识库，请检查当前沙箱服务版本。')
    }
  }
  contents.setWindowOpenHandler(({ url }) => {
    if (contents.getURL() === origin + '/' && referencePage(url, origin)) {
      void launch(url).catch((e) => {
        if (!owner.isDestroyed()) dialog.showErrorBox('专业知识库', e.message)
      })
    }
    return { action: 'deny' }
  })
  owner.on('closed', () => {
    for (const window of references) if (!window.isDestroyed()) window.destroy()
    references.clear()
  })
}
module.exports = { bindLibrary }
