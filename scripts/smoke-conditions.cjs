/** A missing value cannot be fixed just by changing the trigger. */
const run = require('./scenario.cjs')
run('conditions', async ({ p, go, check, hit, fit, button, close, shot, text, dialog, assert }) => {
  const w = p.locator('.qa-wizard[open]'),
    panel = p.locator('.qa-panel'),
    coverage = panel.locator('.qa-conditions')
  const round = async (stage, changed) => {
    const name = '逾期贷款核实-' + stage + '.csv'
    await hit(stage === 1 ? '新建单表测试' : '发起复测', panel)
    const lines = [
      '合同号,机构号,贷款状态,逾期天数',
      'DK0001,001,' + changed,
      'DK0002,001,00,',
      'DK0003,002,01,12',
    ]
    await w
      .getByLabel('上传待测明细材料')
      .setInputFiles({ name, mimeType: 'text/csv', buffer: Buffer.from(lines.join('\n') + '\n') })
    await text('DK0003', w)
    if (stage === 1) {
      await w.getByLabel('计划名称').fill('信贷明细 · 逾期天数复核')
      await hit('检查规则', w)
      await w.getByLabel('加入业务键').selectOption('合同号')
      await hit('添加规则', w)
      await w.getByLabel('规则编号 1').fill('LATE-01')
      await w.getByLabel('检查字段 1').selectOption('逾期天数')
      await w.getByLabel('检查项 1').selectOption('required_if')
      await w.getByLabel('参数 1').fill('贷款状态=01')
      await w.getByLabel('口径说明 1').fill('贷款状态 01 时应报逾期天数')
    } else await hit('锁定口径', w)
    await hit('预检计划', w)
    await text('表头和 1 条规则预检通过', w)
    await check()
    await hit(stage === 1 ? '开始测试' : '开始复测', w)
    await panel.getByRole('heading').filter({ hasText: name }).first().waitFor()
    await text('条件覆盖', coverage)
    await fit()
  }
  await go('数据测试')
  await round(1, '01,')
  await text('共 1 项异常', panel)
  await coverage.locator('button.qc-title').click()
  const stats = () => coverage.locator('dd').allTextContents()
  assert.deepEqual(await stats(), ['2', '1', '0', '0'])
  await round(2, '00,')
  await text('条件未触发 1', panel)
  assert.deepEqual(await stats(), ['1', '2', '0', '1'])
  assert.equal(await button('确认复测', panel).count(), 0)
  await shot('condition-scope')
  await hit('第 2 行', coverage)
  await text('本轮 · 源行 2', dialog)
  await text('触发字段', dialog)
  await text('00', dialog)
  await text('01', dialog)
  await fit()
  await shot('condition-inspect')
  await close()
  await round(3, ' 01,')
  assert.deepEqual(await stats(), ['1', '1', '1', '1'])
  await coverage.getByLabel('待核源行号').fill('2')
  await hit('查原行', coverage)
  await text('" 01"', dialog)
  await close()
  await round(4, '01,7')
  await text('复测已覆盖全部原业务键', panel)
  await hit('确认复测', panel)
  await dialog.locator('textarea').fill('核实原始贷款状态和逾期起算日后，已补齐天数。')
  await check()
  await hit('确认关闭 1 单', dialog)
  await text('1 张已关闭', panel)
})
