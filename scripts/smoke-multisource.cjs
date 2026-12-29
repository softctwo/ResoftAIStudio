/** From a fresh two-system interview through a versioned mapping to a real file join. */
const run = require('./scenario.cjs')
run('multisource', async ({ p, hit, go, fit, dialog, check, text, shot, button, assert }) => {
  await go('需求访谈')
  const desk = p.locator('main .mt-work').first()
  const take = (label) => hit(label, desk)
  await take('多源示例')
  await desk.locator('.ml-switch button').filter({ hasText: 'DIM_CLIENT' }).click()
  await take('编辑来源')
  assert.equal(await dialog.getByLabel('源表', { exact: true }).inputValue(), 'DIM_CLIENT')
  await hit('取消', dialog)
  await take('增加关联表')
  await take('移除此表')
  await desk.locator('.ml-switch button').filter({ hasText: 'DIM_CLIENT' }).click()
  await text('示例客户系统 / DIM_CLIENT', desk)
  await fit()
  await shot('multi-prep')
  await take('研判原话')
  const ack = desk.getByLabel('核对关联 DIM_CLIENT')
  await ack.check()
  await desk.locator('.ml-contract').scrollIntoViewIfNeeded()
  await text('BRANCH_ID', desk.locator('.ml-contract'))
  await text('CLIENT_NO', desk.locator('.ml-contract'))
  await fit()
  await shot('multi')
  await take('逐项核实')
  for (const key of ['LOAN_ID', 'ORG_NO', 'BALANCE', 'CCY', 'AS_OF', 'INDUSTRY', 'CONTACT']) {
    await desk.locator('.mt-target-list button').filter({ hasText: key }).click()
    const panel = desk.locator('.mt-decision')
    if (key === 'CONTACT') {
      assert.equal(await panel.getByLabel('主值为空时取').inputValue(), 'DIM_CLIENT.TEL')
      await fit()
      await shot('multi-choose')
    }
    await panel.locator('textarea').fill('已核实样例字段、业务范围与实际来源，留存本次原话')
    await panel.locator('input[type=checkbox]').check()
  }
  await take('预检影响')
  await desk.locator('.mt-proof').waitFor()
  await text('取值目标　行业分类、联系电话', desk)
  await fit()
  await shot('multi-preview')
  await desk.locator('.mt-sign textarea').fill('两位数据负责人已复核两侧键值及唯一性，待联调检查未命中样本')
  await check(desk.locator('.mt-sign'))
  await take('生成 Mapping 版本')
  await button('进入源表联调', desk).waitFor()
  await take('进入源表联调')
  await p.locator('.ex-flow').getByText('DIM_CLIENT', { exact: true }).waitFor()
  await hit('绑定源表')
  const upload = async (table, rows) => {
    await p
      .getByLabel('上传' + table + '材料')
      .setInputFiles({ name: table + '.csv', mimeType: 'text/csv', buffer: Buffer.from(rows) })
    await dialog.locator('.bw-sample').waitFor()
  }
  const stamp = (await dialog.locator('.ex-heading small').first().textContent()).match(
    /[0-9]{4}-[0-9]{2}-[0-9]{2}/,
  )[0]
  await upload(
    'ODS_LOAN',
    'NOTE_NO,BRANCH_ID,CUST_ID,PRIN_FEN,CURRENCY,TEL,LEDGER_DAY,BUSINESS_TYPE\n01,01,200,902,cny,099,' +
      stamp +
      ',SELF\n01,02,200,200,usd,,' +
      stamp +
      ',SELF\n02,02,201,99,cny,,' +
      stamp +
      ',SELF',
  )
  await hit('下一张源表')
  await upload('DIM_CLIENT', 'ORG,CLIENT_NO,SECTOR,TEL\n02,200, B ,002\n01,200, A ,001')
  await check()
  await hit('开始联调')
  await text('项目材料通过，已归档到项目材料')
  await text('共 3 项')
  await text('099')
  await text('002')
  await p.getByRole('button', { name: /默认与备用/ }).click()
  await text('备用字段')
  await hit('CONTACT 源值为空')
  await text('共 1 项')
  await text('002')
  await p.getByRole('button', { name: /关联覆盖/ }).click()
  await text('66.67%')
  await hit('DIM_CLIENT 有键未命中')
  await text('共 1 项')
  await text('0.99')
})
