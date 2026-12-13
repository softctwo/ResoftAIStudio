/** A single report cell, both sides' source contributions, audit files and an independent case. */
const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
run('grid-breakdown', async ({ p, go, hit, check, shot, button, fit, text, assert, dialog }) => {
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
