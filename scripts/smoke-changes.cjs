const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
const before = [
  '第一条 账户编号不能为空。',
  '第二条 贷款余额以人民币元为单位，保留两位小数。',
  '第三条 各机构按月报送贷款明细。',
  '第四条 按机构汇总核验。',
  '第五条 既往批次另附确认函。',
  '第六条 同一合同号和借据号的组合不得重复。',
  '第七条 核对范围包含全部分支机构。',
  '第八条 每月结束后 5 个工作日内完成报送。',
]
const after = [
  '第一条 账户编号不能为空。',
  '第二条 贷款余额以人民币万元为单位，保留四位小数。',
  '第三条 各机构按季报送贷款明细。',
  '第五条 按机构汇总核验。',
  '第六条 合同号必须跨表唯一。',
  '第七条 同一合同号和借据号的组合不得重复。',
  '第八条 核对范围不含境外分支机构。',
  '第九条 每月结束后 3 个工作日内完成报送。',
]
run('changes', async ({ p, dialog, button, hit, go, text, fit, shot, assert, check, close }) => {
  await p.locator('.project-switch').click()
  await hit('新建项目')
  await p.getByPlaceholder('输入银行与项目名称').fill('口径修订演练')
  await hit('创建项目')
  await p.locator('.project-switch').filter({ hasText: '口径修订演练' }).waitFor()
  await go('ETL 开发')
  await p.locator('input[accept=".xlsx,.csv"]').setInputFiles('docs/IT-Mapping-Example.xlsx')
  await p.locator('.toast').filter({ hasText: '已导入' }).waitFor()
  await hit('保存版本')
  await hit('确认保存')
  await dialog.waitFor({ state: 'detached' })
  await go('法规与需求')
  for (const [i, clauses] of [before, after].entries()) {
    await hit('发起监管发文解读')
    await dialog.getByLabel('任务名称').fill('贷款明细口径说明 · ' + (i ? '修订稿' : '初稿'))
    await p.locator('#param-document').fill(clauses.join('\n'))
    await hit('开始执行')
    await hit('追踪监管要求 →')
    await p.locator('.tr-grid tbody tr').filter({ hasText: clauses[1] }).waitFor()
  }
  await hit('修订比对')
  await p.locator('.dc-pair').waitFor()
  assert.match(
    await p
      .locator('.dc-after mark')
      .allTextContents()
      .then((s) => s.join('')),
    /万/,
  )
  await p.locator('.dc-suggest button').filter({ hasText: 'RPT_G01.balance' }).waitFor()
  await fit()
  await shot('changes')
  await hit('复核建议', dialog)
  await p.locator('.dc-advice').waitFor()
  await p.locator('.dc-advice button').filter({ hasText: '金额与单位' }).first().click()
  assert.equal(await p.locator('.dc-list>div').count(), 1)
  await hit('收起', dialog)
  await p.getByLabel('搜索发文差异').fill('贷款余额')
  await hit('登记问题', dialog)
  await dialog.getByLabel('责任人').fill('产品中心')
  await dialog.getByLabel('问题分类').selectOption('产品问题')
  await dialog.getByLabel('计划日期').fill('2026-12-29')
  await dialog.getByLabel('研判依据').fill('核实单位参数配置，增加元与万元换算及小数位数验证。')
  assert(await button('确认登记 1 条问题').isDisabled())
  await check()
  await hit('确认登记 1 条问题')
  await p.locator('.dc-note').filter({ hasText: '已登记 1 条问题' }).waitFor()
  await p.locator('.dc-tabs button').filter({ hasText: '有差异' }).click()
  await p.locator('.dc-verdict').waitFor()
  await p.locator('.dc-list>div').filter({ hasText: '仅当前版' }).locator('input').first().check()
  await p.locator('.dc-list>div').filter({ hasText: '仅对照版' }).locator('input').first().check()
  await hit('合并配对')
  await dialog.getByLabel('研判依据').fill('演练人工调整配对，需按原件复核。')
  await check()
  await hit('确认合并配对')
  await p.locator('.dc-note').filter({ hasText: '第 2 次' }).waitFor()
  await p.locator('.dc-list>div').filter({ hasText: '按季报送' }).locator('button').click()
  await hit('无需调整')
  await dialog.getByLabel('研判依据').fill('只核对本期测试环境，核实当前不涉及调度变更。')
  await check()
  await hit('确认无需调整')
  await p.locator('.dc-note').filter({ hasText: '第 3 次' }).waitFor()
  await hit('研判记录')
  await p
    .locator('.dc-history')
    .getByText(/测试环境/)
    .waitFor()
  await hit('导出底稿')
  await check()
  const [download] = await Promise.all([p.waitForEvent('download'), hit('下载 Excel')])
  execFileSync('python3', [
    '-c',
    "from server.mapping_excel import read_workbook;import base64,sys; y=read_workbook('changes.xlsx',base64.b64encode(open(sys.argv[1],'rb').read()).decode()); assert len(y['sheets'])==7 and len(y['sheets'][-1]['rows'])==5",
    await download.path(),
  ])
  await close()
  await go('问题台账')
  await hit('发文比对 V1 → V2')
  await p
    .locator('.dc-verdict')
    .getByText(/核实单位参数/)
    .waitFor()
  await shot('changes-case')
  await p.locator('.dc-after .dc-source button').first().click()
  await p.locator('.tr-original').filter({ hasText: '万元' }).waitFor()
  await close()
})
