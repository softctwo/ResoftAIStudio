const exercise = require('./scenario.cjs')
const fs = require('node:fs')
exercise('trial-seed', async ({ p, hit, go, fit, dialog, check, text, shot, button, assert }) => {
  await go('需求访谈')
  const desk = p.locator('main .mt-work').first()
  const take = (s) => hit(s, desk)
  const pick = (s) => hit(s, dialog)
  async function download(label) {
    const wait = p.waitForEvent('download')
    await pick(label)
    const x = await wait
    assert.match(x.suggestedFilename(), /\.xlsx$/)
    return fs.readFileSync(await x.path())
  }
  await take('多源示例')
  await take('研判原话')
  const predicate = desk.getByLabel('过滤条件', { exact: true })
  const original = await predicate.inputValue()
  assert.match(original, /= 'SELF'/)
  await desk.getByLabel('核对关联 DIM_CLIENT').check()
  const prepare = async (where) => {
    await predicate.fill(where)
    await take('逐项核实')
    for (const key of ['LOAN_ID', 'ORG_NO', 'BALANCE', 'CCY', 'AS_OF', 'INDUSTRY', 'CONTACT']) {
      await desk.locator('.mt-target-list button').filter({ hasText: key }).click()
      await desk.locator('.mt-decision textarea').fill('已核实样例字段、业务范围与实际来源，留存本次原话')
      await desk.locator('.mt-decision input[type=checkbox]').check()
    }
    await take('预检影响')
    await desk.locator('.mt-proof').waitFor()
  }
  const execute = async (result) => {
    await dialog.getByLabel('已核实脱敏输入', { exact: false }).check()
    await pick('验算并留档')
    await text(result, dialog.locator('.tv-stats'))
  }
  await prepare(original.replace("= 'SELF'", "IN ('SELF','AGENT')"))
  await take('验算业务样例')
  await text('准备独立业务样例', dialog)
  await fit()

  await pick('按取数设计造样例')
  assert(await button('生成输入样例', dialog).isDisabled())
  await dialog.getByLabel('样例报告日').fill('2026-11-30')
  await pick('生成输入样例')
  await text('P4 · 过滤条件 · 范围不一致')
  await dialog.locator('.ts-cases button').nth(1).click()
  await text('"AGENT"')
  await fit()
  await shot('seed-scope')
  await dialog.getByLabel('优先字段').selectOption('CONTACT')
  assert(await button('下载待确认样例', dialog).isDisabled())
  await dialog.getByLabel('样例上限').fill('20')
  await pick('重新生成')
  const fallback = dialog.locator('.ts-cases button').filter({ hasText: '主值为空' })
  await fallback.click()
  await text('P14', dialog)
  await dialog.locator('.ts-tabs button').nth(1).click()
  await fit()
  await shot('seed-input')
  const raw = await download('下载待确认样例')
  assert(raw.length > 1100)
  const returned = require('node:child_process').execFileSync(
    'python3',
    [
      '-c',
      'import sys;from server.test_trial_seed import business_return;sys.stdout.buffer.write(business_return(sys.stdin.buffer.read()))',
    ],
    { input: raw },
  )
  await pick('返回验算')
  const mimeType = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
  await dialog
    .getByLabel('导入业务样例文件')
    .setInputFiles({ name: '复核回填.xlsx', mimeType, buffer: returned })
  await text('业务预期', dialog)
  await execute('未通过')
  await dialog.locator('.tv-subject').filter({ hasText: '应排除，实为纳入' }).waitFor()
  await shot('seed-finding')
})
