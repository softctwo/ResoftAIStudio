const run = require('./scenario.cjs')
const { readFileSync } = require('node:fs')
const { execFileSync } = require('node:child_process')

function fixture(book) {
  const scenarios = book.sheets[2].rows
  const rows = book.sheets[3].rows
  scenarios.splice(1)
  rows.splice(1)
  for (const [system, amount] of [
    ['网贷系统', 'unpaid_fen'],
    ['信贷系统', 'principal_fen'],
    ['小微贷系统', 'balance_fen'],
  ]) {
    const id = 'P' + scenarios.length
    scenarios.push([id, 'T1', system + '借据', '余额不为零', '业务部'])
    const direct = (i, f) => rows.push([id, 'F' + i, system, 'LOAN', f, '直取'])
    direct(1, 'loan_no')
    if (system === '信贷系统') rows.push([id, 'F2', '', '', '', '当期日期'])
    else direct(2, 'as_of')
    direct(3, 'ccy')
    direct(4, system === '网贷系统' ? 'orig_org' : 'org_code')
    direct(5, 'client_id')
    rows.push([id, 'F6', '客户主数据', 'CUST', 'kind_code', '直取'])
    rows.push([id, 'F7', system, 'LOAN', amount, '分转元'])
    rows.push([id, 'F8', '计息平台', 'FLOW', 'interest', '按借据、币种和日期汇总'])
    rows.push([id, 'F9', '', '', '', '置空'])
  }
}

run('blind-mapping', async (ctx) => {
  const { p, hit, text, assert, fit, shot, server } = ctx
  const { desk, call } = await require('./proposal-setup.cjs')(ctx, fixture)
  const click = (name) => hit(name, desk)
  assert.equal(new URL(p.url()).origin, new URL(server.url).origin)
  assert.match(await p.title(), /RegPilot/)
  await text('5 个系统', desk)
  await click('元数据盲测')
  await text('仅看表和字段定义', desk)
  const root = desk.locator('.bm')
  const rows = root.locator('tbody tr')
  assert.equal(await rows.count(), 9)
  assert(!(await root.textContent()).includes('orig_org'))
  await text('分转元', root)
  await fit([1440, 1280, 1024, 800, 390, 320])
  await shot('mapping-blind')
  await click('对照已存 Mapping')
  await text('严格一致', root)
  await root.getByLabel('切换盲测场景').selectOption('0')
  await text('字典缺来源', root)
  await text('置空需确认', root)
  assert((await root.textContent()).includes('orig_org'))
  assert.equal(await root.locator('.bm-summary b').nth(3).innerText(), '3 / 3')
  // The carry button transitions from secondary to primary after scoring.
  await root.locator('.bm-actions .primary').evaluate(async (button) => {
    await Promise.all(button.getAnimations().map((a) => a.finished))
  })
  await shot('mapping-check')
  await root.getByLabel('筛选盲测结果').selectOption('wrong')
  assert.equal(await rows.count(), 3)
  await text('前3含正确来源', root)
  await root.getByLabel('查找盲测字段').fill('org_code')
  assert.equal(await rows.count(), 1)
  await root.locator('.bm-field').first().click()
  await text('前三候选', root)
  if (process.env.REGPILOT_MODEL_SMOKE === '1') {
    const before = await root.locator('.bm-summary').innerText()
    await hit('本机复核此字段', root)
    await root
      .getByText(/两种意见有分歧|两种意见相同/)
      .first()
      .waitFor({ timeout: 85000 })
    assert.equal(await root.locator('.bm-summary').innerText(), before)
    await shot('mapping-model')
  }
  await fit([1440, 1280, 1024, 800, 390, 320])
  await shot('mapping-verify')
  await p.setViewportSize({ width: 390, height: 844 })
  await root.locator('.bm-field').first().scrollIntoViewIfNeeded()
  await shot('mapping-phone')
  await p.setViewportSize({ width: 1440, height: 950 })
  const download = p.waitForEvent('download')
  await click('导出逐字段对照')
  const x = await download
  assert(x.suggestedFilename().includes('逐字段对照'))
  const data = readFileSync(await x.path())
  assert.equal(data.toString('ascii', 0, 2), 'PK')
  execFileSync(
    process.platform === 'win32' ? 'python' : 'python3',
    [
      '-c',
      String.raw`
import sys,base64
from server import mapping_excel as xl
s=xl.read_workbook("test.xlsx",base64.b64encode(sys.stdin.buffer.read()).decode())["sheets"]
assert len(s)==4 and all(len(x["rows"])==28 for x in (s[1],s[-1])) and len(s[2]["rows"])==4
assert "orig_org" in str(s[-1]) and "orig_org" not in str(s[1])
`,
    ],
    { input: data },
  )
  await click('带入 3 张主表及候选')
  await text('生成初版 Mapping · 27 项', desk)
  assert.equal(await desk.locator('.pa-found input:checked').count(), 3)
  const records = await call('interviews', { op: 'agentList', target: 'T1' })
  assert.equal(records.items.length, 0)
  await click('生成初版 Mapping · 27 项')
  await text('Mapping 初稿', desk)
  await hit('贷款本金（元）', desk)
  await text('元数据初判 · 仅供核实', desk)
  assert(!(await desk.locator('.pa-hints').innerText()).includes('orig_org'))
  await shot('mapping-handoff')
  assert.equal(await p.locator('vite-error-overlay,webpack-dev-server-client-overlay').count(), 0)
})
