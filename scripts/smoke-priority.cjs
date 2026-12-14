/** Same client number suggested for different roles. A triage flag never changes the score. */
const run = require('./scenario.cjs')
const { readFileSync } = require('node:fs')
const { execFileSync } = require('node:child_process')

function fixture(book) {
  const fields = book.sheets[1].rows
  const source = book.sheets[3].rows
  for (const [id, code, label] of [
    ['F10', 'guarantor_id', '担保人客户编号'],
    ['F11', 'partner_id', '共同借款人客户编号'],
    ['F12', 'upper_org', '上级机构编码'],
    ['F13', 'foreign_org', '境外机构编码'],
  ]) {
    fields.push(['T1', id, code, label, 'VARCHAR(32)', 'N', 'N', '', '贷款明细'])
    source.push(['P1', id, '', '', '', '置空'])
  }
}

run('priority', async (ctx) => {
  const { p, hit, text, fit, assert, shot } = ctx
  const { desk } = await require('./proposal-setup.cjs')(ctx, fixture)
  await hit('元数据盲测', desk)
  const area = desk.locator('.bm')
  await hit('优先复核 4 项', area)
  const count = () => area.locator('button.bm-field').count()
  assert.equal(await count(), 4)
  assert(!(await area.innerText()).includes('置空'))
  await hit('担保人客户编号 guarantor_id', area)
  await text(/本分支 3 项共用该来源/, area.locator('.bm-issue').first())
  await fit([1440, 1280, 1024, 800, 390, 320])
  await shot('mapping-priority')
  const file = p.waitForEvent('download')
  await hit('导出候选初稿', area)
  const x = await file
  execFileSync(
    process.platform === 'win32' ? 'python' : 'python3',
    [
      '-c',
      String.raw`
import base64,sys
from server import mapping_excel as xl
s=xl.read_workbook("test.xlsx",base64.b64encode(sys.stdin.buffer.read()).decode())["sheets"]
rows=next(t["rows"]for t in s if t["name"]=="优先复核")
assert len(rows)==13 and all(r[3]=="一列多用"for r in rows[1:])
assert "置空" not in str(s)
`,
    ],
    { input: readFileSync(await x.path()) },
  )
  await area.getByLabel('查找盲测字段').fill('机构编码')
  await text('2 / 13 字段', area)
  assert.equal(await count(), 2)
  await hit('显示全部字段', area)
  await text('13 / 13 字段', area)
  await hit('对照已存 Mapping', area)
  await text('严格一致', area)
  const stats = await area.locator('.bm-summary').innerText()
  await area.getByLabel('切换盲测场景').selectOption('0')
  await area.getByLabel('筛选盲测结果').selectOption('priority')
  await text(/可判定 4 项，与原表不符 4 项/, area)
  assert.equal(await count(), 4)
  assert.equal(await area.locator('.bm-summary').innerText(), stats)
  assert((await area.innerText()).includes('置空'))
  await fit([1440, 1024, 390, 320])
  await shot('mapping-priority-check')
  await hit('带入 3 张主表及候选', desk)
  await hit('生成初版 Mapping · 39 项', desk)
  await text('Mapping 初稿', desk)
  await hit('担保人客户编号', desk)
  await text(/优先复核 · 一列多用/, desk.locator('.pa-hints'))
  await text(/已取消预选/, desk.locator('.pa-hints'))
})
