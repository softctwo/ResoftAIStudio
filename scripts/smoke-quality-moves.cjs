const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
run(
  'quality-moves',
  async ({ p, go, hit, text, fit, button, assert, check, shot, close, dialog }) => {
    const open = async () => {
      await go('数据测试')
      await p
        .getByRole('button', { name: /异常与复测/ })
        .first()
        .click()
      await hit('核验源行', p.locator('.qa-hits tr').filter({ hasText: 'CHK-07' }))
      await hit('追溯取数与条件', dialog)
      await text('上轮 R1', dialog)
      await hit('逐笔对照', dialog)
    }
    const win = p.locator('.qm-window[open]')
    const count = (n) => text('筛选结果 ' + n + ' 项', win)
    await open()
    await count(2)
    await text('6 项中 2 项有变化', win)
    assert.equal(await win.locator('.qm-scroll .qm-key').count(), 2)
    await text('+125 元', win)
    await text('-125 元', win)
    await fit()
    await shot('qa-moves')
    await win.locator('.qm-key').filter({ hasText: 'K01' }).click()
    const source = win.locator('.qm-receipt')
    assert.match(await source.innerText(), /CREDIT\.csv · 原行 2/)
    assert.match(await source.innerText(), /CREDIT\.csv · 原行 3/)
    await fit()
    await hit('显示全部', win)
    await count(6)
    const select = win.getByLabel('按变动筛选')
    await select.selectOption('未变')
    await count(4)
    await win.getByLabel('按来源筛选').selectOption('6')
    await count(2)
    await win.getByLabel('匹配键片段').fill('k06')
    await hit('查找匹配键', win)
    await text('筛选结果 1 项 · 查询「k06」', win)
    await win.locator('.qm-key').filter({ hasText: 'K06' }).waitFor()
    assert(await button('导出全部 6 项', win).isDisabled())
    await check(win)
    const pending = p.waitForEvent('download')
    await hit('导出全部 6 项', win)
    const file = await pending
    assert.match(file.suggestedFilename(), /^RegPilot-QA-Contributions-[0-9a-f]{12}\.xlsx$/)
    execFileSync('python3', [
      '-c',
      String.raw`
import sys,zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    raw=z.read("xl/worksheets/sheet3.xml")
    assert all(("K0%d"%i).encode() in raw for i in range(1,7))
`,
      await file.path(),
    ])
    await hit('返回取数追溯', win)
    await text('上轮 R1', dialog)
    await close()
    await close()
    await p.locator('.project-switch').click()
    await hit('跨系统核对', p.locator('.project-pop'))
    await p.locator('.project-switch').filter({ hasText: '跨系统核对' }).waitFor()
    await open()
    await count(5)
    await text('7 项中 5 项有变化', win)
    await fit()
    await shot('qa-moves-switch')
    await win.locator('.qm-list summary').click()
    await hit('智能核查顺序', win)
    const model = process.env.REGPILOT_MODEL_SMOKE === '1'
    await win
      .getByText(model ? /本机排序/ : /本机模型没有给出有效次序/)
      .first()
      .waitFor({ timeout: model ? 70000 : 8500 })
    await fit()
    await shot(model ? 'qa-moves-model' : 'qa-moves-list')
    await hit('同键换源 · 2 项', win)
    await count(2)
    await win.locator('.qm-list summary').click()
    assert.equal(await select.inputValue(), '同键换源')
    await win.locator('.qm-sums summary').click()
    await win.locator('.qm-key').filter({ hasText: 'K02' }).click()
    assert.match(await source.innerText(), /SMALL\.csv/)
    await fit([1440, 1280, 1024, 800, 390, 320])
    await shot('qa-moves-source')
    await p.setViewportSize({ width: 390, height: 860 })
    assert(await win.locator('.qm-scroll').evaluate((e) => e.scrollWidth <= e.clientWidth + 1))
    await p.setViewportSize({ width: 1440, height: 950 })
    await close()
    await close()
    await close()
  },
  (dir) =>
    execFileSync('python3', [
      '-c',
      'import sys;from server.test_quality_members import seed; seed(sys.argv[1])',
      dir,
    ]),
)
