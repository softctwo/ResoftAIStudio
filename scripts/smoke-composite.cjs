/** Ordered left join, two different institutions reuse an ID and optional gaps remain reviewable. */
const run = require('./scenario.cjs')

run('composite', async ({ p, dialog, go, hit, fit, shot, text, assert, check }) => {
  await go('ETL 开发')
  await p.locator('tr').filter({ hasText: '联系电话' }).first().click()
  await hit('增加一对键')
  await p.getByLabel('主表关联键 2').fill('ORG_ID')
  await p.getByLabel('关联表键 2').fill('SITE')
  await text('2 对键同时相等')
  await p.locator('.mj-editor').scrollIntoViewIfNeeded()
  await text('14 可执行')
  await shot('composite')
  await fit()
  await hit('源表联调')
  await hit('保存首个版本')
  await hit('确认保存')
  await dialog.waitFor({ state: 'hidden' })
  await p.locator('.ex-scenes tr').filter({ hasText: 'S01' }).click()
  await p.locator('.ex-flow').getByText('T_ADDR', { exact: true }).waitFor()
  await hit('绑定源表')
  const upload = async (table, rows) => {
    await p
      .getByLabel('上传' + table + '材料')
      .setInputFiles({ name: table + '.csv', mimeType: 'text/csv', buffer: Buffer.from(rows) })
    await dialog.locator('.bw-sample').waitFor()
  }
  await upload(
    'T_CUST',
    'CUST_ID,CUST_NAME,ID_TYPE,ID_NO,ORG_ID,OPEN_DATE,PHONE,CAP_FEN,CCY,IND_CODE,ADDRESS,RISK_LEVEL\n001,合成甲,A,003,01,20000821,,1023,cny,A,测试地,A\n002,合成乙,A,004,01,20000821,,1223,cny,A,测试地,A',
  )
  await hit('下一张源表')
  await upload('T_ADDR', 'MOBILE,CUST_ID,SITE\nshadow,001,1\nexact,001,01\nshadow,002,1')
  await check()
  await hit('开始联调')
  await text('项目材料通过，已归档到项目材料')
  await text('exact')
  assert.equal(await p.locator('.ex-evidence').getByText('shadow', { exact: true }).count(), 0)
  await p.getByRole('button', { name: /关联覆盖/ }).click()
  await text('50.00%')
  await p.getByText('工作簿已归档至 V1，下载作业或导出工程前须由另一复核身份确认', { exact: true }).waitFor({
    state: 'hidden',
  })
  await shot('composite-proof')
  await fit()
  await hit('T_ADDR 有键未命中')
  await text('共 1 项')
  await text('合成乙')
  assert.equal(await p.locator('.ex-evidence tbody tr').count(), 1)
  await hit('清除筛选 · T_ADDR 有键未命中')
  await text('共 2 项')
})
