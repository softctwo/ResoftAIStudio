/** Scope the actual Excel file, return two edits, preview just one, and verify its archive. */
const { execFileSync } = require('node:child_process')
const run = require('./scenario.cjs')
run('interview', async ({ p, go, dialog, hit, text, check, fit, shot, assert, close }) => {
  await go('ETL 开发')
  await hit('访谈协同')
  await hit('保存工作簿版本')
  await hit('确认保存')
  const desk = p.locator('.iv-desk')
  await desk.getByLabel('选择场景 S03').check()
  await shot('interview')
  await fit()
  await hit('创建访谈')
  await dialog.getByLabel('访谈主题').fill('合成财务数据访谈')
  await dialog.getByLabel('访谈责任人').fill('业务二组')
  await check()
  await hit('创建批次')
  await text('合成财务数据访谈', desk)
  const maskedReceipt = p.waitForEvent('download')
  await hit('下载表格')
  const masked = await maskedReceipt
  assert.match(masked.suggestedFilename(), /Interview-Masked-V1/)
  const receipt = p.waitForEvent('download')
  await hit('下载含原文表格')
  await dialog.getByLabel('导出范围').fill('合成回填核对')
  await check()
  await hit('确认导出')
  const download = await receipt
  assert.match(download.suggestedFilename(), /Interview-V1/)
  assert.doesNotMatch(download.suggestedFilename(), /Masked/)
  const path = await download.path()
  const buffer = execFileSync(process.env.PYTHON || 'python3', [
    '-c',
    "from pathlib import Path\nimport base64,sys\nfrom server import mapping_excel as x\ns=x.read_workbook('x.xlsx',base64.b64encode(Path(sys.argv[1]).read_bytes()).decode())['sheets']\nassert len(s)==6 and len(s[3]['rows'])==2 and s[3]['rows'][1][2]=='S03'\nfor i,name,answer in [(3,'负责人','数据一组'),(4,'访谈纪要','核对余额来源，按科目取数')]:\n r=s[i]['rows'];r[1]+= ['']*(len(r[0])-len(r[1]));r[1][r[0].index(name)]=answer\nsys.stdout.buffer.write(x.write_workbook(s))",
    path,
  ])
  const pick = p.waitForEvent('filechooser')
  await hit('导入答复')
  await (
    await pick
  ).setFiles({
    name: '合成答复.xlsx',
    mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    buffer,
  })
  await text('核对余额来源，按科目取数', dialog)
  await dialog
    .getByLabel(/采纳 S03/)
    .first()
    .check()
  await shot('interview-review')
  await fit()
  await hit('预检所选 1 行')
  await dialog.getByLabel('采纳依据').fill('测试业务审批记录')
  await dialog.getByLabel(/已核实全部/).check()
  await fit()
  await hit('确认并保存 V2')
  await text('测试业务审批记录', desk)
  await hit('查看变更')
  await text('核对余额来源，按科目取数', dialog)
  assert.equal(await dialog.locator('tbody tr').count(), 1)
  await close()
  await desk.getByRole('button', { name: /访谈批次/ }).click()
  await hit('进度')
  await dialog.getByLabel('访谈结论').fill('答复已归档')
  await hit('结束访谈')
  await text('已结束', desk)
  await hit('进度')
  await text('答复已归档', dialog)
  await dialog.getByLabel('重新开放原因').fill('补充核验')
  await hit('重新开放')
  await text('待结', desk)
  await go('工作台')
  await p.keyboard.press('Control+k')
  await dialog.getByLabel('搜索项目', { exact: true }).fill('合成财务数据访谈')
  await dialog.locator('.wl-interview').first().click()
  await text('合成财务数据访谈', desk)
  await fit()
})
