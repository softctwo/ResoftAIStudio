const scenario = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
scenario('compose-replay', async ({ p, go, hit, text, dialog, fit, shot, assert, button, check, dir }) => {
  await p.locator('.project-switch').click()
  await hit('新建项目')
  await p.getByPlaceholder('输入银行与项目名称').fill('合成项目 · 贷款报送复核')
  await hit('创建项目')
  await p.locator('.project-switch').filter({ hasText: '合成项目 · 贷款报送复核' }).waitFor()
  const { join } = require('node:path')
  const { readdirSync } = require('node:fs')
  await go('差异调查')
  const [lab] = await Promise.all([p.waitForEvent('download'), hit('下载两版回放练习')])
  assert.equal(lab.suggestedFilename(), 'RegPilot-Compose-Replay.zip')
  const folder = join(dir, 'rcp')
  execFileSync('python3', [
    '-c',
    'import zipfile,sys;z=zipfile.ZipFile(sys.argv[1]);assert z.testzip() is None and len(z.namelist())==10;z.extractall(sys.argv[2])',
    await lab.path(),
    folder,
  ])
  const pick = (n) =>
    join(
      folder,
      readdirSync(folder).find((v) => v.startsWith('0' + n + '-')),
    )
  await go('ETL 开发')
  for (const n of [1, 2]) {
    await p.locator('.mp input[type=file]').first().setInputFiles(pick(n))
    await p.locator('.mp-results').waitFor()
    await hit('组合取数')
    await p.locator('.cp-head input[type=date]').fill('2026-11-30')
    await text('结构检查通过')
    assert.equal(await p.locator('.cp-parts tbody tr').count(), n + 1)
    await hit('保存联调版本')
    await hit('确认保存', dialog)
    await p.locator('dialog').waitFor({ state: 'detached' })
    await p.getByText('工作簿已归档至 V' + n, { exact: true }).waitFor({ state: 'hidden' })
  }
  await go('交付批次')
  await hit('导入两侧数据')
  await dialog.getByPlaceholder('留空时按文件名生成').fill('日终贷款 · 本金核对')
  for (const [i, side] of ['本次', '基准'].entries()) {
    await dialog.getByLabel('上传' + side + '材料').setInputFiles(pick(i + 3))
    await dialog.locator('.bw-side').nth(i).locator('table tbody tr').first().waitFor()
  }
  await hit('下一步', dialog)
  await dialog.locator('input[type=date]').fill('2026-11-30')
  for (const [i, key] of ['org_id', 'customer', 'as_of', 'ccy'].entries()) {
    if (!(await dialog.getByLabel('本次业务主键' + (i + 1)).count())) await hit('添加业务主键', dialog)
    for (const side of ['本次', '基准'])
      await dialog.getByLabel(side + '业务主键' + (i + 1)).selectOption(key)
  }
  assert.equal(await dialog.getByLabel('本次汇总维度2').inputValue(), 'ccy')
  await dialog.getByLabel('本次汇总维度1').selectOption('ccy')
  await text('本次汇总维度第 1 和第 2 项都选择了 ccy，请更换或移除重复项')
  await hit('下一步', dialog)
  await dialog.getByRole('alert').filter({ hasText: '重复项' }).waitFor()
  await dialog.getByTitle('移除汇总维度').first().click()
  for (const side of ['本次', '基准']) {
    await dialog.getByLabel(side + '汇总维度1').selectOption('ccy')
    await dialog.getByLabel(side + '金额字段').selectOption('principal')
    await dialog.getByLabel(side + '原始单位').selectOption('元')
  }
  await hit('下一步', dialog)
  await dialog.getByText('我已核实两侧材料的报送日期、取数范围、主键和金额单位').click()
  await hit('开始核对', dialog)
  await button('调查这笔差异').waitFor()
  await hit('差异调查')
  await hit('逐项选择')
  await p.getByLabel('选中本页未调查项').first().check()
  await text('已选 2/300 项')
  await hit('研判差异')
  await hit('反查 Mapping')
  await dialog.getByLabel('关联工作簿').selectOption('1')
  await dialog
    .locator('select[aria-label=关联工作簿] option:checked')
    .filter({ hasText: 'V1' })
    .waitFor({ state: 'attached' })
  await dialog.getByLabel('对照工作簿').selectOption('2')
  await fit()
  await shot('rcp-pair')
  await hit('核对取数与访谈')
  await text('定义有变化')
  await text('分路取数约束')
  await fit()
  await dialog.getByLabel('取数版本依据').fill('以合成核实单 RC-11 标明的历史与本次取数作业为准')
  await check()
  await hit('带入取数依据')
  await hit('同源回放')
  await text('同源对照 V1 与 V2')
  assert.equal(await dialog.getByLabel('关联版对应').inputValue(), '')
  await dialog.getByLabel('关联版对应').selectOption('基准')
  await dialog.getByLabel('回放输出金额单位').selectOption('元')
  await dialog.getByLabel('输出币种列').selectOption('ccy')
  await fit()
  await shot('rcp-plan')
  await hit('准备源表')
  await hit('批量识别快照')
  await dialog.getByLabel('批量选择源表').setInputFiles(readdirSync(pick(5)).map((f) => join(pick(5), f)))
  await text('采用 5 项绑定', dialog)
  await check()
  await fit()
  await shot('rcp-intake')
  await hit('采用 5 项绑定')
  await text('已对齐 5 / 5 张源表')
  assert(await button('批量识别快照').isDisabled())
  const [dl] = await Promise.all([p.waitForEvent('download'), hit('下载源表模板')])
  const book = execFileSync('python3', [
    '-c',
    [
      'import sys,base64,csv,pathlib,io',
      'from server import mapping_excel as mx,compose_practice as loan',
      'b=mx.read_workbook("a.xlsx",base64.b64encode(pathlib.Path(sys.argv[1]).read_bytes()).decode())["sheets"]',
      'assert len(b)==6 and b[-1]["name"]=="同源取数说明"',
      'notes=dict(b[-1]["rows"])',
      'data={r[1]:raw for r,raw in zip(loan.SOURCE,loan.inputs())}',
      'for tab in b[:-1]:',
      ' name=notes[tab["name"]].split(" · ")[0]',
      ' raw=data[name].decode("utf-8-sig")',
      ' for item in csv.DictReader(io.StringIO(raw)): tab["rows"].append([item[k] for k in tab["rows"][0]])',
      'sys.stdout.buffer.write(mx.write_workbook(b))',
    ].join('\n'),
    await dl.path(),
  ])
  const mimeType = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
  await dialog
    .locator('input[aria-label="导入整套快照"]')
    .setInputFiles({ name: '日终取数.xlsx', mimeType, buffer: book })
  await text('已对齐 5 / 5 张源表')
  await dialog.getByLabel('回放快照依据').fill('合成核实单 RC-11，2026-11-30 日终借据及客户档案快照')
  await fit()
  await shot('rcp-bind')
  await hit('运行回放')
  await text('关联版本吻合基准')
  await text('未完全重现')
  await text('1415.01')
  await text('基准待核 1')
  await fit()
  await shot('rcp-results')
  await hit('基准待核 1')
  await text('基准待核')
  await text('新增来源')
  assert.equal(await dialog.locator('.rpv-grid button').count(), 1)
  await dialog.locator('.rcp-change').evaluate((e) => e.scrollIntoView({ block: 'center' }))
  await shot('rcp-route')
  await dialog.locator('.rcp-input summary').filter({ hasText: '网贷系统' }).first().click()
  await dialog.locator('.rcp-example').last().waitFor()
  await fit()
  await dialog.locator('.rcp-input[open]').evaluate((e) => e.scrollIntoView({ block: 'center' }))
  await shot('rcp-origin')
  const [out] = await Promise.all([p.waitForEvent('download'), hit('导出 V2 逐笔贡献')])
  assert.match(out.suggestedFilename(), /Replay-Parts-.*V2.*xlsx$/)
  await check()
  await hit('带入回放证据')
  await button('重做回放').waitFor()
  await hit('核实原因')
  await hit('用回放结果生成事实摘要')
  assert.match(
    await p
      .getByPlaceholder('写明什么证据支持判断、影响哪张报表和哪些数据，列出仍待核实的问题')
      .first()
      .inputValue(),
    /余差 -25 元/,
  )
  await hit('保存调查草稿')
  await text('已保存 R1')
  await hit('上一步')
  await hit('查看回放结果')
  await text('基准待核 1')
  await fit()
})
