/** Create the synthetic report, select the cell and generate matched detail files. */
module.exports = async function prepare({ p, go, hit, check, text, assert, dialog }) {
  await go('交付批次')
  await hit('报表表样')
  await hit('载入表样演练')
  await text('表样演练-历史留档.xlsx', dialog)
  await hit('检查取值', dialog)
  await text('核对范围已解析')
  await check()
  await hit('提交指标核对', dialog)
  await text('报表指标')
  await p.getByPlaceholder('搜索指标名称、编码或原格').fill('个人贷款')
  await p.locator('.bc-row-key').filter({ hasText: '余额表!C7' }).first().click()
  await hit('按明细复算指标')
  await hit('创建配套明细演练', dialog)
  const where = dialog.getByLabel('纳入值 1')
  await where.waitFor()
  assert.equal(await where.inputValue(), '个人')
  assert.equal(await dialog.getByLabel('机构 · 0017').inputValue(), 'g0')
  assert.equal(await dialog.getByLabel('币种 · CNY').inputValue(), 'g1')
  return where
}
