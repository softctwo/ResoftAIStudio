/** Independently filled workbook, failure, retest and a verified case. */
const exercise = require('./scenario.cjs')
const fs = require('node:fs')
exercise('trial-cases', async ({ p, hit, go, fit, dialog, check, text, shot, button, assert }) => {
  await go('需求访谈')
  const desk = p.locator('main .mt-work').first()
  const take = (s) => hit(s, desk)
  const pick = (s) => hit(s, dialog)
  async function download(label) {
    const wait = p.waitForEvent('download')
    await pick(label)
    const x = await wait
    assert.match(x.suggestedFilename(), /\.xlsx$/)
    return fs.readFileSync(await x.path())
  }
  await take('多源示例')
  await desk.getByLabel('访谈主题').fill('独立样例验证')
  await take('编辑字段')
  await dialog.getByLabel('目标表', { exact: true }).fill('RPT_UNIT_TEST')
  await pick('使用字段定义')
  await take('研判原话')
  const predicate = desk.getByLabel('过滤条件', { exact: true })
  const original = await predicate.inputValue()
  assert.match(original, /= 'SELF'/)
  await desk.getByLabel('核对关联 DIM_CLIENT').check()
  const prepare = async (where) => {
    await predicate.fill(where)
    await take('逐项核实')
    for (const key of ['LOAN_ID', 'ORG_NO', 'BALANCE', 'CCY', 'AS_OF', 'INDUSTRY', 'CONTACT']) {
      await desk.locator('.mt-target-list button').filter({ hasText: key }).click()
      await desk.locator('.mt-decision textarea').fill('已核实样例字段、业务范围与实际来源，留存本次原话')
      await desk.locator('.mt-decision input[type=checkbox]').check()
    }
    await take('预检影响')
    await desk.locator('.mt-proof').waitFor()
  }
  const execute = async (result) => {
    await dialog.getByLabel('已核实脱敏输入', { exact: false }).check()
    await pick('验算并留档')
    await text(result, dialog.locator('.tv-stats'))
  }
  await prepare(original.replace("= 'SELF'", "IN ('SELF','AGENT')"))
  await take('验算业务样例')
  await text('准备独立业务样例', dialog)

  const input = await download('下载验算模板')
  const book = require('node:child_process').execFileSync(
    process.env.PYTHON || 'python3',
    [
      '-c',
      `
import sys,base64
from server import mapping_excel
s=mapping_excel.read_workbook("sample.xlsx",base64.b64encode(sys.stdin.buffer.read()).decode())["sheets"]
header,cases,source,lookup,expected=[x["rows"] for x in s]
day="2026-11-30"
header[1][1],header[2][1],header[3][1]=day,"需求确认人","独立验收用例单 S-014"
cases[1][1:4]=["纳入","正常","自营存量应纳入"]
cases[2][1:4]=["排除","例外","委托贷款应排除"]
cases[3][1:4]=["排除","跨期","其他日期应排除"]
data=dict(NOTE_NO="09207",BRANCH_ID="01",CUST_ID="200",PRIN_FEN="3123",CURRENCY="cny",TEL="0003",LEDGER_DAY=day,BUSINESS_TYPE="SELF")
def assign(row,values):
    row.extend([""]*max(0,4-len(row)))
    row[4:4+len(values)]=values
for row in source[2:]:
    col=row[0]
    assign(row,[data[col],dict(data,NOTE_NO="09208",BUSINESS_TYPE="AGENT")[col],dict(data,LEDGER_DAY="2026-10-31")[col]])
for row in lookup[2:]:
    assign(row,[dict(ORG="01",CLIENT_NO="200",SECTOR=" A ",TEL="0004")[row[0]]])
for row,v in zip(expected[2:],["09207","01","31.23","CNY",day,"A","0003"],strict=True):
    assign(row,[v])
sys.stdout.buffer.write(mapping_excel.write_workbook(s))
`,
    ],
    { input },
  )
  await dialog
    .getByLabel('导入业务样例文件')
    .setInputFiles({
      name: '独立样例.xlsx',
      buffer: book,
      mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    })
  await dialog.getByText('独立验收用例单 S-014', { exact: false }).first().waitFor()
  await execute('未通过')
  await pick('返回访谈')
  await text('本组 1 项验算问题 · 1 项待核实', desk)
  await take('验算问题')
  await text('本组最新第 1 轮尚未通过。', dialog)
  await text('A02', dialog.locator('.tc-events'))
  await fit()
  await shot('trial-cases-fail')
  await pick('处理工单')
  await text('处理问题', dialog)
  assert.equal(await dialog.getByLabel('处理状态').locator('option').filter({ hasText: '已关闭' }).count(), 0)
  assert.ok(!(await dialog.getByLabel('原始证据', { exact: false }).inputValue()).includes('09207'))
  await pick('取消')
  await take('上一步')
  await take('上一步')
  await prepare(original)
  await take('查看验算底稿')
  await pick('新一轮验算')
  await pick('复用第 1 轮样例')
  await execute('通过')
  await pick('返回访谈')
  await text('本组仍有 1 项验算问题，请核对复测或变更依据。', desk)
  await take('验算问题')
  await text('原样核对，结构、日期、输入和业务预期一致', dialog)
  await fit()
  await shot('trial-cases')
  await dialog.getByLabel('核实依据', { exact: true }).fill('T-014-2')
  await dialog.getByLabel('实际处理人', { exact: true }).fill('取数顾问')
  await dialog.getByLabel('核实分类', { exact: true }).selectOption('实施问题')
  await dialog.getByLabel('核实结论', { exact: true }).fill('已恢复仅自营的取数条件，复测委托贷款不再纳入。')
  await dialog.getByLabel('已核对首轮', { exact: false }).check()
  await pick('确认结案')
  await text('已关闭 · 取数范围 · 原样复测', dialog)
  await text('第 2 轮底稿', dialog)
  await fit()
  await shot('trial-cases-done')
  await pick('返回访谈')
  await text('本组 1 项验算问题 · 0 项待核实', desk)
  await desk.locator('.mt-sign textarea').fill('业务确认和原样复测关闭后提交')
  await check(desk.locator('.mt-sign'))
  await take('生成 Mapping 版本')
  await button('进入源表联调', desk).waitFor()
  await go('问题台账')
  await hit('更多筛选')
  await p.getByLabel('问题来源').selectOption('trial')
  await hit('访谈验算 · 第 1 轮 · 取数范围')
  await take('验算问题')
  await text('第 2 轮底稿', dialog)
  await pick('第 2 轮底稿')
  await text('通过', dialog.locator('.tv-stats'))
  await fit()
})
