const { execFileSync } = require('node:child_process')
const { readFileSync } = require('node:fs')
const run = require('./scenario.cjs')

run('brief-focus', async (ctx) => {
  const { p, dialog, hit, close, fit, shot, assert, text } = ctx
  await require('./brief-reply-setup.cjs')(ctx)
  await close()
  await hit('分岗发放')
  const take = (name) => hit(name, dialog)
  const choose = async (value, count) => {
    const select = dialog.getByLabel('问题范围')
    await select.selectOption(value)
    await dialog.locator('[aria-label=问题范围]:enabled').waitFor()
    await text('本页可发场次 · 18 道待答中选出 ' + count + ' 道', dialog)
    assert.equal(await select.inputValue(), value)
  }
  await choose('amountFields', 0)
  assert(await dialog.getByRole('button', { name: '选择可发 0 场' }).isDisabled())
  await choose('gap', 4)
  await take('选择可发 2 场')
  await text('已选场次 · 18 道待答中选出 4 道', dialog)
  await choose('alone', 2)
  assert.equal(await dialog.locator('tbody input:checked').count(), 0)
  await choose('example', 2)
  await take('选择可发 2 场')
  await dialog.getByLabel('分发批次名称').fill('贷款补录口径 · 查证原始台账')
  await dialog.getByLabel('回收负责人').fill('实施负责人')
  await fit()
  await shot('focus-pool')
  await take('预检发放范围')
  await text('2 场 · 2 题', dialog)
  await dialog.locator('.bd-subject summary').first().click()
  await text('Q010 · 补录日期', dialog)
  await text('同定义单一取法 · 台账与复核人', dialog)
  await fit()
  await shot('focus-check')
  await dialog.locator('.modal-footer input[type=checkbox]').check()
  await take('冻结分发批次')
  await text('全部岗位 ZIP', dialog)
  await dialog.locator('.bd-subject summary').first().click()
  await text('Q010 · 补录日期', dialog)
  const ready = p.waitForEvent('download')
  await take('下载台账与复核人表')
  const file = readFileSync(await (await ready).path())
  execFileSync(
    process.env.PYTHON || 'python3',
    [
      '-c',
      [
        'import sys',
        'from server.test_brief_dispatch import opened',
        'book=opened(sys.stdin.buffer.read())',
        'assert [x[0] for x in book[2]["rows"][1:]]==["S001-Q010","S002-Q010"]',
        'assert not any(part in str(book) for part in ["ODS_AGENT","Q008","合成纪要","旧系统直取","余额取自","线下台账是否已补录"])',
        'assert all(x[-1].count("独立说明本场")==1 for x in book[3]["rows"][1:])',
      ].join('\n'),
    ],
    { input: file },
  )
  await fit()
})
