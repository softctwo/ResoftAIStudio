/** Offline review, including malicious workbook text and no permitted external requests. */
const { chromium } = require('playwright')
const { mkdtempSync, rmSync, readFileSync } = require('node:fs')
const { tmpdir } = require('node:os')
const { join } = require('node:path')
const { pathToFileURL } = require('node:url')
const { execFileSync } = require('node:child_process')
const assert = require('node:assert/strict')

const sample = String.raw`
from pathlib import Path
import csv,sys
from server.test_blind_lab import example
from scripts.mapping_lab import benchmark
d=Path(sys.argv[1])
for i,title in enumerate(("公司贷款","个人贷款","贴现业务","交易明细","保函业务","受托贷款","小额贷款","担保业务","按揭贷款","助学贷款","联合贷款","流动资金贷款")):
    s=example(i)
    width=23 if i>=6 else 15
    s["rows"]=[r[:width] for r in s["rows"]]
    for name,col in (("发放机构","branch_id"),("借款人编号","customer_id"),("年利率","rate"),("原币本金","principal"),("逾期天数","delay_days"),("合同编号","contract_id")):
        r=s["rows"][2][:]
        r[0:2]=[col,name]
        r[11:13]=[name,col]
        if width==23:
            r[19:21]=[name,col]
        s["rows"].append(r)
    parent=s["rows"][5][:]
    parent[:2]=["parent_org", "上级发放机构"]
    for lane in range(7,width,8):
        parent[lane+1:lane+7]=["","","","","","置空"]
    for lane in range(7,width,8):
        for r in s["rows"][1:]:
            r[lane+1]="信贷系统" if lane==7 else "网贷系统"
            r[lane+2]=title+("借据表" if lane==7 or i%2 else "借据信息表")
            r[lane+3]="T_LOAN_"+str(i)
        s["rows"][2][lane+4:lane+6]=["历史金额","old_amt"]
        s["rows"][5][lane+6]="</script><img src=x onerror=alert(1)>"
        s["rows"][6][lane+1:lane+7]=["","","","","","置空"]
    s["rows"].append(parent)
    if width == 23 and i%2 == 0:
        # One upstream also supplies a second cohort. The unknown filter
        # should cost one missed branch, even if every source field matches.
        s["rows"][0] += [x+".2" for x in s["rows"][0][7:15]]
        for row in s["rows"][1:]:
            row[15]="客群甲"
            row.extend(["客群乙",*row[16:23]])
    with (d/("合成"+title+".csv")).open("w",encoding="utf-8-sig",newline="") as f:
        csv.writer(f).writerows(s["rows"])
out=d/"run"
benchmark.prepare(d,out)
benchmark.blind(out, expand_sources=True)
benchmark.report(out)
`

