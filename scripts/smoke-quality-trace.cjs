const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
run(
  'quality-trace',
  async ({ p, hit, go, dialog, assert, fit, text, shot, check, close, button }) => {
    const open = async (id) => {
      await hit('核验源行', p.locator('.qa-hits tr').filter({ hasText: id }))
      await hit('追溯取数与条件', dialog)
      await text('上轮 R1', dialog)
      await text('本轮 R2', dialog)
    }
    await go('数据测试')
    await p
      .getByRole('button', { name: /异常与复测/ })
      .first()
      .click()
    await open('CHK-07')
    await text('分路贡献变化', dialog)
    const rounds = p.locator('.qt-round')
    assert.deepEqual(await rounds.locator('.qt-output .qt-literal').allTextContents(), ['2002.00', '2002.00'])
    assert.equal(await rounds.locator('.qt-part').count(), 6)
    assert.match(await rounds.nth(0).innerText(), /428.03/)
    assert.match(await rounds.nth(1).innerText(), /303.03/)
    assert.deepEqual(await rounds.locator('.qt-part em').allTextContents(), ['-125 元', '+125 元'])
    await shot('qa-trace-both')
    await fit()
    await hit('查看组成', rounds.nth(1))
    await text('10101', dialog)
    await fit()
    await close()
    assert(await button('导出核验表', dialog).isDisabled())
    await check()
    const pending = p.waitForEvent('download')
    await hit('导出核验表', dialog)
    assert.match((await pending).suggestedFilename(), /^RegPilot-QA-Trace-[a-f0-9]{12}\.xlsx$/)
    await hit('返回原行', dialog)
    await close()
    await open('CHK-08')
    const menu = dialog.locator('nav[aria-label="规则涉及字段"]')
    assert.equal(await menu.locator('button').count(), 4)
    await menu.locator('button').filter({ hasText: 'segment' }).click()
    await text('例外字段 · segment', dialog)
    await text('例外码 个人 · 不匹配', dialog)
    assert.match(await rounds.nth(1).innerText(), /PROFILE\.client_type/i)
    assert.match(await rounds.nth(1).innerText(), /企业/)
    await fit()
    await shot('qa-trace-role')
    await rounds.nth(1).locator('summary').click()
    await fit()
    await close()
    await close()
  },
  (dir) =>
    execFileSync('python3', [
      '-c',
      'import sys;from server.test_quality_trace import seed; seed(sys.argv[1])',
      dir,
    ]),
)
