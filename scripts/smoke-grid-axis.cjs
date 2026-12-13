/** Assign two disjoint report items, export the scope, and inspect one underlying business key. */
const { execFileSync } = require('node:child_process')
const run = require('./scenario.cjs')
run('grid-axis', async (context) => {
  const { hit, text, button, assert, p, dialog, fit, shot } = context
  const take = (s) => hit(s, dialog)
  await require('./grid-start.cjs')(context)
  await take('批量复算同列')
  assert.equal(await dialog.getByLabel('用来归类的明细字段').inputValue(), 'g2')
  await dialog.getByLabel('分项口径与依据').fill('合成 EX01 · 人民币贷款期末余额按贷款分类编码对应行码')
  await take('读取两侧分类')
  await take('填入未定项的唯一候选')
  assert.equal(await dialog.getByLabel('归入行码 个人').inputValue(), 'r02')
  const company = dialog.getByLabel('归入行码 公司')
  assert.equal(await company.inputValue(), '')
  assert(!(await company.innerText()).includes('合计'))
  await company.selectOption('skip')
  assert(await button('复算 1 个分项', dialog).isDisabled())
  await dialog.getByLabel('排除原因 公司').fill('企业账户由另一家机构处理')
  await company.selectOption('r01')
  await dialog.locator('.ga-check input').check()
  await fit()
  await shot('axis-classify')
  await take('复算 2 个分项')
  await text('已归类 2 / 5 行', dialog)
  assert.equal(await dialog.locator('tbody tr').count(), 5)
  await fit()
  await shot('axis-review')
  const event = p.waitForEvent('download')
  await take('导出分项底稿')
  const workbook = await event
  execFileSync(process.env.PYTHON || 'python3', [
    '-c',
    [
      'import sys',
      'from server.test_brief_dispatch import opened',
      'tabs=opened(open(sys.argv[1],"rb").read())',
      'assert len(tabs)==3 and tabs[1]["rows"][2][10:13]==["200","-1100","-100"]',
      'assert tabs[2]["rows"][1][5]=="02" and tabs[2]["rows"][2][5]=="01"',
    ].join('\n'),
    await workbook.path(),
  ])
  await dialog.getByLabel('检索本列结果').fill('个人')
  assert.equal(await dialog.locator('tbody tr').count(), 1)
  await take('逐笔穿透')
  await text('仍有表内外差额', dialog)
  await fit()
  await shot('axis-keys')
  await take('回到本列')
  await take('调整归类')
  await company.selectOption('skip')
  await dialog.getByLabel('排除原因 公司').fill('企业账户另批独立复算')
  await dialog.locator('.ga-check input').check()
  await take('复算 1 个分项')
  await text('已归类 1 / 5 行', dialog)
  assert.equal(await dialog.locator('tbody tr').filter({ hasText: '未建立对应' }).count(), 3)
})
