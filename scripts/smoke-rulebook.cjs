const run = require('./scenario.cjs')
run('rulebook', async ({ p, hit, button, dialog, go, text, check, fit, assert, shot }) => {
  const desk = p.locator('main .rb-desk').first()
  const wizard = p.locator('.qa-wizard[open]'),
    panel = p.locator('.qa-panel')
  await go('法规与需求')
  await hit('生成质量规则')
  await text('贷款明细演练')
  assert((await desk.getByLabel('项目发文').inputValue()).length > 0)
  await hit('粘贴条款', desk)
  await desk.getByLabel('文件名称及文号').fill('测试通知 01')
  await desk.getByLabel('条款原文').fill('第一条 贷款余额不得为空。\n第二条 币种只能为CNY、USD。')
  await desk.getByLabel('表名或文件名').fill('LOAN')
  await desk.getByLabel('检查字段 · ').fill('AMT\t贷款余额\tDECIMAL(18,2)\tN\nCCY\t币种\tCHAR(3)\tN')
  await hit('研判条款')
  await text('集中核对候选')
  assert.equal(await desk.locator('.rb-form select').first().inputValue(), 'AMT')
  await desk.getByLabel('适用起始日').fill('2026-02-01')
  await desk.getByLabel('适用数据范围').fill('示例虚拟机构 · 当期贷款明细')
  await hit('保存草稿', desk)
  await text('已保存 R1')
  await hit('新建规则集')
  await text('贷款明细演练')
  await shot('rule-prep')
  await fit()
  await hit('贷款明细演练')
  await text('集中核对候选')
  await shot('rule-design')
  await fit()
  await hit('集中核对候选')
  await text('确认所选 0 条', dialog)
  assert.equal(await dialog.locator('input[type=checkbox]').count(), 10)
  await fit()
  await check()
  await dialog
    .getByLabel('共同核对依据')
    .fill('以合同号为键，核对金额精度、码值和日期格式，有值时核对可选字段')
  await hit('确认所选 10 条', dialog)
  for (const [id, note] of [
    ['P009', '信贷组查阅经批准的豁免单'],
    ['P012', '报送组按上期明细逐项对照'],
  ]) {
    await desk.locator('.rb-list button').filter({ hasText: id }).click()
    await hit('人工核验', desk)
    await desk.getByLabel('核对依据').fill(note)
    await hit('确认并继续', desk)
  }
  await text('已逐条核对', desk)
  await hit('保存草稿')
  await text('已保存 R1')
  await go('交付批次')
  await go('质量规则')
  await hit('规则版本')
  await hit('查看', desk)
  await hit('继续编制')
  await hit('运行正反例')
  await text('自定义用例')
  await fit()
  await hit('自定义用例')
  await dialog.getByRole('button', { name: /增加用例/ }).click()
  await dialog.getByLabel('用例名称').fill('空合同号应被拦截')
  await dialog.getByLabel('预期').selectOption({ label: '通过' })
  await hit('保存用例并重跑', dialog)
  await text('空合同号应被拦截')
  await text('暂不能发布 · 1 项')
  assert(await button('核对发布').isDisabled())
  await shot('rule-review')
  await hit('自定义用例')
  await dialog.getByLabel('预期').selectOption({ label: '命中' })
  await hit('保存用例并重跑', dialog)
  await hit('核对发布')
  await desk.getByLabel('发布依据').fill('已核对合成数据与人工核验清单')
  await check(desk)
  await fit()
  await hit('发布到项目')
  await text('启动合规校验')
  await fit()
  for (const [name, ext] of [
    ['说明书', 'docx'],
    ['核验表', 'xlsx'],
    ['规则清单', 'xlsx'],
  ]) {
    const download = p.waitForEvent('download')
    await hit(name, desk)
    assert((await download).suggestedFilename().endsWith('.' + ext))
  }
  await hit('启动合规校验')
  await text('合成信贷明细-第1轮.csv', dialog)
  for (const [stage, count] of [
    ['', 10],
    ['部分修复样本', 2],
    ['完整修复样本', 0],
  ]) {
    if (stage) {
      await hit('发起复测', panel)
      await hit(stage, dialog)
    }
    await hit('锁定口径', wizard)
    await hit('预检计划', wizard)
    await text('表头和 11 条规则预检通过', wizard)
    await check()
    await hit(stage ? '开始复测' : '开始测试', wizard)
    await text('共 ' + count + ' 项异常', panel)
  }
  await hit('查看依据和问题', panel)
  await text('打开校验', desk)
  assert.equal(await desk.getByLabel('校验轮次').locator('option').count(), 3)
  assert.equal(await desk.getByRole('button', { name: '打开问题', exact: true }).count(), 4)
  await desk.getByLabel('校验轮次').selectOption({ index: 2 })
  await desk
    .locator('.mt-card')
    .filter({ hasText: '执行与问题' })
    .last()
    .evaluate((e) => e.scrollIntoView({ block: 'start' }))
  await shot('rule-impact')
  await fit()
  await hit('打开问题', desk)
  await p.locator('dialog[open]').first().waitFor()
})
