// Isolated preload for local windows only. No API or ipcRenderer is exposed
// to page scripts. All IPC is additionally scoped and validated in the main process.
const { ipcRenderer } = require('electron')

if (process.isMainFrame && location.protocol === 'http:' && location.hostname === '127.0.0.1') {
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
