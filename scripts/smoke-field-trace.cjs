const scenario = require('./scenario.cjs')
scenario('field-trace', async ({ p, hit, text, go, dialog, fit, shot, check, assert, button, close }) => {
  await go('交付批次')
  await hit('报文比对')
  await dialog.getByLabel('批次名称').fill('纯属性核对')
  const day = await dialog.locator('input[type=date]').first().inputValue()
  async function upload(label, body) {
    await dialog
      .getByLabel('导入' + label + '报文')
      .setInputFiles({ name: label + '.csv', mimeType: 'text/csv', buffer: Buffer.from(body) })
    await dialog
      .locator('select[aria-label="' + label + '已有文件"] option:checked')
      .filter({ hasText: label + '.csv' })
      .waitFor({ state: 'attached' })
  }
  await upload('本次', 'id,状态,起息日,旧编号\n001,1,2026-01-02,2001')
  await upload('基准', 'status,id,起息日\n01,001,2026-01-02')
  await hit('识别字段', dialog)
  await text('3 项待补全')
  await dialog.getByLabel('基准列 2', { exact: true }).selectOption('status')
  await dialog.getByLabel('比较方式 4', { exact: true }).selectOption('omit')
  await dialog.getByLabel('排除依据 4', { exact: true }).fill('已停用，核对时只用有效编号')
  await hit('预检业务键')
  await text('排除 1 列')
  await check()
  await hit('提交报文比对')
  await text('异常字段或说明')
  await text('状态 · 取值不同')
  await fit()
  await hit('调查这笔差异')

  await text('核实非金额证据')
  await hit('追查字段')
  await text('已选 1 个字段 · 1 处差异')
  await fit()
  await shot('field-scope')
  await hit('匹配底稿列')
  await dialog.getByLabel('上传独立应报材料').setInputFiles({
    name: '独立核实.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from('id,报告日,状态\n001,' + day + ',01\n'),
  })
  const basis = (stage) => dialog.getByLabel(stage + '依据', { exact: true })
  await basis('独立应报').fill('原始凭据，逐笔重算')
  await hit('核对原始值')
  await text('本次偏离')
  await fit()
  await close()
  await hit('追查字段')
  await text('已选 1 个字段 · 1 处差异')
  const pending = p.waitForEvent('download')
  await hit('下载取证表')
  const xlsx = await pending
  const returned = require('node:child_process').execFileSync('python3', [
    '-c',
    [
      'from server import mapping_excel as m',
      'from pathlib import Path',
      'import base64,sys',
      't=m.read_workbook("回收.xlsx",base64.b64encode(Path(sys.argv[1]).read_bytes()).decode())["sheets"]',
      's={v["name"]:v["rows"] for v in t}',
      's["独立应报"][1][2]="01"',
      's["源系统"][1][2]="01"',
      's["加工产出"][1][2]="1"',
      'sys.stdout.buffer.write(m.write_workbook(t))',
    ].join('\n'),
    await xlsx.path(),
  ])
  await dialog.getByLabel('回收字段取证表').setInputFiles({
    name: '状态逐笔取证.xlsx',
    mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    buffer: returned,
  })
  for (const [stage, reason] of [
    ['独立应报', '按归档业务凭证重核状态，依据 A-17'],
    ['源系统', '系统日终导出的业务记录，批次 B-231'],
    ['加工产出', '监管明细加工日志，作业 C-76'],
  ]) {
    await dialog.locator('.df-tabs button').filter({ hasText: stage }).click()
    await basis(stage).fill(reason)
  }
  await fit()
  await shot('field-input')
  await hit('核对原始值')
  await text('加工后偏离')
  await check()
  await fit()
  await shot('field-cells')
  await hit('带入字段证据')
  await hit('查看字段证据')
  await text('加工后偏离', dialog)
  await hit('返回调查')
  await hit('核实原因')
  await hit('用已核字段生成事实摘要')
  assert.match(await p.getByLabel('核实结论与影响').first().inputValue(), /加工后偏离/)
  await hit('保存调查草稿')
  await text('已保存 R1')
  await hit('上一步')
  await hit('查看字段证据')
  await text('加工后偏离', dialog)
  await hit('返回调查')
  await hit('解除字段引用')
  await hit('确认解除字段引用')
  await button('追查字段').waitFor()
  assert.equal(await button('查看字段证据').count(), 0)
})
