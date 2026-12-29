/** Headless integration smoke test. A throwaway server owns all synthetic records. */
const { chromium } = require('playwright')
const { execFileSync } = require('node:child_process')
const { mkdtempSync, rmSync } = require('node:fs')
const { join } = require('node:path')
const { tmpdir } = require('node:os')
const { startServer, stopServer } = require('./browser-harness.cjs')
const { enterWorkbench } = require('./enter-workbench.cjs')
const assert = require('node:assert/strict')

async function run() {
  const directory = mkdtempSync(join(tmpdir(), 'regpilot-customer-'))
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
    const modal = p.locator('dialog')
    const check = async () => {
      for (const box of await modal.locator('input[type=checkbox]').all()) await box.check()
    }
    const enter = async (version) => {
      await hit('导入客户字典')
      await hit(version === 1 ? '载入合成字典' : '载入合成变更')
      await modal.locator('.md-bindings').waitFor()
      assert.equal(await p.getByLabel('字典列 · 物理字段').inputValue(), '物理字段')
      await shot('customer-bind')
      await hit('预检字典')
      await modal.locator('.md-preview').waitFor()
      if (version === 2) {
        await shot('customer-review')
        assert.equal(await modal.locator('input[type=checkbox]').count(), 2)
        assert(await btn('确认归档 V2').isDisabled())
      }
      await check()
      await hit('确认归档 V' + version)
      await modal.waitFor({ state: 'detached' })
      await p
        .locator('.md-head')
        .getByText('V' + version + ' · 最新', { exact: true })
        .waitFor({ state: 'attached' })
      await p.locator('.md-defs tbody tr').first().waitFor()
    }
    await p.goto(service.url)
    await enterWorkbench(p, '华东银行监管报送项目')
    await text('项目总览')
    await go('ETL 开发')
    await hit('保存版本')
    await hit('确认保存')
    await modal.waitFor({ state: 'detached' })
    await go('项目资产')
    await enter(1)
    await enter(2)
    await hit('对比上版')
    await p.locator('.md-pager').filter({ hasText: '共 4 项' }).waitFor()
    assert.equal(await p.locator('.md-defs tbody tr').count(), 4)
    await p.locator('.toast').waitFor({ state: 'hidden' })
    await shot('customer')
    await p.locator('.md-defs button').filter({ hasText: 'acct_no' }).click()
    await shot('customer-field')
    await hit('登记问题')
    await modal.getByLabel('责任人').fill('数据负责人')
    await hit('确认登记')
    await p.getByText('处理问题', { exact: true }).first().waitFor()
    await close()
    await p.locator('.md-defs button').filter({ hasText: 'acct_no' }).click()
    await hit('查看字段影响')
    await p.locator('.md-lineage tbody tr').first().waitFor()
    assert.equal(await p.locator('.md-lineage tbody tr').count(), 1)
    await p.locator('.md-chip').click()
    await p.locator('.md-lineage tbody tr').nth(6).waitFor()
    await shot('customer-impact')
    await hit('引用到工作簿')
    await p.getByLabel('处理已有定义').selectOption('sync')
    await p.locator('.md-preview td').filter({ hasText: 'VARCHAR(12)' }).first().waitFor()
    await check()
    await shot('customer-sync')
    await hit('保存工作簿 V2')
    await p.getByLabel('工作表', { exact: true }).waitFor()
    assert.equal(await p.getByLabel('工作表', { exact: true }).inputValue(), '4')
    await p.keyboard.press('Control+k')
    await modal.getByLabel('搜索项目', { exact: true }).fill('T_LEDGER.acct_no')
    await modal.locator('.wl-customer').first().click()
    await p.locator('.md-defs button').filter({ hasText: 'acct_no' }).waitFor()
    assert.equal(await p.locator('.md-defs tbody tr').count(), 1)
    await hit('内部导出')
    await check()
    const [download] = await Promise.all([p.waitForEvent('download'), hit('下载 ZIP')])
    assert.match(download.suggestedFilename(), /metadata-v2-book2[.]zip/)
    execFileSync('python3', [
      '-c',
      "import csv,io,sys,zipfile;z=zipfile.ZipFile(sys.argv[1]);rows=lambda f:list(csv.reader(io.StringIO(z.read(f+'.csv').decode('utf-8-sig'))));assert z.testzip() is None and len(rows('dictionary'))==21 and len(rows('changes'))==5 and len(rows('lineage'))>7",
      await download.path(),
    ])
    await hit('归档依据')
    await p.locator('.md-usage').filter({ hasText: '工作簿 V2' }).waitFor()
    await go('问题台账')
    await p.locator('.cs-source').filter({ hasText: '客户字典 V2' }).first().click()
    await p.locator('.md-defs button').filter({ hasText: 'acct_no' }).waitFor()
    assert.equal(await p.locator('.md-defs tbody tr').count(), 1)
    await hit('对比上版')
    await hit('字段明细')
    await p.locator('.md-defs tbody tr').nth(7).waitFor()
    for (const width of [1600, 1280, 1024, 800, 390]) {
      await p.setViewportSize({ width, height: 880 })
      assert(
        await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        'horizontal overflow at ' + width,
      )
    }
    assert.deepEqual(errors, [])
    console.log(
      'Customer dictionary passed with version changes, tickets, lineage, workbook adoption, project search and internal package.',
    )
  } catch (e) {
    console.error(errors)
    if (p)
      await p
        .screenshot({ path: join(process.env.REGPILOT_SCREENSHOTS || tmpdir(), 'ui-customer-failure.png') })
        .catch(() => {})
    throw e
  } finally {
    if (browser) await browser.close()
    await stopServer(service)
    rmSync(directory, { recursive: true, force: true })
  }
}
run().catch((e) => {
  console.error(e)
  process.exitCode = 1
})
