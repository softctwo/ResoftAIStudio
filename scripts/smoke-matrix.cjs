/** Pasted Excel area, missing pairs, scope filtering, retained dimensions on retest. */
const run = require('./scenario.cjs')
run('matrix', async ({ p, go, hit, text, button, check, dialog, fit, shot, assert }) => {
  const wizard = p.locator('.qa-wizard[open]'),
    panel = p.locator('.qa-panel')
  const box = wizard.getByLabel('应报组合清单', { exact: true })
  const manifest = '机构号\t币种\n0100\tCNY\n0101\tUSD'
  await go('数据测试')
  await hit('演练复测流程')
  await text('合成信贷明细-第1轮.csv', dialog)
  await hit('检查规则', wizard)
  await wizard.getByLabel('范围核对方式').selectOption('select')
  await hit('按应报组合核对', wizard)
  await wizard.getByLabel('清单依据').fill('合成测试 · 信贷组应报范围确认单 R1')
  await box.fill(manifest + '\n0100\tCNY')
  await text('第 3 项 与第 1 项重复', wizard)
  await box.fill(manifest + '\n0100\tRMB\n')
  await hit('取消组合核对', wizard)
  await hit('保留清单', wizard)
  await fit()
  await box.scrollIntoViewIfNeeded()
  await shot('matrix-plan')
  await hit('预检计划', wizard)
  await text('送测范围未通过', wizard)
  await text('应报组合有 1 项未出现，请核实源材料与确认清单', wizard)
  assert(await button('开始测试', wizard).isDisabled())
  assert.deepEqual(await wizard.locator('.qc-grid tbody td').allTextContents(), [
    '0100',
    'RMB',
    '至少 1',
    '0',
    '未出现',
  ])
  await hit('显示全部组合', wizard)
  assert.equal(await wizard.locator('.qc-grid tbody tr').count(), 3)
  await wizard.getByLabel('筛选应报组合').fill('0100')
  assert.equal(await wizard.locator('.qc-grid tbody tr').count(), 2)
  await wizard.getByLabel('筛选应报组合').fill('')
  await fit()
  await wizard.locator('.dialog-body').evaluate((e) => e.scrollTo(0, 0))
  await shot('matrix-hold')
  await hit('上一步', wizard)
  await box.fill(manifest)
  await wizard.getByLabel('清单依据').fill('合成测试 · 信贷组核实本次材料归属范围 R2')
  for (const second of [false, true]) {
    if (second) {
      await hit('发起复测', panel)
      await hit('完整修复样本', dialog)
      await hit('锁定口径', wizard)
      assert.equal(await box.count(), 0)
      assert.equal(await wizard.locator('.qc-grid tbody tr').count(), 2)
    }
    await hit('预检计划', wizard)
    await text('送测范围已核对', wizard)
    await text('符合 2 / 2 项', wizard)
    await text('不在应报组合清单', wizard)
    assert.deepEqual(await wizard.locator('.qc-grid tbody td').allTextContents(), [
      '0100',
      'CNY',
      '至少 1',
      '13',
      '符合',
      '0101',
      'USD',
      '至少 1',
      '2',
      '符合',
    ])
    await fit()
    await check()
    await hit(second ? '开始复测' : '开始测试', wizard)
    await text('共 ' + (second ? 0 : 4) + ' 项异常', panel)
    await panel.locator('details.qp-report summary').first().click()
    await text('符合 2 / 2 项', panel)
    await fit()
    if (!second) await shot('matrix-run')
  }

  // Download a real workbook and exercise fixed controls, a zero declaration and three sheets.
  await hit('新建单表测试', panel)
  const download = p.waitForEvent('download')
  await hit('下载应报组合演练表', wizard)
  const xlsx = await download
  assert.equal(xlsx.suggestedFilename(), 'Quality-Roster.xlsx')
  const upload = async () => {
    await wizard.getByLabel('上传待测明细材料').setInputFiles({
      name: '合成应报明细.xlsx',
      mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      buffer: require('node:fs').readFileSync(await xlsx.path()),
    })
    await text('合成应报明细.xlsx', wizard)
  }
  const sheet = async (name) => {
    await wizard.locator('.bw-selectors select').selectOption(name)
    await wizard.getByText('A02', { exact: true }).first().waitFor()
  }
  await upload()
  await sheet('首次取数')
  await wizard.getByLabel('计划名称').fill('合成练习 · 11 月末余额明细')
  await hit('检查规则', wizard)
  await wizard.getByLabel('范围核对方式').selectOption('strict')
  await hit('用 报告日 核对日期', wizard)
  await wizard.getByLabel('本次报告日').fill('2026-11-30')
  await hit('按应报组合核对', wizard)
  await wizard.getByLabel('清单依据').fill('合成应报清单 R1')
  const expected = '机构号\t币种\t应报行数\n0001\tCNY\t2\n0001\tUSD\t1\n0002\tCNY\t0\n0002\tUSD\t2\n'
  await box.fill(expected)
  await wizard.getByLabel('加入业务键').selectOption('合同号')
  await hit('添加规则', wizard)
  await wizard.getByLabel('检查字段 1').selectOption('余额')
  await wizard.getByLabel('口径说明 1').fill('核实贷款余额是否缺失')
  await hit('预检计划', wizard)
  await text('送测范围未通过', wizard)
  await text('应报组合有 2 项行数不足，请核实源材料与确认清单', wizard)
  await text('应报组合有 2 项行数超出，请核实源材料与确认清单', wizard)
  assert.equal(await wizard.locator('.qc-grid tbody tr').count(), 4)
  await fit()
  await wizard.locator('.dialog-body').evaluate((e) => e.scrollTo(0, 0))
  await shot('matrix-exact')
  await hit('上一步', wizard)
  assert.equal((await box.inputValue()).trimEnd(), expected.trimEnd())
  await hit('上一步', wizard)
  for (const second of [false, true]) {
    if (second) {
      await hit('发起复测', panel)
      await upload()
    }
    await sheet(second ? '余额修正' : '范围修正')
    await hit(second ? '锁定口径' : '检查规则', wizard)
    await hit('预检计划', wizard)
    await text('符合 4 / 4 项', wizard)
    assert.deepEqual(await wizard.locator('.qc-grid tbody tr').nth(2).locator('td').allTextContents(), [
      '0002',
      'CNY',
      '0',
      '0',
      '符合',
    ])
    await fit()
    await check()
    await hit(second ? '开始复测' : '开始测试', wizard)
    await text('共 ' + (second ? 0 : 1) + ' 项异常', panel)
    await panel.locator('details.qp-report summary').first().click()
    await text('符合 4 / 4 项', panel)
    await fit()
    if (!second) await shot('matrix-exact-run')
  }
})
