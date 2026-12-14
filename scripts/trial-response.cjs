/** Complete the return by editing only the answer cells of the exported workbook. */
const { execFileSync } = require('node:child_process')
module.exports = async ({
  p,
  python,
  desk,
  choose,
  dialog,
  check,
  assert,
  text,
  shot,
  fit,
  take,
  button,
}) => {
  const label = (s) => desk.getByLabel(s).first()
  await choose('发起或回收补访')
  await fit()
  await shot('tri-form')
  const [dl] = await Promise.all([p.waitForEvent('download'), take('下载业务答复表')])
  const returned = execFileSync(python, [
    '-c',
    String.raw`
from server import mapping_excel as excel
from server.test_trial_response import fill
from pathlib import Path
import base64,sys
book=excel.read_workbook("问卷.xlsx",base64.b64encode(Path(sys.argv[1]).read_bytes()).decode())['sheets']
assert len(book)==2 and "1877" not in str(book) and "K01" not in str(book)
sys.stdout.buffer.write(excel.write_workbook(fill(book)))
`,
    await dl.path(),
  ])
  await dialog
    .getByLabel('上传补访答复')
    .setInputFiles({
      name: '信贷业务答复.xlsx',
      buffer: returned,
      mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    })
  await text('采用候选', dialog.locator('.tre-banner'))
  assert.equal(await dialog.locator('.tre-table tbody tr').count(), 6)
  await fit()
  await shot('tri-reply')
  assert(await button('带回六项答复', dialog).isDisabled())
  await check()
  await take('带回六项答复')
  await choose('查看补访答复')
  await fit()
  await choose('核实原因')
  await label('系统加工逻辑').check()
  await label('人工调整').check()
  await label('审批与风险状态').selectOption('审批可核对')
  await label('调整事实').fill('演练调前值与报送原件有差异，按历史归档记录核对')
  await label('审批编号或存放位置').fill('T13-调整审批')
  await label('责任人或岗位').fill('贷款取数实施组')
  await label('计划完成日期').fill('2027-01-31')
  await choose('用取数试算生成事实摘要')
  assert((await label('核实结论与影响').inputValue()).includes('posted_fen'))
  await label('处置措施').fill('按信贷岗确认的本金范围调整信用贷款来源，重新联调并核实历史更正。')
  await label('复测条件').fill('相同源表、相同日期和币种、复核独立凭据与修复结果')
  for (const k of ['加工依据', '历史报送', '审批凭证']) {
    await choose('＋ ' + k)
    await label(k + '定位').fill('项目归档 T13 · ' + k)
  }
  await choose('预检处置')
  await text('确认提交')
  await desk.locator('input[type=checkbox]').first().check()
  await choose('确认提交')
  await choose('通过复核')
  await label('处理意见').fill('已核对独立业务凭据、签发文件及试算中的范围外变化，复核后仍需正式复测')
  await label('允许按本次补访取法').check()
  await label('改版核准凭据').fill('授信实施核准单 TH-2026-13')
  await label('已核对所选调查版本').check()
  await choose('确认通过复核')
  await choose('预检补访转版')
  await text('posted_fen', dialog.locator('.tre-table'))
  assert.equal(await dialog.locator('.tre-bindings div').count(), 5)
  assert(await button('归档 V2 并联调', dialog).isDisabled())
  await dialog.getByLabel('改版说明').fill('按月末账载本金取数，保持各渠道防重和复合关联键不变')
  await check()
  await fit()
  await shot('tri-transfer')
  await take('归档 V2 并联调')
  await button('查看改版联调', desk).waitFor()
  await choose('验证处置')
  assert(await button('确认验证处置', desk).isDisabled())
  await choose('验证处置')
  await choose('查看改版联调')
  await text('核验通过，已归档到项目材料')
  const grid = p.locator('.ex-grid:visible').first()
  const amount = grid.getByText('1877.00', { exact: true }).first()
  await amount.scrollIntoViewIfNeeded()
  await text('1877.00', grid)
  await grid.getByRole('button', { name: '查看组成' }).first().click()
  await text('1877.00 元', dialog)
  await text('K01', dialog)
  await text('7601', dialog)
  await shot('tri-result')
  await take('返回')
}
