const run = require('./scenario.cjs')
run('cross', async ({ p, go, hit, button, text, dialog, check, fit, shot, assert, close }) => {
  const panel = p.locator('.qa-panel')
  await go('合规校验')
  await hit('跨表勾稽')
  await text('按机构和币种核对多套报表')
  const template = p.waitForEvent('download')
  await hit('勾稽计划模板', panel)
  const file = await template
  await hit('新建跨表勾稽')
  await dialog.getByLabel('选择勾稽计划文件').setInputFiles({
    name: '三表.xlsx',
    mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    buffer: require('node:fs').readFileSync(await file.path()),
  })
  await hit('使用此计划', dialog)
  await text('已就绪 0 / 3 张来源表', dialog)
  await close()
  await hit('三表演练', panel)
  await text('已就绪 3 / 3 张来源表', dialog)
  await shot('cross-bind')
  await fit()
  await hit('配置指标与关系', dialog)
  await text('共同维度', dialog)
  await fit()
  await shot('cross-grid')
  await hit('预检计划', dialog)
  await text('A1 = C1 + C2', dialog)
  await fit()
  await check()
  await hit('开始勾稽', dialog)
  await button('核查 X01', panel).waitFor()
  await text('4 组异常', panel)
  await fit()
  await shot('cross')
  await hit('生成排查顺序', panel)
  await text('1. 定位报表粒度', panel)
  await hit('核查 X01', panel)
  await hit('追溯源行', panel)
  await hit('查看贡献 B1', dialog)
  await text('LN0', dialog)
  await fit()
  await shot('cross-detail')
  await close()
  for (const [stage, n] of [
    ['部分修复', 2],
    ['完整修复', 0],
  ]) {
    await hit('发起勾稽复测', panel)
    await hit(stage, dialog)
    await hit('预检计划', dialog)
    await dialog.locator('input[type=checkbox]').waitFor()
    await check()
    await hit('开始复测', dialog)
    await text(n + ' 项阻断', panel)
    if (n === 2) {
      await hit('本轮消除 6', panel)
      await panel.getByLabel('核对原因').selectOption('通过')
      await hit('追溯源行', panel)
      await hit('上一轮', dialog)
      await dialog
        .getByText(/R1.*合成演练/)
        .first()
        .waitFor()
      await fit()
      await shot('cross-before')
      await close()
    }
  }
  await hit('确认复测结论', panel)
  await dialog.locator('textarea').fill('核实三表的上轮差额与重复来源行，当前复测通过。')
  await check()
  await hit('确认关闭 5 单', dialog)
  await text('已确认关闭 5 张问题单', panel)
  await hit('内部底稿', panel)
  await check()
  const zipped = p.waitForEvent('download')
  await hit('下载 ZIP', dialog)
  assert.match((await zipped).suggestedFilename(), /\.zip$/)
  await hit('执行记录', panel)
  await hit('打开跨表勾稽', dialog)
  await text('0 项阻断', panel)
  await hit('新建跨表勾稽', panel)
  await dialog.getByLabel('计划名称').fill('两表项目实际核对')
  await dialog.getByLabel('报告日', { exact: true }).fill('2026-09-30')
  for (const [n, raw] of [
    '报告日,机构,币种,金额\n20260930,002,CNY,112.50\n',
    '报告日,机构,币种,金额\n20260930,002,CNY,100\n20260930,002,CNY,12.50\n',
  ].entries()) {
    if (n) await dialog.locator('nav button').nth(n).click()
    await dialog
      .locator('.qa-input input[type=file]')
      .nth(n)
      .setInputFiles({ name: '文件' + n + '.csv', mimeType: 'text/csv', buffer: Buffer.from(raw) })
    await text('已就绪 ' + (n + 1) + ' / 2 张来源表', dialog)
  }
  await hit('配置指标与关系', dialog)
  for (const id of ['A1', 'B1']) {
    await dialog.getByLabel(id + ' 名称').fill('测试' + id)
    await dialog.getByLabel(id + ' 取值列').selectOption('金额')
  }
  await dialog.getByLabel('X01 核对目标').fill('核对金额')
  await dialog.getByLabel('X01 检查依据').fill('内部测试约定')
  await hit('预检计划', dialog)
  await dialog.locator('input[type=checkbox]').waitFor()
  await check()
  await hit('开始勾稽', dialog)
  await panel.locator('h2').filter({ hasText: '两表项目实际核对' }).waitFor()
  await text('0 项阻断', panel)
  await fit()
})
