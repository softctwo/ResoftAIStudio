const test = require('node:test')
const assert = require('node:assert/strict')
const { EventEmitter } = require('node:events')
const os = require('node:os')
const fs = require('node:fs')
const path = require('node:path')
const { sanitize, bindPreferences } = require('./preferences.cjs')

test('preferences persist only a display name, existing project ID format and model switch', () => {
  assert.deepEqual(sanitize(null), {})
  assert.deepEqual(sanitize({ project: '../../elsewhere', displayName: '1234567890123', model: true }), {})
  assert.deepEqual(sanitize({ displayName: '\n', project: 'abc', token: 'private' }), {})
  assert.deepEqual(sanitize({ project: 'huadong', model: 'on', extra: 'skip' }), {
    project: 'huadong',
    model: 'on',
  })
  const id = '0123456789abcdef'.repeat(2)
  assert.deepEqual(sanitize({ project: id, displayName: ' 小明 ', model: 'off' }), {
    project: id,
    displayName: '小明',
    model: 'off',
  })
})

test('a new local port restores saved preferences, but another frame or origin never sees them', (t) => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'regpilot-prefs-'))
  t.after(() => fs.rmSync(temp, { recursive: true, force: true }))
  const origin = 'http://127.0.0.1:51001'
  const contents = { ipc: new EventEmitter(), mainFrame: { url: origin + '/' } }
  const request = (cmd, values, frame = contents.mainFrame) => {
    const e = { sender: contents, senderFrame: frame }
    contents.ipc.emit('regpilot:preferences', e, cmd, values)
    return e.returnValue
  }
  bindPreferences(contents, 'https://bank.invalid', temp)
  assert.equal(contents.ipc.listenerCount('regpilot:preferences'), 0)
  bindPreferences(contents, origin, temp)
  assert.deepEqual(request('read'), {})
  assert.equal(request('save', { displayName: '王工', other: 'discard' }), true)
  assert.equal(request('read', null, { ...contents.mainFrame }), null)
  assert.equal(request('read', null, { url: 'about:srcdoc' }), null)
  contents.mainFrame.url = 'http://127.0.0.1:51002/'
  assert.equal(request('read'), null)
  assert.equal(request('save', { model: 'off' }), null)
  contents.ipc.removeAllListeners()
  bindPreferences(contents, 'http://127.0.0.1:51002', temp)
  assert.deepEqual(request('read'), { displayName: '王工' })
  fs.writeFileSync(path.join(temp, 'local-preferences.json'), 'invalid')
  assert.deepEqual(request('read'), {})
})