async function main() {
  const tmp = mkdtempSync(join(tmpdir(), 'regpilot-review-'))
  let browser
  try {
    execFileSync(process.platform === 'win32' ? 'python' : 'python3', ['-c', sample, tmp])
    const out = join(tmp, 'run')
    const src = pathToFileURL(join(out, 'Mapping-盲测分析.html')).href
    const metrics = JSON.parse(readFileSync(join(out, 'metrics.json'), 'utf8'))
    const errors = []
    browser = await chromium.launch({
      executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined,
    })
    const p = await browser.newPage({ viewport: { width: 1440, height: 950 } })
    p.on('pageerror', (e) => errors.push(e.message))
    p.on('console', (m) => {
      if (['error', 'warning'].includes(m.type())) errors.push(m.text())
    })
    p.on('request', (r) => {
      if (r.url() !== src) errors.push('unexpected request')
    })
    p.on('dialog', async (d) => {
      errors.push('unexpected dialog')
      await d.dismiss()
    })
    await p.goto(src)
    assert.deepEqual(errors, [])
    const cards = p.locator('.card')
    assert.equal(await cards.count(), 2)
    const check = async (code, part) => {
      for (const [i, group] of ['single', 'multi'].entries()) {
        const m = metrics[code][part + '_' + group]
        assert.deepEqual(
          await cards.nth(i).locator('.stat small:last-child').allTextContents(),
          ['direct', 'strict', 'whole'].map((k) => (m[k + '_hit'] || 0) + ' / ' + (m[k] || 0)),
        )
      }
    }
    await check('agent', 'holdout')
    assert.equal(await p.locator('img,iframe').count(), 0)
    assert.equal(metrics.agent.holdout_multi.missing, 1)
    assert.equal(metrics.agent.holdout_multi.extra, 0)
    await p.locator('.entry button').first().click()
    assert.equal(await p.locator('.why:visible').count(), 1)
    if (process.env.REGPILOT_SCREENSHOTS)
      await p.screenshot({
        path: join(process.env.REGPILOT_SCREENSHOTS, 'ui-mapping-report.png'),
        animations: 'disabled',
      })
    await p.getByLabel('预测方法').selectOption('plus4500')
    await check('plus4500', 'holdout')
    const stability = p.locator('#stability')
    assert(await stability.isVisible())
    const expanded = metrics.plus4500.holdout_multi
    assert(expanded.synthetic > 0)
    assert(expanded.changed > 0)
    await stability.getByRole('button', { name: /扩库后变化/ }).click()
    assert.equal(await p.locator('.entry').count(), expanded.changed)
    await stability.getByRole('button', { name: /误选合成列/ }).click()
    assert.equal(await p.locator('.entry').count(), expanded.synthetic)
    assert.equal(await p.locator('#filter').inputValue(), 'synthetic')
    await p.locator('.entry button').first().click()
    const why = await p.locator('.why:visible').innerText()
    assert(why.includes('扩库前') && why.includes('合成干扰列'))
    if (process.env.REGPILOT_SCREENSHOTS)
      await p.screenshot({
        path: join(process.env.REGPILOT_SCREENSHOTS, 'ui-mapping-expansion.png'),
        animations: 'disabled',
      })
    for (const width of [1280, 990, 768, 390, 320]) {
      await p.setViewportSize({ width, height: 840 })
      assert(
        await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        'expanded report overflow at ' + width,
      )
    }
    await p.setViewportSize({ width: 1440, height: 950 })
    await p.locator('#tables button').nth(1).click()
    assert((await stability.innerText()).includes('直取命中'))
    await p.locator('#tables button').first().click()
    for (const code of ['plus180', 'plus900']) {
      await p.getByLabel('预测方法').selectOption(code)
      await check(code, 'holdout')
    }
    await p.getByLabel('预测方法').selectOption('agent')
    assert(!(await stability.isVisible()))
    assert.equal(await p.locator('#filter').inputValue(), 'miss')
    assert.equal(await p.locator('#filter option[value=synthetic]').count(), 0)
    await p.locator('#filter').selectOption('twins')
    assert((await p.locator('.entry').count()) > 0)
    await p.locator('#filter').selectOption('priority')
    assert((await p.locator('.entry').count()) > 0)
    await p.locator('.entry button').first().click()
    assert((await p.locator('.why:visible').innerText()).includes('一列多用'))
    await p.locator('#filter').selectOption('all')
    await p.getByLabel('预测方法').selectOption('baseline')
    await check('baseline', 'holdout')
    await cards.first().click()
    await p.locator('#tables button').nth(1).click()
    await p.getByLabel('查找字段或诊断').fill('branch_id')
    assert.equal(await p.locator('.entry').count(), 1)
    await p.locator('#parts').getByText('全部', { exact: true }).click()
    await check('baseline', 'all')
    await p.locator('#method').selectOption('agent')
    await p.locator('#filter').selectOption('pending')
    await p.locator('#search').fill('onerror')
    await p.locator('.entry button').first().click()
    assert((await p.locator('.why:visible').innerText()).includes('</script>'))
    assert.equal(await p.locator('img,iframe').count(), 0)
    for (const width of [1280, 990, 768, 390, 320]) {
      await p.setViewportSize({ width, height: 840 })
      assert(
        await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        'page overflow at ' + width,
      )
    }
    assert.deepEqual(errors, [])
    console.log(
      'Passed offline blind report: per-split counts, missing labels, drill-down, local-only, inert text',
    )
  } finally {
    if (browser) await browser.close()
    rmSync(tmp, { recursive: true, force: true })
  }
}
main().catch((e) => {
  console.error(e)
  process.exitCode = 1
})
