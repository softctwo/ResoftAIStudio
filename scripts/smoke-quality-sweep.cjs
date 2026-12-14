const { execFileSync } = require('node:child_process')
const run = require('./scenario.cjs')
run(
  'quality-sweep',
  async ({ go, p, hit, text, dialog, fit, shot, assert, close, check }) => {
    await go('数据测试')
    const panel = p.locator('.qa-panel')
    await text('共 0 项异常', panel)
    await hit('核对组成变化', panel)
    const audit = p.locator('.qsweep')
    await text('筛选到 1 项 · 内部底稿含全部线索', audit)
    await fit()
    await audit.scrollIntoViewIfNeeded()
    await shot('qa-sweep')
    assert.equal(
      await audit
        .locator('td small')
        .first()
        .evaluate((e) => getComputedStyle(e).display),
      'block',
    )
    await p.setViewportSize({ width: 390, height: 860 })
    await audit.locator('tr').last().scrollIntoViewIfNeeded()
    assert(await audit.locator('.qa-scroll').evaluate((e) => e.scrollWidth <= e.clientWidth + 1))
    await shot('qa-sweep-mobile')
    await p.setViewportSize({ width: 1440, height: 950 })
    await hit('两轮均无行异常 1', audit)
    await text('查看变动', audit)
    await audit.getByLabel('选择核对字段').selectOption('loan_count')
    await text('当前筛选没有匹配的核对项。', audit)
    await audit.getByLabel('选择核对字段').selectOption('principal')
    await audit.getByLabel('按测试业务键查找').fill('0001')
    await hit('查看变动', audit)
    await text('已检查 · 未命中', dialog)
    assert.equal(await dialog.locator('.qt-round .good').count(), 2)
    await fit()
    await hit('逐笔对照', dialog)
    await text('6 项中 2 项有变化', dialog)
    await text('筛选结果 2 项', dialog)
    await fit()
    await shot('qa-sweep-proof')
    await hit('返回取数追溯', dialog)
    await hit('返回组成变化', dialog)
    await text('查看变动', audit)
    await hit('内部底稿', panel)
    await check()
    const file = p.waitForEvent('download')
    await hit('下载 ZIP', dialog)
    const download = await file
    execFileSync('python3', [
      '-c',
      'import sys,zipfile; z=zipfile.ZipFile(sys.argv[1]); text=z.read("两轮组成核对.csv").decode("utf-8-sig"); assert "两轮均无行异常" in text and "125" in text and not z.testzip()',
      await download.path(),
    ])
    if (await dialog.count()) await close()
  },
  (dir) =>
    execFileSync('python3', [
      '-c',
      'import sys;from server.test_quality_sweep import seed;seed(sys.argv[1])',
      dir,
    ]),
)
