/** Multi-code triggers, named exceptions and retained source evidence. */
const run = require('./scenario.cjs')
run('compound', async ({ p, hit, go, text, dialog, button, check, close, fit, shot, assert }) => {
  const desk = p.locator('main .rb-desk').first(),
    form = desk.locator('.rb-form').first()
  const clause = '当状态为“01”或“02”且业务类型为“A”时，逾期天数必填，核销标志为“Y”除外。'
  const fields = ['合同号', '状态', '业务类型', '核销标志', '逾期天数']
  const keys = ['ID', 'STATE', 'TYPE', 'WO', 'LATE']
  await go('法规与需求')
  await hit('生成质量规则')
  await text('贷款明细演练')
  await hit('粘贴条款', desk)
  await desk.getByLabel('文件名称及文号').fill('贷款明细质量通知 · 合成演练')
  await desk.getByLabel('条款原文').fill('第一条 ' + clause)
  await desk.getByLabel('表名或文件名').fill('LOAN')
  await desk
    .getByLabel('检查字段 · ')
    .fill(fields.map((field, i) => [keys[i], field, 'CHAR(10)', i ? 'N' : 'Y'].join('\t')).join('\n'))
  await hit('研判条款', desk)
  await text('集中核对候选')
  assert.equal(await form.getByLabel('检查类型').inputValue(), 'required_when')
  assert.equal(await form.getByLabel('参数').inputValue(), 'STATE=01|02&TYPE=A!WO=Y')
  await hit('条款审校', desk)
  await hit('拆解原文', dialog)
  await hit('触发和例外 1', dialog)
  await text('[LATE]必填', dialog)
  await text('[WO]为“Y”除外', dialog)
  assert.equal(await dialog.locator('.ra-parts>div').count(), 3)
  await fit()
  await shot('rule-exception')
  await close()
  await hit('编辑条件', form)
  await text('核对业务含义', dialog)
  assert.equal(await dialog.getByLabel('触发码值 1').inputValue(), '01|02')
  assert.equal(await dialog.getByLabel('例外字段 1').inputValue(), 'WO')
  await dialog.getByLabel('触发码值 1').fill('01、01')
  await text('STATE 存在重复码值', dialog)
  assert(await button('写入规则', dialog).isDisabled())
  await dialog.getByLabel('触发码值 1').fill('02、01')
  await text(
    '当 状态 为 “02” 或 “01”，且 业务类型 为 “A” 时，逾期天数 必填。以下情况除外，核销标志 为 “Y”。',
    dialog,
  )
  await fit()
  await shot('compound-rule')
  await hit('写入规则', dialog)
  assert.equal(await form.getByLabel('参数').inputValue(), 'STATE=02|01&TYPE=A!WO=Y')
  await hit('保存草稿', desk)
  await text('已保存 R1')
  await go('数据测试')
  const w = p.locator('.qa-wizard[open]'),
    panel = p.locator('.qa-panel'),
    coverage = panel.locator('.qa-conditions')
  await hit('新建单表测试', panel)
  const name = '合成贷款明细.csv'
  const rows = [
    fields.join(','),
    'DK0001,02,A,N,8',
    'DK0002,01,A,Y,',
    'DK0003,01,B,,',
    'DK0004,01,A,N,5',
    'DK0005,00,A,N,',
  ]
  await w
    .getByLabel('上传待测明细材料')
    .setInputFiles({ name, mimeType: 'text/csv', buffer: Buffer.from(rows.join('\n') + '\n') })
  await text('DK0003', w)
  await w.getByLabel('计划名称').fill('逾期天数 · 核销例外')
  await hit('检查规则', w)
  await w.getByLabel('加入业务键').selectOption('合同号')
  await hit('添加规则', w)
  await w.getByLabel('规则编号 1').fill('LATE-01')
  await w.getByLabel('检查字段 1').selectOption('逾期天数')
  await w.getByLabel('检查项 1').selectOption('required_when')
  await hit('编辑条件', w)
  await dialog.getByLabel('触发字段 1').selectOption('状态')
  await dialog.getByLabel('触发码值 1').fill('01、02')
  await hit('增加触发条件', dialog)
  await dialog.getByLabel('触发字段 2').selectOption('业务类型')
  await dialog.getByLabel('触发码值 2').fill('A')
  await hit('增加例外条件', dialog)
  await dialog.getByLabel('例外字段 1').selectOption('核销标志')
  await dialog.getByLabel('例外码值 1').fill('Y')
  await fit()
  await hit('写入规则', dialog)
  assert.equal(await w.getByLabel('参数 1').inputValue(), '状态=01|02&业务类型=A!核销标志=Y')
  await w.getByLabel('口径说明 1').fill(clause)
  await hit('预检计划', w)
  await text('表头和 1 条规则预检通过', w)
  await check()
  await hit('开始测试', w)
  await panel.getByRole('heading').filter({ hasText: name }).first().waitFor()
  await text('条件覆盖', coverage)
  await coverage.locator('button.qc-title').click()
  assert.deepEqual(await coverage.locator('dd').allTextContents(), ['2', '2', '0', '0'])
  await text('核对例外源行', coverage)
  await fit()
  await shot('compound-summary')
  await hit('第 3 行', coverage)
  await text('本轮 · 源行 3', dialog)
  await text('例外字段', dialog)
  await text('符合例外', dialog)
  await text('DK0002', dialog)
  await fit()
  await shot('compound-evidence')
  await close()
  await go('交付批次')
  await hit('新建批次')
  const upload = async (side) => {
    const lines = [
      '业务编号,报送日期,机构号,币种,余额,状态,业务类型,核销标志,逾期天数',
      'DK0001,2026-11-30,001,CNY,120,02,A,N,8',
      'DK0002,2026-11-30,001,CNY,202,01,A,' + (side === '基准' ? 'N,6' : 'Y,'),
      'DK0003,2026-11-30,001,CNY,310,02,B,N,',
    ]
    await p.getByLabel('上传' + side + '材料', { exact: true }).setInputFiles({
      name: side + '.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from(lines.join('\n') + '\n'),
    })
  }
  await upload('本次')
  await upload('基准')
  await p.locator('.bw-sample').nth(1).waitFor()
  await hit('下一步')
  await hit('下一步')
  await hit('添加规则')
  await dialog.getByLabel('规则字段1').selectOption('逾期天数')
  await dialog.getByLabel('检查方式').selectOption('required_when')
  await dialog.getByLabel('参数', { exact: true }).fill('状态=01|02&业务类型=A')
  await hit('编辑条件', dialog)
  await hit('增加例外条件', dialog)
  await dialog.getByLabel('例外字段 1').selectOption('核销标志')
  await dialog.getByLabel('例外码值 1').fill('Y')
  await hit('写入规则', dialog)
  await dialog.getByLabel('规则说明').fill(clause)
  await check()
  await hit('开始核对')
  await dialog.waitFor({ state: 'hidden' })
  await text('查看触发范围')
  await hit('查看触发范围')
  await text('符合例外 1', dialog)
  await text('DK0002', dialog)
  await fit()
  await shot('compound-batch')
  await close()
})
