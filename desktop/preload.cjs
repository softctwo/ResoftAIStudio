// Isolated preload for local windows only. No raw IPC or file APIs are exposed
// to page scripts. All IPC is additionally scoped and validated in the main process.
const { ipcRenderer, contextBridge } = require('electron')

if (process.isMainFrame && location.protocol === 'http:' && location.hostname === '127.0.0.1') {
  // No raw IPC or filesystem access. Only the signed local client registers the OCR handler.
  if (ipcRenderer.sendSync('regpilot:preferences', 'ocrAvailable') === true)
    contextBridge.exposeInMainWorld('regpilotOCR', {
      page: (bytes) => ipcRenderer.invoke('regpilot:ocr', bytes),
    })
  contextBridge.exposeInMainWorld('regpilotConnections', {
    open: () => ipcRenderer.invoke('regpilot:open-center'),
  })
  contextBridge.exposeInMainWorld('regpilotVault', {
    run: (op, password) => ipcRenderer.invoke('regpilot:vault', op, password),
    workspaces: () => ipcRenderer.invoke('regpilot:vault', 'list'),
    select: (id) => ipcRenderer.invoke('regpilot:vault', 'select', id),
    reveal: (id) => ipcRenderer.invoke('regpilot:vault', 'reveal', id),
    subscribe: (notify) => {
      const handler = (_, step) => notify(step)
      ipcRenderer.on('regpilot:vault-progress', handler)
      return () => ipcRenderer.removeListener('regpilot:vault-progress', handler)
    },
  })
  const channel = 'regpilot:preferences'
  const saved = ipcRenderer.sendSync(channel, 'read')
  if (saved) {
    const keys = ['displayName', 'project', 'model']
    for (const key of keys) {
      if (typeof saved[key] === 'string') localStorage.setItem(key, saved[key])
    }
    const snapshot = () => Object.fromEntries(keys.map((key) => [key, localStorage.getItem(key)]))
    let previous = JSON.stringify(snapshot())
    function persist() {
      const current = snapshot()
      const serialized = JSON.stringify(current)
      if (serialized !== previous && ipcRenderer.sendSync(channel, 'save', current)) previous = serialized
    }
    // A changed preference normally reaches disk within a second. Flush
    // synchronously before close/reload even if the periodic check hasn't run.
    setInterval(persist, 1000)
    window.addEventListener('beforeunload', persist)
  }
}
