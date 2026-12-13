// Loaded only in the local standalone library with the native OCR helper installed.
const { ipcRenderer, contextBridge } = require('electron')
if (
  process.isMainFrame &&
  location.protocol === 'http:' &&
  location.hostname === '127.0.0.1' &&
  location.pathname === '/references.html'
) {
  contextBridge.exposeInMainWorld('regpilotOCR', {
    page: (bytes) => ipcRenderer.invoke('regpilot:ocr', bytes),
  })
}
