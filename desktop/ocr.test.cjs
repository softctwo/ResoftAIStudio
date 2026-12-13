const { test } = require('node:test')
const assert = require('node:assert/strict')
const { valid, bindOCR } = require('./ocr.cjs')
function mock() {
  const data = Buffer.alloc(50)
  data.write('89504e470d0a1a0a0000000d49484452', 0, 'hex')
  data.writeUInt32BE(1200, 16)
  data.writeUInt32BE(1700, 20)
  return data
}
test('only bounded single-page PNG data may reach the fixed OCR program', () => {
  const img = mock()
  assert.equal(valid(img), true)
  assert.equal(valid('/tmp/path'), false)
  assert.equal(valid(img.subarray(0, 30)), false)
  img.writeUInt32BE(4600, 20)
  img.writeUInt32BE(2000, 16)
  assert.equal(valid(img), false)
  assert.equal(valid(new Uint8Array(21 * 1024 * 1024)), false)
})
test('only the local application main frame may request OCR, one page at a time', async () => {
  let fn, release
  const origin = 'http://127.0.0.1:45678'
  const sender = {
    mainFrame: { url: origin + '/' },
    ipc: {
      handle: (channel, f) => {
        assert.equal(channel, 'regpilot:ocr')
        fn = f
      },
    },
  }
  bindOCR(sender, 'https://bank.invalid', '/binary')
  assert.equal(fn, undefined)
  const start = (key) =>
    new Promise((ok) => {
      assert.equal(key, '/binary')
      release = ok
    })
  bindOCR(sender, origin, '/binary', start)
  const request = { sender, senderFrame: sender.mainFrame }
  await assert.rejects(() => fn({ ...request, senderFrame: { ...sender.mainFrame } }, mock()), /页面/)
  sender.mainFrame.url = origin + '/api/preview'
  await assert.rejects(() => fn(request, mock()), /页面/)
  sender.mainFrame.url = origin + '/'
  await assert.rejects(() => fn(request, '/file'), /格式/)
  const result = fn(request, mock())
  await assert.rejects(() => fn(request, mock()), /正在执行/)
  release([])
  assert.deepEqual(await result, [])
  sender.mainFrame.url = origin + '/#references'
  const reading = fn(request, mock())
  release([])
  assert.deepEqual(await reading, [])
  sender.mainFrame.url = origin + '/references.html#huadong'
  const extra = fn(request, mock())
  release([])
  assert.deepEqual(await extra, [])
  for (const suffix of [
    '/references.html#other',
    '/references.html?redirect=1',
    '/#references2',
    '/?goto=references',
    '/api/preview#references',
  ]) {
    sender.mainFrame.url = origin + suffix
    await assert.rejects(() => fn(request, mock()), /页面/)
  }
})
