const scenario = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
scenario('delta-replay', async ({ p, go, hit, text, dialog, fit, shot, assert, button, check, dir }) => {
  await p.locator('.project-switch').click()
  await hit('新建项目')
  await p.getByPlaceholder('输入银行与项目名称').fill('合成项目 · 贷款明细交付')
  await hit('创建项目')
  await p.locator('.project-switch').filter({ hasText: '合成项目 · 贷款明细交付' }).waitFor()
  const project = await p.evaluate(() => localStorage.getItem('project'))
  execFileSync('python3', [
    '-c',
    [
      'from server import workbench,test_delta_replay',
      'import sys',
      't=test_delta_replay.Replay()',
      't.s,t.p=workbench.Workbench(sys.argv[1]),sys.argv[2]',
      'try:',
      ' t.setup()',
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
  await hit('带入取数依据')

  await hit('同源回放')
  await text('同源对照 V1 与 V2')
  await fit()
  assert(await button('准备源表').isDisabled())
  await dialog.getByLabel('回放输出金额单位').selectOption('元')
  await shot('replay-plan')
  await hit('准备源表')
  const [dl] = await Promise.all([p.waitForEvent('download'), hit('下载源表模板')])
  const book = execFileSync('python3', [
    '-c',
    [
      'import sys,base64,pathlib',
      'from server import mapping_excel as mx',
      'b=mx.read_workbook("a.xlsx",base64.b64encode(pathlib.Path(sys.argv[1]).read_bytes()).decode())["sheets"]',
      'assert b[0]["name"]=="源表01" and b[-1]["name"]=="同源取数说明"',
      'b[0]["rows"].append(["01"," B1 ","400","cny","0","2026-11-30","SELF"])',
      'sys.stdout.buffer.write(mx.write_workbook(b))',
    ].join('\n'),
    await dl.path(),
  ])
  const mimeType = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
  await dialog
    .locator('input[aria-label="导入整套快照"]')
    .setInputFiles({ name: '信贷日终.xlsx', mimeType, buffer: book })
  await text('已对齐 1 / 1 张源表')
  assert(await button('运行回放').isDisabled())
  await dialog.getByLabel('回放快照依据').fill('信贷日终 2026-11-30 批次 L-230 原始快照')
  await fit()
  await shot('replay-bind')
  await hit('运行回放')
  await text('关联版本吻合基准')
  await text('两版无变化')
  await text('ODS_LOAN.PRIN_FEN · 行 2')
  await fit()
  await shot('replay-run')
  await dialog.locator('.rpv-grid button').filter({ hasText: 'ORG_NO' }).click()
  await text('ODS_LOAN.BRANCH_ID · 行 2')
  assert(await button('带入回放证据').isDisabled())
  await check()
  await hit('带入回放证据')
  await button('重做回放').waitFor()
  assert(await button('重新反查取数').isDisabled())
  await hit('核实原因')
  await hit('用回放结果生成事实摘要')
  assert.match(
    await p
      .getByPlaceholder('写明什么证据支持判断、影响哪张报表和哪些数据，列出仍待核实的问题')
      .first()
      .inputValue(),
    /关联版本吻合基准/,
  )
  await hit('保存调查草稿')
  await text('已保存 R1')
  await hit('上一步')
  await hit('查看回放结果')
  await text('同本次')
  await fit()
  await hit('返回调查')
  await hit('解除回放引用')
  await hit('确认解除回放引用')
  await button('同源回放').waitFor()
  await hit('解除取数引用')
  await hit('确认解除取数引用')
  await button('反查 Mapping').waitFor()
  assert.equal(await button('查看回放结果').count(), 0)
})
