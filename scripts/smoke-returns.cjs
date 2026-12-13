const { execFileSync } = require('node:child_process')
const run = require('./scenario.cjs')
const assign = require('./scenario-govern.cjs')
run('returns', async (ctx) => {
  const { p, hit, button, text, dialog, fit, shot, assert, close } = ctx
  const { panel } = await assign(ctx)
  const excel = () => hit('Excel 协作', panel)
  await excel()
  await button('生成 3 份并下载 ZIP', dialog).waitFor()
  await dialog.getByLabel('附材料摘要和源行示例').check()
  await dialog.getByLabel('已核对分组、责任人和允许分享的内容').check()
  await shot('returns-export')
  await fit()
  const zip = p.waitForEvent('download')
  await hit('生成 3 份并下载 ZIP', dialog)
  const download = await zip
  assert.match(download.suggestedFilename(), /\.zip$/)
  const records = JSON.parse(
    execFileSync('python3', [
      '-c',
      [
        'from server import mapping_excel as m',
        'import sys,zipfile,json,base64',
        'z=zipfile.ZipFile(sys.argv[1]);out=[]',
        'assert len(z.namelist())==4',
        'for i,file in enumerate(sorted(z.namelist())[1:]):',
        '    tabs=m.read_workbook("反馈.xlsx",base64.b64encode(z.read(file)).decode())["sheets"]',
        '    assert "HT000" not in str(tabs) and "原行示例" in tabs[1]["rows"][0]',
        '    for n,r in enumerate(tabs[0]["rows"][1:]):',
        '        r[5:10]=["取数映射问题","核实来源字段和空值条件","修复映射并补录回归用例","00"+str(i)+str(n),"数据专员"]',
        '    if i==0:tabs[0]["rows"][1][7]=""',
        '    out.append(base64.b64encode(m.write_workbook(tabs)).decode())',
        'print(json.dumps(out))',
      ].join('\n'),
      await download.path(),
    ]).toString(),
  )
  const files = records.map((d, i) => ({
    name: '整改-' + i + '.xlsx',
    mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    buffer: Buffer.from(d, 'base64'),
  }))
  await text('待回收', dialog)
  await fit()
  await hit('回收反馈', dialog)
  await dialog.getByLabel('选择整改反馈文件').setInputFiles(files)
  await text('待补充 1', dialog)
  await text('可回收 6', dialog)
  await dialog.getByLabel('仅看冲突、失效或待补充').check()
  await text('请填写处置措施', dialog)
  await dialog.getByLabel('仅看冲突、失效或待补充').uncheck()
  await dialog.getByLabel('选择全部可回收项').check()
  await dialog.getByLabel('已核实勾选项来源、结论与依据').check()
  await shot('returns-collect')
  await fit()
  await hit('确认回收 6 组', dialog)
  await text('已回收 6 组整改反馈，等待复测核验', panel)
  assert.equal(await panel.getByRole('button', { name: '查看复测', exact: true }).count(), 6)
  await hit('查看复测', panel)
  await dialog.getByText(/表内反馈人 数据专员/).waitFor()
  await hit('操作记录', dialog)
  await text('回收整改', dialog)
  await close()
  await excel()
  await hit('回收反馈', dialog)
  await dialog.getByLabel('选择整改反馈文件').setInputFiles(files)
  await text('已回收 6', dialog)
  assert(await button('确认回收 0 组', dialog).isDisabled())
  await hit('分发记录', dialog)
  await text('部分回收', dialog)
  await hit('撤回', dialog)
  await dialog.getByLabel('撤回原因').fill('需重新明确余下任务的责任人')
  await shot('returns-log')
  await hit('确认撤回', dialog)
  await text('已撤回', dialog)
  await close()
  await excel()
  await button('生成 1 份并下载 Excel', dialog).waitFor()
  await dialog.getByLabel('已核对分组、责任人和允许分享的内容').check()
  const xlsx = p.waitForEvent('download')
  await hit('生成 1 份并下载 Excel', dialog)
  assert.match((await xlsx).suggestedFilename(), /\.xlsx$/)
  await text('待回收', dialog)
  await close()
  await hit('批量核验 6 组', panel)
  await text('尚未提交后续复测。本轮同组仍有异常', dialog)
  assert(await button('核验选中 0 组', dialog).isDisabled())
  await close()
  await hit('发起复测', panel)
  await hit('完整修复样本', dialog)
  await hit('锁定口径', dialog)
  await hit('预检计划', dialog)
  await text('表头和 7 条规则预检通过', dialog)
  await ctx.check()
  await hit('开始复测', dialog)
  await text('共 0 项异常', panel)
  await hit('核实整改', panel)
  await hit('核对第 2 轮', panel)
  await dialog.getByLabel('已核对全部分组和范围，确认不含个人标识').check()
  await hit('确认同步', dialog)
  await hit('批量核验 6 组', panel)
  await hit('符合条件', dialog)
  await text('满足核验条件', dialog)
  await fit()
  await hit('符合条件', dialog)
  await dialog.getByLabel('勾选本页可核验项').check()
  await dialog.getByLabel('共同复核意见').fill('已分别核对原始记录及审批依据，全部复测通过')
  await dialog.getByLabel(/我已核实所选/).check()
  await shot('govern-audit')
  await hit('核验选中 6 组', dialog)
  await text('还有 1 组未完成核验，暂不能批量关闭规则问题。', panel)
  assert.equal(await panel.locator('.gv-grid .qa-tag.ok').count(), 6)
})
