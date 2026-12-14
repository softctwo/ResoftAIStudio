/** Three systems, one schema. Ties need a decision, even if the column is unambiguous. */
const run = require('./scenario.cjs')
run('source-scope', async (ctx) => {
  const { p, hit, text, assert, fit, shot } = ctx
  const { desk } = await require('./proposal-setup.cjs')(ctx, (_book, fields) => {
    fields['网贷系统'] = fields['信贷系统']
    fields['小微贷系统'] = fields['信贷系统']
  })
  await hit('元数据盲测', desk)
  await text(/同构来源涉及 3 个系统/, desk)
  const chooser = desk.getByLabel('切换盲测场景')
  assert.equal(await chooser.locator('option').count(), 3)
  for (const i of ['1', '2', '0']) {
    await chooser.selectOption(i)
    await text(/排列顺序不代表优先级/, desk)
  }
  await fit([1440, 1280, 1024, 800, 390, 320])
  await shot('mapping-scope')
  await hit('带入 3 张主表及候选', desk)
  await hit('生成初版 Mapping · 27 项', desk)
  await text('Mapping 初稿', desk)
  await hit('贷款本金（元）', desk)
  await text(/已取消预选/, desk)
  await text(/同构来源/, desk.locator('.pa-hints'))
  assert.equal(await p.locator('vite-error-overlay,webpack-dev-server-client-overlay').count(), 0)
})
