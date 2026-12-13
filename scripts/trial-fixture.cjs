/** Start from the same checked multi-source interview, without saving in the user's sandbox. */
const fs = require('node:fs')
module.exports = async function multiTrial({ p, hit, go, dialog, text, assert }) {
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
  return { desk, take, pick, download, original, prepare, execute }
}
