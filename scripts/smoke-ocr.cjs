/** Verify the packaged Mac application with a synthetic image-only PDF, in an isolated sandbox. */
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')
const assert = require('node:assert/strict')
const { execFileSync } = require('node:child_process')
const { _electron } = require('playwright')
const { enterWorkbench } = require('./enter-workbench.cjs')
async function run() {
  const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !k.startsWith('RESOFT_')))
  const executablePath = path.resolve(__dirname, '../desktop/release/RegPilot.app/Contents/MacOS/RegPilot')
  assert(fs.existsSync(executablePath), '先执行 npm run desktop:pack')
  env.RESOFT_DESKTOP_DIR = fs.mkdtempSync(path.join(os.tmpdir(), 'regpilot-ocr-'))
  const file = path.join(env.RESOFT_DESKTOP_DIR, '扫描演练.pdf')
  let app
  try {
    execFileSync('/usr/bin/xcrun', ['swift', path.join(__dirname, 'ScanFixture.swift'), file])
    app = await _electron.launch({
      executablePath,
      args: ['--disable-background-networking'],
      env,
      timeout: 50000,
    })
    const page = await app.firstWindow()
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().forEach((w) => w.hide()))
    await enterWorkbench(page, '华东银行监管报送项目')
    await page.locator('.prompt-actions input[type=file]').setInputFiles(file)
    const button = (name) => page.getByRole('button', { name, exact: true }).first()
    await button('识别待补页').click()
    await page.getByText('所选页均有文字', { exact: true }).waitFor({ timeout: 40000 })
    const found = await page.getByLabel('本页核对文字').inputValue()
    for (const term of ['合同号', '12345.67', '2026-11-30'])
      assert(found.includes(term), '核实识别值 ' + term)
    await page.locator('.pf-agree input').check()
    await button('使用核对文字').click()
    assert.equal(await page.locator('#param-document').inputValue(), found)
    assert(await page.locator('#param-document').evaluate((el) => el.readOnly))
    const [res] = await Promise.all([
      page.waitForResponse((r) => r.url().endsWith('/api/run')),
      button('开始执行').click(),
    ])
    assert(res.ok())
    const job = res.request().postDataJSON().jobs[0]
    assert.equal(job.pdfSource.pages[0].method, 'ocr')
    assert.equal(job.payload.dictionary, '')
    assert.equal(job.payload.mapping, '')
    await button('追踪监管要求 →').click()
    await page.locator('.tr-grid tbody tr').filter({ hasText: '合同号' }).first().waitFor()
    console.log('Passed native OCR, review and policy trace')
  } finally {
    if (app) await app.close()
    fs.rmSync(env.RESOFT_DESKTOP_DIR, { recursive: true, force: true })
  }
}
run().catch((e) => {
  console.error(e)
  process.exitCode = 1
})
