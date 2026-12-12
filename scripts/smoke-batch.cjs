/** Headless integration smoke test. A throwaway server owns all synthetic records. */
const { chromium } = require('playwright')
const { spawn, execFileSync } = require('node:child_process')
const { mkdtempSync, rmSync } = require('node:fs')
const { join } = require('node:path')
const { tmpdir } = require('node:os')
const { once } = require('node:events')
const assert = require('node:assert/strict')

async function startServer(directory) {
  const child = spawn('python3', ['-m', 'server.app', '--port', '0'], {
    env: {
      ...process.env,
      RESOFT_DATA_DIR: directory,
      RESOFT_OLLAMA_PORT: '0',
      RESOFT_TOKEN: '',
      RESOFT_DEPLOY_CONFIG: '',
      RESOFT_MODEL: '',
    },
    stdio: ['ignore', 'pipe', 'inherit'],
  })
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      child.kill()
      reject(Error('server did not start'))
    }, 15000)
    child.once('exit', () => {
      clearTimeout(timer)
      reject(Error('server stopped'))
    })
    child.stdout.on('data', (data) => {
      const m = String(data).match(/RESOFT_READY (\d+)/)
      if (m) {
        clearTimeout(timer)
        resolve({ child, url: 'http://127.0.0.1:' + m[1] })
      }
    })
  })
}

async function run() {
  const directory = mkdtempSync(join(tmpdir(), 'regpilot-workflow-'))
  let service, browser, p
  const errors = []
  try {
    service = await startServer(directory)
    browser = await chromium.launch({
      executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined,
    })
    p = await browser.newPage({ viewport: { width: 1440, height: 950 }, acceptDownloads: true })
    p.setDefaultTimeout(10000)
    p.on('pageerror', (e) => errors.push(e.message))
    p.on('console', (m) => {
      if (m.type() === 'error' || m.type() === 'warning') errors.push(m.text().slice(0, 200))
    })
    p.on('response', (r) => {
      if (!r.ok() && r.status() !== 304) errors.push(r.status() + ' ' + r.url().split('?')[0])
    })
    const btn = (s) => p.getByRole('button', { name: s, exact: true }).first()
    const hit = (s) => btn(s).click()
    const text = (s) => p.getByText(s, { exact: true }).first().waitFor({ state: 'visible' })
    const close = () => hit('关闭')
    const shot = async (name) => {
      if (process.env.REGPILOT_SCREENSHOTS)
        await p.screenshot({ path: join(process.env.REGPILOT_SCREENSHOTS, 'ui-' + name + '.png') })
    }
    const go = (s) => p.locator('aside button[title="' + s + '"]').click()
    const file = (name, body) => ({ name, mimeType: 'text/csv', buffer: Buffer.from(body) })
    const input = async (label, doc) =>
      p.getByLabel('上传' + label + '材料', { exact: true }).setInputFiles(doc)
    async function exportZip(mode) {
      await hit('导出交付包')
      if (mode === 'internal') {
        await hit('内部底稿')
        await p.locator('dialog input[type=checkbox]').check()
      }
      const pending = p.waitForEvent('download')
      await hit('下载 ZIP')
      const d = await pending
      const path = join(directory, mode + '.zip')
      await d.saveAs(path)
      execFileSync('python3', ['scripts/verify-delivery.py', path], { stdio: 'inherit' })
      assert(d.suggestedFilename().endsWith('.zip'))
    }
    await p.goto(service.url)
    await text('项目总览')
    await go('交付批次')
    await hit('运行合成演练')
    await hit('演练复测 V2')
    await text('演练复测 V3')
    await text('本次为基准的 100 倍')
    await shot('batch')
    await hit('智能研判')
    await text('建议排查顺序')
    await close()
    await hit('汇总核对')
    await hit('下钻本组明细')
    await p.locator('.bc-filter-chip').waitFor()
    await hit('复测变化')
    await p.locator('.bc-change-row button').filter({ hasText: '新增' }).click()
    await text('共 2 项')
    await hit('验收清单')
    await text('关联问题 · 9 项未关闭')
    await hit('演练复测 V3')
    await p.getByText('100.00%', { exact: true }).waitFor()
    await hit('验收清单')
    await hit('批量确认复测')
    await p.locator('dialog textarea').fill('逐一对照合成演练数据，确认完成修复。')
    await p.locator('dialog input[type=checkbox]').check()
    await hit('确认关闭 9 项')
    await text('关联问题 · 0 项未关闭')
    await hit('复核签收')
    await p.getByPlaceholder('填写真实姓名').fill('演练复核员')
    await p.locator('dialog textarea').fill('本次为合成演练，核对清单无异常。')
    await p.locator('dialog input[type=checkbox]').check()
    await hit('确认签收')
    await text('已签收')
    await shot('batch-accept')
    await exportZip('client')
    await exportZip('internal')
    await go('问题台账')
    await p.getByText('交付批次 · V3', { exact: true }).first().click()
    await text('已签收')
    await hit('新建批次')
    await p.getByPlaceholder('留空时按文件名生成').fill('流动性并行核对')
    const values =
      '业务编号,报送日期,机构号,币种,余额\n001,2026-11-30,001,CNY,1200\n002,2026-11-30,001,CNY,120\n'
    await input('本次', file('核对输入.csv', values))
    await input(
      '基准',
      file(
        '报送数据.csv',
        'account_id,report_date,org_id,ccy,amount\n001,20261130,001,CNY,12.00\n002,20261130,001,CNY,1.00\n',
      ),
    )
    await p.locator('.bw-sample').nth(1).waitFor()
    await shot('batch-upload')
    await hit('下一步')
    await p.getByLabel('本次原始单位').selectOption('分')
    assert.equal(await p.getByLabel('本次业务主键1').inputValue(), '业务编号')
    assert.equal(await p.getByLabel('基准业务主键1').inputValue(), 'account_id')
    assert.equal(await p.getByLabel('报送日期', { exact: true }).inputValue(), '2026-11-30')
    await shot('batch-align')
    await hit('下一步')
    await hit('添加规则')
    await p.locator('dialog input[type=checkbox]').check()
    await hit('开始核对')
    await text('共 1 项')
    await text('002')
    await text('0.20')
    await hit('导入复测')
    await input('本次', file('修复.csv', values.replace('CNY,120\n', 'CNY,100\n')))
    await p.locator('.bw-sample').nth(1).waitFor()
    await hit('下一步')
    await p.locator('dialog input[type=checkbox]').check()
    await hit('开始核对')
    await text('100.00%')
    await hit('复测变化')
    await text('002')
    await text('未再检出')
    for (const width of [1600, 1280, 1024, 800, 390]) {
      await p.setViewportSize({ width, height: 880 })
      assert(
        await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        'horizontal overflow at ' + width,
      )
    }
    assert.deepEqual(errors, [])
    console.log(
      'Batch workflow passed, including material upload, locked regression, ledger links and offline ZIP validation.',
    )
  } catch (e) {
    console.error(errors)
    if (p) await p.screenshot({ path: join(tmpdir(), 'regpilot-batch-failure.png') }).catch(() => {})
    throw e
  } finally {
    if (browser) await browser.close()
    if (service && service.child.exitCode === null) {
      const exited = once(service.child, 'exit')
      service.child.kill()
      await exited
    }
    rmSync(directory, { recursive: true, force: true })
  }
}
run().catch((e) => {
  console.error(e)
  process.exitCode = 1
})
