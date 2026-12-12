// The local API uses a new random port on every launch. Bridge exactly three
// preferences across these origins and only for the top-level local workbench.
const fs = require('node:fs')
const path = require('node:path')
const { randomUUID } = require('node:crypto')

function sanitize(value) {
  const out = {}
  if (!value || typeof value !== 'object' || Array.isArray(value)) return out
  const { displayName, project, model } = value
  if (
    typeof displayName === 'string' &&
    displayName.trim() &&
    displayName.length <= 12 &&
    !/[\x00-\x1f\x7f]/.test(displayName)
  )
    out.displayName = displayName.trim()
  if (typeof project === 'string' && /^(?:huadong|[a-f0-9]{32})$/.test(project)) out.project = project
  if (model === 'on' || model === 'off') out.model = model
  return out
}

function load(file) {
  try {
    const stat = fs.lstatSync(file)
    if (stat.isFile() && stat.size <= 1024) return sanitize(JSON.parse(fs.readFileSync(file, 'utf8')))
  } catch {
    /* Missing or invalid preferences fall back to the UI defaults. */
  }
  return {}
}

function save(file, values) {
  const tmp = file + '.' + randomUUID()
  try {
    fs.writeFileSync(tmp, JSON.stringify(sanitize(values)), { mode: 0o600, flag: 'wx' })
    fs.renameSync(tmp, file)
    return true
  } catch {
    return false
  } finally {
    fs.rmSync(tmp, { force: true })
  }
}

function bindPreferences(contents, origin, directory, ocrAvailable = false) {
  if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(origin)) return
  const file = path.join(directory, 'local-preferences.json')
  contents.ipc.on('regpilot:preferences', (event, action, values) => {
    const frame = event.senderFrame
    if (event.sender !== contents || !frame || frame !== contents.mainFrame || frame.url !== origin + '/') {
      event.returnValue = null
      return
    }
    if (action === 'ocrAvailable') event.returnValue = ocrAvailable
    else if (action === 'read') event.returnValue = load(file)
    else if (action === 'save') event.returnValue = save(file, values)
    else event.returnValue = null
  })
}

module.exports = { bindPreferences, sanitize }
