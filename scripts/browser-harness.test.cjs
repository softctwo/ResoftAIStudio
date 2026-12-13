const { test } = require('node:test')
const { spawn } = require('node:child_process')
const assert = require('node:assert/strict')
const { ready, stopServer } = require('./browser-harness.cjs')

const fixture = (code) => spawn(process.execPath, ['-e', code], { stdio: ['pipe', 'pipe', 'inherit'] })
test('readiness requires a complete line and a valid port, even on split CRLF pipes', async () => {
  const child = fixture(String.raw`
    process.stdin.resume()
    process.stdout.write('not RESOFT_READY 54321\nRESOFT_READY 0\nRESOFT_READY 65536\nRESOFT_')
    setTimeout(()=>process.stdout.write('READY 4'),35)
    setTimeout(()=>process.stdout.write('1234\r\n'),65)
  `)
  const server = await ready(child)
  try {
    assert.equal(server.url, 'http://127.0.0.1:41234')
  } finally {
    await stopServer(server)
    await stopServer(server)
  }
  assert.equal(child.exitCode, 0)
})

test('timeout cleans up its own process before returning', async () => {
  const child = fixture("process.stdin.resume();process.stdout.write('RESOFT_READY 501')")
  let closed = false
  child.once('close', () => (closed = true))
  await assert.rejects(ready(child, 230), /timed out/)
  assert.equal(closed, true)
})

test('missing executable and nonzero exit fail without waiting for a timer', async () => {
  await assert.rejects(ready(spawn(process.execPath + '.not-present')), /ENOENT/)
  await assert.rejects(ready(fixture('process.exit(7)')), /before readiness \(7\)/)
})
