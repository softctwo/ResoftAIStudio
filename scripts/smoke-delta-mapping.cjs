const scenario = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
scenario('delta-mapping', async ({ p, go, hit, text, dialog, fit, shot, assert, button, check, dir }) => {
  await p.locator('.project-switch').click()
  await hit('新建项目')
  await p.getByPlaceholder('输入银行与项目名称').fill('合成项目 · 贷款明细交付')
  await hit('创建项目')
  await p.locator('.project-switch').filter({ hasText: '合成项目 · 贷款明细交付' }).waitFor()
  const project = await p.evaluate(() => localStorage.getItem('project'))
  execFileSync('python3', [
    '-c',
    [
      'from server import workbench,test_delta_mapping',
      'import sys',
      't=test_delta_mapping.Lineage()',
      't.s,t.p=workbench.Workbench(sys.argv[1]),sys.argv[2]',
      'try:',
      ' t.meeting(); t.alter(); t.setup()',
      'finally:',
      ' t.s.workers.shutdown()',
    ].join('\n'),
    dir,
    project,
  ])
  await go('交付批次')
  await hit('调查这笔差异')
  await hit('反查 Mapping')
  await text('已关联 2 / 24 列')
  await fit()
  await dialog.getByLabel('关联工作簿').selectOption('1')
  await dialog
    .locator('select[aria-label=关联工作簿] option:checked')
    .filter({ hasText: 'V1' })
    .waitFor({ state: 'attached' })
  await text('已关联 2 / 24 列')
  await hit('清空选择')
  await text('已关联 0 / 24 列')
  await hit('恢复推荐')
  await text('已关联 2 / 24 列')
  await shot('map-links')
  await hit('核对取数与访谈')
  await text('ODS_LOAN.PRIN_FEN')
  await text('定义有变化')
  await text('P9')
  await fit()
  assert.equal(await button('带入取数依据').isDisabled(), true)
  await hit('ORG_NO', dialog)
  await text('定义一致')
  await dialog.locator('.dml-switch button').filter({ hasText: 'BALANCE' }).click()
  await dialog.getByLabel('取数版本依据').fill('以作业批次 L-230、上线记录第 4 页和字段清单 V1 为准')
  await check()
  await shot('map-investigate')
  await hit('带入取数依据')
  await hit('查看取数依据')
  await text('P9')
  await fit()
  await hit('返回调查')
  await hit('核实原因')
  await hit('带入回访与复验清单')
  const action = await p.getByPlaceholder('修复方案、负责人和验收材料').first().inputValue()
  assert.match(action, /舍入位数/)
  assert.match(action, /发布单/)
  await hit('保存调查草稿')
  await text('已保存 R1')
  await hit('上一步')
  await hit('查看取数依据')
  await text('定义有变化')
  await hit('返回调查')
  await hit('解除取数引用')
  await hit('确认解除取数引用')
  await button('反查 Mapping').waitFor()
  assert.equal(await button('查看取数依据').count(), 0)
})
