const test = require('node:test')
const assert = require('node:assert/strict')
const { localOptions, remoteConnection, requestHeaders, trustedURL } = require('./connection.cjs')
const remote = { origin: 'https://bank.invalid:4433', token: 'test-only' }
const env = { RESOFT_SERVER_URL: remote.origin, RESOFT_TOKEN: remote.token }

test('remote requires a credential-free HTTPS origin and nonempty printable token', () => {
  assert.deepEqual(remoteConnection(env), remote)
  assert.equal(remoteConnection({}), null)
  for (const url of [
    'http://bank.invalid',
    'https://bank.invalid/app',
    'https://user:pw@bank.invalid',
    'https://bank.invalid?token=x',
    'file:///tmp/test',
    'https://bank.invalid/#hidden',
    'bad URL',
  ]) {
    assert.throws(() => remoteConnection({ ...env, RESOFT_SERVER_URL: url }))
  }
  for (const token of ['', 'a b', 'a\r\nb', '密钥']) {
    assert.throws(() => remoteConnection({ ...env, RESOFT_TOKEN: token }))
  }
})

test('each local startup uses a new token and an isolated data path', () => {
  const first = localOptions(env, '/sandbox')
  const next = localOptions({}, '/sandbox')
  assert.notEqual(first.token, remote.token)
  assert.notEqual(first.token, next.token)
  assert.match(first.token, /^[a-f0-9]{64}$/)
  assert.equal(first.directory, next.directory)
  assert.notEqual(first.directory, localOptions({ RESOFT_DATA_DIR: '/other' }, '/sandbox').directory)
})

test('inject only on exact API origin and clear inherited credentials on non-API requests', () => {
  const update = (url) =>
    requestHeaders(
      {
        url,
        resourceType: 'xhr',
        requestHeaders: {
          Accept: 'application/json',
          authorization: 'rogue',
          Authorization: 'stale',
        },
      },
      remote,
    )
  assert.deepEqual(update(remote.origin + '/api/health'), {
    requestHeaders: {
      Accept: 'application/json',
      Authorization: 'Bearer ' + remote.token,
    },
  })
  for (const path of ['/api', '/api2/read', '/api/../outside', '/assets/script.js']) {
    assert.deepEqual(update(remote.origin + path), { requestHeaders: { Accept: 'application/json' } })
  }
  for (const url of [
    'https://bank.invalid/api/health',
    'https://other.invalid:4433/api/task',
    'http://bank.invalid:4433/api/task',
    'https://evil@bank.invalid:4433/api/task',
    'file:///etc/passwd',
    'data:text/html,unsafe',
    'blob:' + remote.origin + '/api/health',
  ]) {
    assert.deepEqual(update(url), { cancel: true })
  }
})

test('only same-origin blobs can be downloaded', () => {
  assert.equal(trustedURL('blob:' + remote.origin + '/abcd', remote.origin, true), true)
  assert.equal(trustedURL('blob:' + remote.origin + '/abcd', remote.origin), false)
  assert.equal(trustedURL('blob:https://other.invalid/abcd', remote.origin, true), false)
  assert.equal(trustedURL('file:///tmp/x', remote.origin, true), false)
})

test('dedicated library window stays inside one session and receives only library endpoints', () => {
  const { referencePage, allowedApiFrame } = require('./connection.cjs')
  const { origin } = remote
  for (const suffix of ['/references.html', '/references.html#huadong', '/references.html#' + 'a'.repeat(32)])
    assert(referencePage(origin + suffix, origin))
  for (const url of [
    'https://external.invalid/references.html',
    origin + '/references.html?project=huadong',
    origin + '/api/references',
    origin + '/references.html#huadong/other',
    origin + '/#references',
    origin + '/references.html#no',
  ])
    assert(!referencePage(url, origin))
  const owner = { mainFrame: { url: origin + '/' }, isDestroyed: () => false }
  const frame = { url: origin + '/references.html#huadong' }
  const view = { webContents: { mainFrame: frame }, isDestroyed: () => false }
  const assess = (path, other = {}) =>
    allowedApiFrame(
      { frame, url: origin + '/api/' + path, initiatorOrigin: origin, ...other },
      owner,
      new Set([view]),
      origin,
    )
  assert(assess('references') && assess('reference-context?project=huadong') && assess('session'))
  for (const endpoint of ['batches', 'state', 'inventory', 'deploy', 'cases', 'references/other'])
    assert(!assess(endpoint))
  assert(!assess('references', { frame: { ...frame } }))
  assert(!assess('session', { initiatorOrigin: 'https://external.invalid' }))
  assert(assess('state', { frame: owner.mainFrame }))
  view.isDestroyed = () => true
  assert(!assess('references'))
})
