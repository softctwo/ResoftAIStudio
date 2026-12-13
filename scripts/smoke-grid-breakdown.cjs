/** A single report cell, both sides' source contributions, audit files and an independent case. */
const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
run('grid-breakdown', async ({ p, go, hit, check, shot, button, fit, text, assert, dialog }) => {
  const where = await require('./grid-start.cjs')({ p, go, hit, check, text, assert, dialog })
  const calc = button('开始复算', dialog)
  assert(await calc.isDisabled())
  await check()
  await where.fill('公司')
  assert(await calc.isDisabled())
  await where.fill('个人')
  await check()
  await fit()
  await shot('indicator-scope')
  await calc.click()
  await text('仍有表内外差额', dialog)
  assert.deepEqual(await dialog.locator('.gi-math strong').allTextContents(), [
    '-1,000.00',
    '200.00',
    '-1,100.00',
    '-100.00',
  ])
  await text('31,700.00', dialog)
  await dialog.locator('.gi-split nav button').filter({ hasText: '转入范围' }).click()
  await text('E', dialog.locator('.gi-table'))
  await fit()
  await shot('indicator-result')
  await dialog.getByLabel('查找展示的业务键').fill('无匹配')
  await text('当前样本中没有匹配的业务键。', dialog)
  const exported = p.waitForEvent('download')
  await hit('导出内部底稿', dialog)
  const zip = await exported
  execFileSync(process.env.PYTHON || 'python3', [
    '-c',
    [
      'import sys,csv,zipfile,json,io',
      'with zipfile.ZipFile(sys.argv[1]) as z:',
      ' d=json.loads(z.read("取值与范围.json"))',
      ' assert d["net"]=="-1100" and d["gross"]=="31700" and d["keys"]==6',
      ' assert len(list(csv.reader(io.StringIO(z.read("逐键贡献.csv").decode("utf-8-sig")))))==7',
    ].join('\n'),
    await zip.path(),
  ])
  await hit('调整范围', dialog)
  await where.fill('未知代码')
  await check()
  await calc.click()
  await text('复算未完成', dialog)
  assert.deepEqual(await dialog.locator('.gi-math strong').allTextContents(), ['-1,000.00', '—', '—', '—'])
  await hit('调整范围', dialog)
  await where.fill('个人')
  await check()
  await calc.click()
  await dialog.locator('.gi-split nav button').filter({ hasText: '同键减少' }).click()
  await text('A', dialog.locator('.gi-table'))
  await hit('调查明细', dialog)
  await text('核实原因')
  await text('重新复算')
  await shot('indicator-cause')
})
