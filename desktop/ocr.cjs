// Isolated local desktop only. One rendered PNG per request, no paths or command arguments from the web page.
const { execFile } = require('node:child_process')
const { referencePage } = require('./connection.cjs')
const PNG = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10])
function valid(bytes) {
  if (!(bytes instanceof Uint8Array) || bytes.byteLength < 33 || bytes.byteLength > 20 * 1024 * 1024)
    return false
  const data = Buffer.from(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  if (
    !data.subarray(0, 8).equals(PNG) ||
    data.readUInt32BE(8) !== 13 ||
    data.toString('ascii', 12, 16) !== 'IHDR'
  )
    return false
  const width = data.readUInt32BE(16),
    height = data.readUInt32BE(20)
  return width >= 16 && height >= 16 && width <= 5000 && height <= 5000 && width * height <= 6200000
}
function recognize(helper, bytes) {
  return new Promise((resolve, reject) => {
    const task = execFile(
      helper,
      [],
      { timeout: 35000, maxBuffer: 2 * 1024 * 1024, env: { PATH: '/usr/bin:/bin', LANG: 'zh_CN.UTF-8' } },
      (error, stdout) => {
        if (!error) {
          try {
            const records = JSON.parse(stdout)
            if (
              Array.isArray(records) &&
              records.length <= 5000 &&
              records.every(
                (x) =>
                  typeof x.text === 'string' && [x.x, x.y, x.height, x.confidence].every(Number.isFinite),
              )
            )
              return resolve(records)
          } catch {
            /* Report a uniform error without disclosing any document text or local paths. */
          }
        }
        reject(Error('本机识别未完成，请检查页面或改为人工录入'))
      },
    )
    task.stdin.on('error', () => {})
    task.stdin.end(bytes)
  })
}
function bindOCR(contents, origin, helper, read = recognize) {
  if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(origin)) return
  let running = false
  contents.ipc.handle('regpilot:ocr', async (event, bytes) => {
    const frame = event.senderFrame
    if (
      event.sender !== contents ||
      !frame ||
      frame !== contents.mainFrame ||
      (![origin + '/', origin + '/#references'].includes(frame.url) && !referencePage(frame.url, origin))
    )
      throw Error('此页面不可调用本机识别')
    if (running) throw Error('已有识别任务正在执行')
    if (!valid(bytes)) throw Error('识别页格式或尺寸不受支持')
    running = true
    try {
      return await read(helper, bytes)
    } finally {
      running = false
    }
  })
}
module.exports = { bindOCR, recognize, valid }
