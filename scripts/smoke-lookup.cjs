/** Independent CSV with original lines, a reused manual value and intentionally unusable keys. */
const run = require('./scenario.cjs')
run('lookup', async ({ p, server, dialog, text, go, button, hit, assert, shot, fit }) => {
  const desk = p.locator('main .dt-desk').first()
  const find = (s) => desk.getByLabel(s).first()
  const take = (name) => hit(name, dialog)
  const choose = (name) => hit(name, desk)
  const make = (n) =>
    ['ID,金额', ...Array.from({ length: 7 }, (_, i) => ['L00' + i, String(100 + i + n)].join(','))].join('\n')
  const { created, request } = await require('./fixture-batch.cjs')(
    p,
    server,
    '贷款明细入账复核',
    make(1),
    make(0),
  )
  await go('差异调查')
  await choose('刷新调查')
  await choose('新建调查')
  await find('含差异或移除项的批次').selectOption(created.id)
  await find('选中本页未调查项').check()
  await text('已选 7/300 项')
  await choose('研判差异')
  const base = desk.getByPlaceholder('独立来源已入账金额')
  const receipt = desk.getByPlaceholder('单据或底稿行号')
  await base.fill('100.00')
  await receipt.fill('会签单 H-241')
  await choose('匹配底稿')
  const csv = [
    '合同号,本金额,数据日期,币种',
    'L000,10000,2026-11-30,CNY',
    'L001,10100,2026-11-30,CNY',
    'L002,10200,2026-11-30,CNY',
    'L003,10300,2026-11-30,CNY',
    'L003,10350,2026-11-30,CNY',
    'L004,10400,2026-10-31,CNY',
    'L005,10500,2026-11-30,USD',
    'L007,10700,2026-11-30,CNY',
  ].join('\n')
  await dialog
    .getByLabel('上传核实底稿材料')
    .setInputFiles({ name: '信贷源账独立核实.csv', mimeType: 'text/csv', buffer: Buffer.from(csv) })
  await dialog.getByLabel('业务键 1 · ID').selectOption('合同号')
  await dialog.getByLabel('底稿金额列').selectOption('本金额')
  await dialog.getByLabel('底稿日期列').selectOption('数据日期')
  await dialog.getByLabel('底稿币种列').selectOption('币种')
  await dialog.getByLabel('核实币种').fill('CNY')
  await dialog.getByLabel('底稿单位').selectOption('分')
  await dialog.getByLabel('匹配依据').fill('2026 年 11 月末人民币源账 · 业务确认单 Q-07')
  await fit()
  await shot('lookup-config')
  await take('预检匹配')
  for (const name of ['重复键', '日期不符', '币种不符', '底稿缺失']) await text(name, dialog)
  await take('选择可带入 3 项')
  await dialog.locator('.modal-footer input[type=checkbox]').check()
  await fit()
  await shot('lookup-ready')
  await take('调整匹配')
  assert.equal(await dialog.getByLabel('底稿金额列').inputValue(), '本金额')
  await take('预检匹配')
  await take('选择可带入 3 项')
  await dialog.locator('.modal-footer input[type=checkbox]').check()
  await take('带回复算 3 项')
  await text('匹配底稿 · 1 份引用', desk)
  await desk.locator('.dl-used summary').first().click()
  assert.equal(await desk.locator('.dl-used tbody tr').count(), 3)
  await text('同值补证', desk)
  assert(await base.isDisabled())
  await fit()
  await choose('保存调查草稿')
  await text('已保存 R1')
  const list = await request('deltas', 'list', {})
  const r = list.items[0]
  const info = await request('deltas', 'detail', { id: r.id })
  assert.equal(info.proof.matches[0].rows.length, 3)
  await choose('解除引用')
  await choose('确认解除')
  await desk.locator('.dl-used').waitFor({ state: 'hidden' })
  assert(!(await button('解除引用', desk).isVisible()))
  assert.equal(await base.inputValue(), '100')
  assert.equal(await receipt.inputValue(), '会签单 H-241')
  assert(await base.isEnabled())
  await choose('下一项')
  assert.equal(await base.inputValue(), '')
  await choose('保存调查草稿')
  await text('已保存 R2')
  const after = await request('deltas', 'detail', { id: r.id })
  assert.deepEqual(Object.values(after.proof.form.lookups), [])
  assert.equal(Object.keys(after.proof.form.answers).length, 1)
  assert.equal(after.proof.form.references.length, 0)
  const orig = await request('deltas', 'detail', { id: r.id, revision: 1 })
  assert.equal(orig.proof.matches[0].rows.length, 3)
})
