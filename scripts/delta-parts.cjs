/** Test single-line capture and multi-line reviewed Excel edits in the same investigation. */
const { execFileSync } = require('node:child_process')
module.exports = async function parts({ p, desk, label, choose, text, hit, dialog, fit, assert, shot }) {
  await choose('启用逐笔归因')
  await choose('登记本段原因')
  await label('分段原因').selectOption('系统加工逻辑')
  await label('凭据定位').fill('核实底稿-A0')
  await label('事实与拆分依据').fill('按合成业务流水逐笔核实加工差额')
  await choose('核对分段')
  await text('1 / 3', desk.locator('.dap-stats'))
  const pending = p.waitForEvent('download')
  await choose('分段底稿')
  const xlsx = await pending
  const returned = execFileSync(process.env.PYTHON || 'python3', [
    '-c',
    [
      'from server import mapping_excel as m',
      'from pathlib import Path',
      'from decimal import Decimal',
      'import sys,base64',
      'tabs=m.read_workbook("分段.xlsx",base64.b64encode(Path(sys.argv[1]).read_bytes()).decode())["sheets"]',
      'rows=tabs[0]["rows"]',
      'assert len(rows)==4 and rows[1][7]=="系统加工逻辑"',
      'for i,row in enumerate(rows[2:],1):row[7:12]=["系统加工逻辑",row[4],"实施一组","核实底稿-A"+str(i),"已按合成借据重放取数版本"]',
      'copy=rows[2][:]',
      'v=Decimal(copy[4])',
      'rows[2][8]=str(v-abs(v)-1)',
      'copy[8]=str(abs(v)+1)',
      'copy[10]="补充证据-01"',
      'copy[11]="复核正负抵消的业务范围与凭据"',
      'rows.append(copy)',
      'sys.stdout.buffer.write(m.write_workbook(tabs))',
    ].join('\n'),
    await xlsx.path(),
  ])
  await label('导入分段归因表').setInputFiles({
    name: '分段回填.xlsx',
    mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    buffer: returned,
  })
  await text('带入 2 段', dialog)
  await fit()
  await shot('part-import')
  await hit('带入 2 段', dialog)
  await choose('核对分段')
  await text('3 / 3', desk.locator('.dap-stats'))
  await label('归因分段范围').selectOption('offset')
  assert.equal(await desk.locator('.dap-editor').count(), 2)
  await fit()
  await desk.locator('.dap-block').evaluate((e) => {
    e.scrollIntoView({ block: 'start' })
    window.scrollBy(0, -72)
  })
  await shot('part-check')
}
