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
  const directory = mkdtempSync(join(tmpdir(), 'regpilot-extract-'))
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
    async function save() {
      await hit('确认保存')
      await p.locator('dialog').waitFor({ state: 'detached' })
    }
    const ack = () => p.locator('dialog input[type=checkbox]').check()
    const selectLedger = () => p.locator('.ex-scenes tr').filter({ hasText: 'S03' }).click()
    async function checkWidths() {
      for (const width of [1600, 1280, 1024, 800, 390, 1440]) {
        await p.setViewportSize({ width, height: 950 })
        assert(
          await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
          'horizontal overflow at ' + width,
        )
        if (width === 1024) await shot('etl-tablet')
      }
    }
    await p.goto(service.url)
    await enterWorkbench(p, '华东银行监管报送项目')
    await text('项目总览')
    await go('ETL 开发')
    await hit('源表联调')
    await hit('保存首个版本')
    await save()
    await selectLedger()
    await p.locator('.ex-flow').getByText('T_LEDGER', { exact: true }).waitFor()
    await checkWidths()
    await p.getByText('工作簿已归档至 V1，下载作业或导出工程前须由另一复核身份确认', { exact: true }).waitFor({
      state: 'hidden',
    })
    await shot('etl')
    await hit('整改分工')
    await p.locator('.ex-fixes tr').filter({ hasText: 'S02' }).first().waitFor()
    await shot('etl-checklist')
    await p.locator('.ex-fixes tr').filter({ hasText: 'S02' }).first().click()
    await p.locator('.ex-correction').first().waitFor()
    await selectLedger()
    await hit('导出工程')
    await p.getByText('下载或导出前须由另一复核身份确认', { exact: false }).waitFor()
    assert.equal(await btn('下载 ZIP').isDisabled(), true)
    await close()
    await hit('版本记录')
    await hit('复核 V1')
    await p.getByLabel('复核身份').fill('复核乙')
    await p.getByLabel('复核意见').fill('已核对合成口径、过滤条件和关联')
    await ack()
    await hit('复核通过')
    await p.locator('dialog').waitFor({ state: 'detached' })
    await hit('源表联调')
    await selectLedger()
    await hit('导出工程')
    await ack()
    const download = p.waitForEvent('download')
    await hit('下载 ZIP')
    const zip = await download
    assert(zip.suggestedFilename().endsWith('.zip'))
    execFileSync('python3', [
      '-c',
      "import json,sys,zipfile; z=zipfile.ZipFile(sys.argv[1]); assert z.testzip() is None and 'review.xlsx' in z.namelist() and 'run.py' in z.namelist() and len(json.loads(z.read('manifest.json'))['scenes'])==3",
      await zip.path(),
    ])
    await hit('绑定源表')
    await hit('载入异常样例')
    await p.locator('.bw-sample').waitFor()
    await ack()
    await shot('etl-bind')
    await hit('开始联调')
    await text('3 项异常，已拦截输出')
    assert.equal(await p.locator('.ex-grid tbody tr').count(), 2)
    await shot('etl-error')
    await p.locator('.ex-grid td:last-child button').first().click()
    await p.locator('dialog').waitFor()
    await close()
    await hit('主键重复')
    await text('共 2 项')
    await hit('换源复测')
    await hit('载入合成总账')
    await ack()
    await hit('开始联调')
    await text('合成夹具通过，只证明规则形状，不能当作项目材料已核对')
    await text('共 12 项')
    await p.getByPlaceholder('按源行或组合键搜索').fill('AC0003')
    await text('共 1 项')
    await text('8750.00')
    await hit('复测变化')
    await text('待复测')
    await shot('etl-regression')
    await hit('确认复测 · 2 项')
    await p.locator('dialog textarea').fill('核实异常金额已修复，源端重复记录已去重')
    await ack()
    await hit('确认关闭 2 项')
    await text('已关闭')
    assert.equal(await p.locator('.ex-grid tbody tr').filter({ hasText: '已关闭' }).count(), 2)
    await hit('执行依据')
    await p.locator('.ex-trace pre').waitFor()
    await hit('发起交付核对')
    await p.locator('.bw-sample').nth(1).waitFor()
    await shot('etl-batch')
    await hit('下一步')
    assert.equal(await p.getByLabel('本次业务主键1').inputValue(), 'account_id')
    assert.equal(await p.getByLabel('基准业务主键1').inputValue(), 'account_id')
    assert.equal(await p.getByLabel('报送日期', { exact: true }).inputValue(), '2026-11-30')
    await hit('下一步')
    await ack()
    await hit('开始核对')
    await text('导出交付包')
    await hit('材料与口径')
    await hit('追溯源表联调')
    await text('合成夹具通过，只证明规则形状，不能当作项目材料已核对')
    await go('任务中心')
    await p.locator('.task-title').filter({ hasText: '源表联调' }).first().click()
    await hit('打开联调记录')
    await hit('联调记录')
    await p.locator('.ex-history tbody tr').first().waitFor()
    assert.equal(await p.locator('.ex-history tbody tr').count(), 2)
    await hit('全簿检查')
    await selectLedger()
    await hit('编辑条件')
    await p.locator('dialog textarea').fill('biz_date = :day8')
    await ack()
    await hit('写入工作簿草稿')
    await hit('保存新版本')
    await save()
    await selectLedger()
    await p.locator('.ex-block').filter({ hasText: 'biz_date' }).first().waitFor()
    assert.equal(await p.getByLabel('归档版本', { exact: true }).inputValue(), '2')
    assert.deepEqual(errors, [])
    console.log(
      'Source ETL passed with archived versions, offline ZIP, issue ledger, re-test, history reconciliation, task links and changed filter.',
    )
  } catch (e) {
    console.error(errors)
    if (p) await p.screenshot({ path: join(tmpdir(), 'ui-ex-failure.png') }).catch(() => {})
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
