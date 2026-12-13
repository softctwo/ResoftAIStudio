/** Optional local-model run checks pause & resume against a real RPC. No uploaded project materials. */
const run = require('./scenario.cjs')
run('rule-assist', async ({ p, dialog, button, hit, go, text, shot, fit, assert, close }) => {
  const desk = p.locator('main .rb-desk').first()
  await go('法规与需求')
  await hit('生成质量规则')
  await hit('贷款明细演练')
  await hit('条款审校', desk)
  await text('人工判断 2', dialog)
  await text('未确认 12', dialog)
  await hit('人工判断 2', dialog)
  assert.equal(await dialog.locator('article').count(), 2)
  await fit()
  await hit('全部 12', dialog)
  if (process.env.REGPILOT_MODEL_SMOKE === '1') {
    const refs = []
    let hold, waiting
    const block = new Promise((r) => (hold = r)),
      request = new Promise((r) => (waiting = r))
    await p.route('**/api/rulebooks*', async (route) => {
      const data = route.request().postDataJSON()
      if (data.op === 'advise') {
        refs.push(data.ref)
        if (refs.length === 2) {
          const resp = await route.fetch()
          waiting()
          await block
          return route.fulfill({ response: resp })
        }
      }
      return route.continue()
    })
    await hit('开始本机比选 10 条', dialog)
    const timeout = setTimeout(() => waiting('timeout'), 41000)
    const started = await request
    clearTimeout(timeout)
    if (started) throw Error('second request did not start')
    await hit('暂停比选', dialog)
    await text('继续本机比选 9 条', dialog)
    await hit('继续本机比选 9 条', dialog)
    hold()
    await button('已完成比选', dialog).waitFor({ timeout: 60000 })
    assert.equal(refs.length, 11)
    assert.equal(refs[1], refs[2])
    assert.equal(new Set(refs).size, 10)
    assert(!refs.includes('P009') && !refs.includes('P012'))
    assert.equal(await dialog.locator('.ra-list .answer,.ra-list .risk').count(), 10)
    await text('未确认 12', dialog)
    console.log('model run', await dialog.locator('.ra-progress').innerText())
    await fit()
    await shot('assist-model')
  } else {
    await text('本机模型未就绪。可直接核对初选、人工改动和待核实条款。', dialog)
    await shot('assist-checklist')
  }
  await hit('查看原文 P002', dialog)
  await dialog.waitFor({ state: 'hidden' })
  await desk.locator('.rb-form').first().getByLabel('参数').fill('CNY|USD|EUR')
  await hit('条款审校', desk)
  await hit('口径改动 1', dialog)
  await text('当前　币种 · 码值范围 CNY|USD|EUR · 阻断 · 跳过空值', dialog)
  await text('初选　币种 · 码值范围 CNY|USD · 阻断 · 跳过空值', dialog)
  await fit()
  await shot('assist-revised')
  await close()
  await hit('集中核对候选', desk)
  assert.equal(await dialog.locator('input[type=checkbox]').count(), 9)
  assert.equal(await dialog.locator('input[type=checkbox]:checked').count(), 0)
  await close()
})
