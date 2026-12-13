/** Aggregate movement evidence using a separate authenticated revision and validate its archived view. */
const run = require('./scenario.cjs')
run('rollup', async ({ p, server, dialog, text, go, button, hit, assert, shot, fit, close }) => {
  const desk = p.locator('main .dt-desk').first()
  const select = (title, k) => dialog.getByLabel(title).first().selectOption(k)
  const take = (name) => hit(name, dialog)
  const choose = (name) => hit(name, desk)
  const make = (n) =>
    ['ID,金额', ...Array.from({ length: 6 }, (_, i) => ['L00' + i, String(100 + i + n)].join(','))].join('\n')
  const { created } = await require('./fixture-batch.cjs')(p, server, '合同发生额复算', make(1), make(0))
  await go('差异调查')
  await choose('刷新调查')
  await choose('新建调查')
  await desk.getByLabel('含差异或移除项的批次').first().selectOption(created.id)
  await desk.getByLabel('选中本页未调查项').first().check()
  await text('已选 6/300 项')
  await choose('研判差异')
  await choose('匹配底稿')
  const csv = [
    '合同号,流水号,应计,数据日期,币种',
    'L000,A150,15000,2026-11-30,CNY',
    'L001,A160,15100,2026-11-30,CNY',
    'L000,A180,-5000,2026-11-30,CNY',
    'L001,A190,-5000,2026-11-30,CNY',
    'L002,A200,10200,2026-11-30,CNY',
    'L003,A210,10300,2026-11-30,CNY',
    'L008,A210,1,2026-11-30,CNY',
    'L004,A220,10400,2026-11-30,CNY',
    'L004,A230,,2026-11-30,CNY',
    'L005,A240,10500,2026-11-30,USD',
  ].join('\n')
  await dialog
    .getByLabel('上传核实底稿材料')
    .setInputFiles({ name: '业务系统逐笔流水.csv', mimeType: 'text/csv', buffer: Buffer.from(csv) })
  await select('业务键 1 · ID', '合同号')
  await select('底稿金额列', '应计')
  await select('底稿日期列', '数据日期')
  await select('底稿币种列', '币种')
  await dialog.getByLabel('核实币种').fill('CNY')
  await select('底稿单位', '分')
  await dialog.getByLabel('匹配依据').fill('11 月 30 日业务确认单 · 年度复核 H-11')
  await take('按流水汇总')
  assert(await button('预检匹配', dialog).isDisabled())
  await select('流水标识 1', '流水号')
  await dialog.getByLabel('全表数据行数').fill('10')
  await dialog.getByLabel('汇总依据').fill('同合同应计按正数，已冲账按负数，含当日本金冲销')
  await fit()
  await take('预检匹配')
  for (const s of ['流水标识重复', '金额无效', '币种不符']) await text(s, dialog)
  await take('选择可带入 3 项')
  await dialog.locator('.modal-footer input[type=checkbox]').check()
  await fit()
  await shot('rollup-ready')
  await take('带回复算 3 项')
  await text('匹配底稿 · 1 份引用', desk)
  await choose('保存调查草稿')
  await text('已保存 R1')
  await desk
    .getByRole('button', { name: /调查记录/ })
    .first()
    .click()
  await choose('查看')
  await choose('核对流水')
  await text('A180', dialog)
  await fit()
  await shot('rollup-trace')
  await dialog.getByLabel('流水标识或行号').fill('A150')
  await take('检索流水')
  await text('筛选后 1 笔 · 1 / 1 页')
  assert.equal(await dialog.locator('tbody tr').count(), 1)
  await dialog.getByLabel('本版核查业务键').selectOption({ index: 2 })
  await text('A200', dialog)
  await close()
  const ready = p.waitForEvent('download')
  await choose('流水明细包')
  const download = await ready
  assert.match(download.suggestedFilename(), /Movements-.*-R1-base\.zip/)
  assert.equal(await download.failure(), null)
})
