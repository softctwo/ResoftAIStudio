const run = require('./scenario.cjs')
run('dialogue', async ({ p, go, dialog, text, hit, button, assert, fit, shot }) => {
  await go('需求访谈')
  const desk = p.locator('main .mt-work').first()
  const click = (name) => hit(name, desk)
  await click('载入访谈示例')
  const field = desk.getByLabel('业务原话')
  await p.waitForFunction(() => document.querySelector('.mt-text').value.includes('PRIN_FEN'))
  const intro = (await field.inputValue()).split('\n').slice(0, 6)
  await field.fill(
    [
      ...intro,
      '访谈人：借据编号怎么取？',
      '业务：取 ODS_LOAN.NOTE_NO，原样报送。',
      '问题 2：机构号取自哪列？',
      '答复 2：BRANCH_ID，直取。',
      '问：本金余额按什么口径取数？',
      '数据组：取 PRIN_FEN，按分转元。',
      '问：币种怎么填？ 答：CURRENCY，转为大写。',
      '数据日期使用报告日。',
      '线下调整额来自手工台账，是否入库待确认。',
      '业务最终确认：机构号取自 ODS_LOAN.BRANCH_ID，去掉首尾空格。',
    ].join('\n'),
  )
  await click('研判原话')
  await desk.locator('.mr-start').click()
  await text('补访取数草稿', dialog)
  assert.equal(await dialog.locator('.mr-row button').count(), 18)
  await dialog.getByLabel('带入 ORG_NO').check()
  await fit()
  await shot('meeting-review')
  await dialog.getByLabel('带入 OFFBOOK').check()
  await text('追问草稿', dialog)
  await hit('带入草稿 2 项', dialog)
  await desk.locator('.mr-start').click()
  await dialog.locator('.mr-row button').filter({ hasText: '借据编号' }).click()
  assert.equal(await dialog.getByRole('checkbox').count(), 0)
  await hit('前往字段核实', dialog)
  const refs = desk.locator('.mt-ref input')
  assert.equal(await refs.count(), 2)
  await refs.first().uncheck()
  assert(!(await refs.last().isChecked()))
  await refs.last().check()
  assert(await refs.first().isChecked())
  await fit()
  await shot('meeting-pair')
  const choose = (code) => desk.locator('.mt-target-list button').filter({ hasText: code }).click()
  await choose('ORG_NO')
  const area = desk.locator('.mt-decision')
  assert.equal(await area.getByLabel('加工方式').inputValue(), '去空格')
  assert.equal(await area.locator('input[type=checkbox]').isChecked(), false)
  await choose('OFFBOOK')
  assert.match(await area.locator('textarea').inputValue(), /重复/)
  await click('保存草稿')
  await button('已保存 R1', desk).waitFor()
  await go('项目资产')
  await go('需求访谈')
  await button('已保存 R1', desk).waitFor()
  assert.match(await desk.locator('.mt-decision textarea').inputValue(), /重复/)
})
