/** A mixed-institution file must pass the published perimeter before its QA rules can run. */
const run = require('./scenario.cjs')
run('population', async ({ p, go, hit, text, button, check, dialog, fit, shot, close, assert }) => {
  const wizard = p.locator('.qa-wizard[open]'),
    panel = p.locator('.qa-panel'),
    desk = p.locator('main .rb-desk').first()
  const set = async (root, mode, codes) => {
    await root.getByLabel('范围核对方式').selectOption(mode)
    await hit('用 机构号 核对机构', root)
    await root.getByLabel('第 1 组范围代码').fill(codes)
  }
  await go('数据测试')
  await hit('演练复测流程')
  await text('合成信贷明细-第1轮.csv', dialog)
  await hit('检查规则', wizard)
  await set(wizard, 'strict', '0101\n0102\n0109')
  await hit('预检计划', wizard)
  await text('送测范围未通过', wizard)
  await text('要求整份材料一致，发现 30 行不在指定范围', wizard)
  await text('机构号 有 1 个必需代码在参检记录中未出现', wizard)
  assert(await button('开始测试', wizard).isDisabled())
  await wizard.locator('.dialog-body').evaluate((e) => e.scrollTo(0, 0))
  await fit()
  await shot('population-hold')
  await close()
  await go('质量规则')
  await hit('贷款明细演练', desk)
  await text('集中核对候选', desk)
  await set(desk, 'select', '0101、0102')
  await desk.getByLabel('适用数据范围').fill('练习 · 机构 0101 与 0102 全部贷款')
  await desk.locator('.qp-input').scrollIntoViewIfNeeded()
  await fit()
  await shot('population-plan')
  await hit('集中核对候选', desk)
  await text('确认所选 0 条', dialog)
  await check()
  await dialog.getByLabel('共同核对依据').fill('已核对两家机构本期应报记录、借据号和取数口径。')
  await hit('确认所选 10 条', dialog)
  for (const id of ['P009', 'P012']) {
    await desk.locator('.rb-list button').filter({ hasText: id }).click()
    await hit('人工核验', desk)
    await desk.getByLabel('核对依据').fill('保留信贷组单独核实的检查记录')
    await hit('确认并继续', desk)
  }
  await hit('运行正反例', desk)
  await text('送测范围 · 按范围取数', desk)
  await hit('核对发布', desk)
  await desk.getByLabel('发布依据').fill('本期按签字机构清单核实')
  await check(desk)
  await hit('发布到项目', desk)
  await hit('启动合规校验', desk)
  for (const [stage, num] of [
    ['', 2],
    ['完整修复样本', 0],
  ]) {
    if (stage) {
      await hit('发起复测', panel)
      await hit(stage, dialog)
    } else await text('合成信贷明细-第1轮.csv', dialog)
    await hit('锁定口径', wizard)
    await text('送测范围 · 按范围取数', wizard)
    assert.equal(await wizard.getByLabel('范围核对方式').count(), 0)
    await hit('预检计划', wizard)
    await text('送测范围已核对', wizard)
    assert.equal(
      await wizard
        .locator('.qp-counts b')
        .allTextContents()
        .then((x) => x.join()),
      '15 行,15 行',
    )
    const start = stage ? '开始复测' : '开始测试'
    await fit()
    await wizard.locator('.dialog-body').evaluate((e) => e.scrollTo(0, 0))
    if (!stage) await shot('population-run')
    await wizard.getByLabel(/已核对材料授权/).check()
    assert(await button(start, wizard).isDisabled())
    await wizard.getByLabel(/已核实范围外的 30 行/).check()
    await hit(start, wizard)
    await text('共 ' + num + ' 项异常', panel)
    await panel.locator('details.qp-report summary').first().click()
    await text('机构号 不在范围内', panel)
    await fit()
    if (!stage) await shot('population-proof')
  }
})
