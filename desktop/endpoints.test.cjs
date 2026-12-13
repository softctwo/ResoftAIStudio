const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')
const { httpsRoot, clean, readProfiles, updateProfiles, probeTeam } = require('./endpoints.cjs')
const { requestHeaders } = require('./connection.cjs')

const origin = 'https://team.example.org'
const address = { name: '一组', origin }

function setup(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'regpilot-addresses-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  return dir
}
test('team endpoints accept HTTPS roots only and canonicalize without retaining credentials', () => {
  assert.equal(httpsRoot(' HTTPS://TEAM.example.org:443/ '), origin)
  assert.equal(httpsRoot('https://[::1]:7443/'), 'https://[::1]:7443')
  assert.equal(httpsRoot('https://内网.测试'), new URL('https://内网.测试').origin)
  assert.equal(httpsRoot('https://127.0.0.1:8943/'), 'https://127.0.0.1:8943')
  for (const v of [
    null,
    0,
    [],
    {},
    'https://',
    'https://user:pass@org',
    'https://@example.org',
    'https://EXA\nMPLE.ORG',
    'http://localhost',
    'https://127.1',
    'https://0177.0.0.1',
    'https://0x7f000001',
    'https://bad-.example',
    'https://a..b',
    'https://ex%41mple.org',
    'https://exa\\mple.org',
    'file://bad',
    ...[
      ':0',
      ':',
      ':99999',
      '?',
      '?#',
      '/#',
      '/login',
      '//',
      '/app/..',
      '/..',
      '/.',
      '?key=1',
      '#token',
      '/.%2E',
    ].map((p) => origin + p),
  ]) {
    assert.throws(() => httpsRoot(v))
  }
  for (const name of [
    '',
    '    ',
    '  /etc/client',
    'a@b',
    'Bearer abc',
    'rp_' + 'k'.repeat(25),
    'k'.repeat(28),
    'bad\u202ename',
    '一'.repeat(37),
  ])
    assert.throws(() => clean({ name, origin }))
  assert.deepEqual(clean({ ...address, token: 'ignored' }), address)
})
test('address book stores only name, id, origin and chooser preference, blocks active edits and duplicates', (t) => {
  const dir = setup(t)
  assert.deepEqual(readProfiles(dir), { profiles: [], chooser: false })
  const after = updateProfiles(dir, 'add', {
    ...address,
    id: 'untrusted',
    password: 'mock',
    token: 'mock',
    cookie: 'mock',
  })
  const file = path.join(dir, 'team-addresses.json')
  const row = after.profiles[0]
  assert.deepEqual(row, { ...address, id: row.id })
  assert.match(row.id, /^[0-9a-f-]{36}$/)
  assert(!fs.readFileSync(file, 'utf8').includes('mock'))
  if (process.platform !== 'win32') assert.equal(fs.statSync(file).mode & 0o777, 0o600)
  assert.throws(() => updateProfiles(dir, 'add', { ...address, origin: origin.toUpperCase() + ':443/' }))
  assert.throws(() => updateProfiles(dir, 'edit', { ...row, name: '其他' }, new Set([origin])))
  assert.throws(() => updateProfiles(dir, 'remove', row, new Set([origin])))
  assert.throws(() => updateProfiles(dir, 'remove', { id: 'unknown' }))
  assert.throws(() => updateProfiles(dir, 'chooser', { enabled: 'true' }))
  updateProfiles(dir, 'edit', { ...row, name: '新组' })
  updateProfiles(dir, 'chooser', { enabled: true })
  assert.deepEqual(readProfiles(dir), { profiles: [{ ...row, name: '新组' }], chooser: true })
  updateProfiles(dir, 'remove', row)
  assert.deepEqual(readProfiles(dir), { profiles: [], chooser: true })
  assert.deepEqual(fs.readdirSync(dir), ['team-addresses.json'])
})
test('invalid address books are never replaced automatically', (t) => {
  const dir = setup(t)
  for (let i = 0; i < 32; i++)
    updateProfiles(dir, 'add', { name: '团队 ' + i, origin: 'https://s' + i + '.example.com' })
  assert.throws(() => updateProfiles(dir, 'add', address))
  const file = path.join(dir, 'team-addresses.json')
  for (const s of ['{', '{}', '\0'.repeat(65537)]) {
    fs.writeFileSync(file, s)
    assert.throws(() => updateProfiles(dir, 'add', address))
    assert.equal(fs.readFileSync(file, 'utf8'), s)
  }
})
test('only an unredirected anonymous 401 JSON team challenge passes a probe', async () => {
  let count = 0
  const result = (message = '{"login":true}', attrs = {}) => {
    const r = new Response(message, {
      status: 401,
      headers: { 'Content-Type': 'application/json; charset=utf-8' },
    })
    for (const [key, value] of Object.entries({ url: origin + '/api/health', ...attrs }))
      Object.defineProperty(r, key, { value })
    return r
  }
  const ok = await probeTeam(origin, async (url, options) => {
    count++
    assert.equal(url, origin + '/api/health')
    assert.equal(options.credentials, 'omit')
    assert.equal(options.redirect, 'error')
    assert.equal(options.cache, 'no-store')
    assert.equal(options.headers, undefined)
    return result()
  })
  assert.deepEqual(ok, { origin })
  assert.equal(count, 1)
  for (const bad of [
    result(undefined, { status: 200 }),
    result(undefined, { redirected: true }),
    result(undefined, { url: origin + '/login' }),
    result(undefined, { headers: new Headers({ 'content-type': 'text/html' }) }),
    result('{}'),
    result('{"login":1}'),
    result(' '.repeat(4096) + '{"login":true}'),
    result('malformed'),
  ])
    await assert.rejects(probeTeam(origin, async () => bad))
  await assert.rejects(
    probeTeam(origin, async () => {
      throw Error('secret')
    }),
    /网关/,
  )
})
test('team requests keep session cookies, never synthesize or forward bearer credentials', () => {
  const headers = requestHeaders(
    {
      url: origin + '/api/state',
      resourceType: 'xhr',
      requestHeaders: { Cookie: 'session=example', authorization: 'untrusted' },
    },
    { origin },
  )
  assert.deepEqual(headers, { requestHeaders: { Cookie: 'session=example' } })
})
