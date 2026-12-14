const run = require('./scenario.cjs')
const { readFileSync } = require('node:fs')
const { execFileSync } = require('node:child_process')

function book(b) {
  const scenes = b.sheets[2].rows
  const rows = b.sheets[3].rows
  scenes.splice(1)
  rows.splice(1)
  for (const [system, label, amt] of [
    ['信贷系统', '公司信贷', 'principal_fen'],
    ['小微贷系统', '自营小微', 'balance_fen'],
    ['小微贷系统', '联合小微', 'balance_fen'],
    ['网贷系统', '网络贷款', 'unpaid_fen'],
  ]) {
    const sid = 'R' + scenes.length
    scenes.push([sid, 'T1', label, '历史答案仅对照时可见', '业务部'])
    for (const [i, f] of ['loan_no', 'as_of', 'ccy', 'org_code', 'client_id'].entries())
      rows.push([sid, 'F' + (i + 1), system, 'LOAN', f, '直取'])
    rows.push([sid, 'F6', '客户主数据', 'CUST', 'kind_code', '直取'])
    rows.push([sid, 'F7', system, 'LOAN', amt, '分转元'])
    rows.push([sid, 'F8', '计息平台', 'FLOW', 'interest', '按期汇总'])
    rows.push([sid, 'F9', '', '', '', '置空'])
  }
}

run('scenario-interview', async (ctx) => {
  const { p, assert, fit, hit, shot, text } = ctx
  const { desk, call } = await require('./proposal-setup.cjs')(ctx, book)
  const click = (name) => hit(name, desk)
  const s = desk.locator('.si')
  const fill = async (name, value) => s.getByLabel(name, { exact: true }).fill(value)
  await click('元数据盲测')
  await click('场景访谈')
  await text('出数分路', s)
  assert.equal(await s.locator('.si-nav button[aria-pressed]').count(), 3)
  assert(!(await s.innerText()).includes('历史答案'))
  await fill('粒度与唯一键', '同一报告日按借据编号与币种唯一')
  await fill('重叠与迁移处理', '按迁移清单确定权威来源，跨平台重复借据需复核')
  await fill('整理人', '林晓 · 业务分析')
  await fill('访谈依据', '合成案例 · 贷款范围确认纪要第 3 节')
  const nav = s.locator('.si-nav button[aria-pressed]')
  for (const [system, scope] of [
    ['信贷系统', '对公存量贷款，排除已迁移借据'],
    ['网贷系统', '线上自主放款，排除合作引流'],
    ['小微贷系统', '自营小微，按本行放款标识'],
  ]) {
    await nav.filter({ hasText: system }).first().click()
    await fill('出数条件', scope)
  }
  await click('同源拆分')
  await fill('场景名', '联合小微 · 合作机构放款')
  await fill('出数条件', '联合贷产品，仅报本行出资份额')
  await click('新增例外')
  await s.getByLabel('例外字段').selectOption('F9')
  await fit([1440, 1280, 1024, 800, 390, 320])
  await s.locator('.si-scroll').evaluate((x) => (x.scrollTop = 0))
  await shot('scenario-interview')
  const download = async (name) => {
    const downloading = p.waitForEvent('download')
    await click(name)
    const path = await (await downloading).path()
    const data = readFileSync(path)
    assert.equal(data.toString('ascii', 0, 2), 'PK')
    return data
  }
  await download('导出访谈单')
  await click('提交专家确认')
  await text('独立专家确认', s)
  await fill('业务专家', '王宁 · 贷款业务')
  await fill('复核意见', '请补充联合贷适用日期')
  await s.getByRole('checkbox').check()
  await click('退回补充')
  await text('答复已退回', s)
  await click('另起一版')
  await nav.last().click()
  await fill('出数条件', '本期起联合贷产品，仅报本行出资份额')
  await click('提交专家确认')
  await text('独立专家确认', s)
  await fill('业务专家', '王宁 · 贷款业务')
  await fill('复核意见', '四路互斥，适用于本季贷款余额核对')
  await s.getByRole('checkbox').check()
  await click('确认并复拟 Mapping')
  await text('新增分支', s)
  assert(!(await s.innerText()).includes('自营小微 · 历史'))
  const mapping = await download('复拟 Mapping')
  execFileSync(
    process.platform === 'win32' ? 'python' : 'python3',
    [
      '-c',
      `
import sys,base64
from server import mapping_excel as xl
s=xl.read_workbook("check.xlsx",base64.b64encode(sys.stdin.buffer.read()).decode())["sheets"]
assert len(s)==8 and len(s[3]["rows"])==37 and "历史答案" not in str(s)
`,
    ],
    { input: mapping },
  )
  await click('对照已存版本')
  await text('严格一致', s)
  await s.getByLabel('变化类型').selectOption('新增命中')
  assert.equal(await s.locator('.si-table tbody tr').count(), 8)
  await fit()
  await shot('scenario-lift')
  await s.locator('.si-table button').first().click()
  await s.locator('.si-expand').waitFor()
  await download('逐字段底稿')
  await click('元数据初稿')
  await click('场景访谈')
  await text('出数分路', s)
  await s.getByLabel('本轮访谈记录').selectOption({ index: 1 })
  await text('新增分支', s)
  assert.equal((await call('interviews', { op: 'agentList', target: 'T1' })).items.length, 0)
})
