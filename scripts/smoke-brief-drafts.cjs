const run = require('./scenario.cjs')
const bridge = process.argv.includes('--bridge')
run(bridge ? 'meeting-bridge' : 'brief-drafts', async (ctx) => {
  const { p, dialog, hit, close, fit, text, button, assert, shot } = ctx
  const { call, answers } = await require('./brief-reply-setup.cjs')(ctx)
  await close()
  const take = (name) => hit(name, dialog)
  const input = await call('sample')
  const packet = (await call('briefCompose', { input: { ...input, text: '' } })).packet
  let current = await call('briefSave', { input: packet.source, tag: packet.tag })
  for (const key of ['Q007', 'Q008', 'Q009']) {
    const { id, digest } = current.record
    current = await call('briefNote', {
      id,
      digest,
      key,
      answer: {
        answer: '取自 ODS_LOAN.PRIN_FEN，按分转元',
        status: '已答复',
        day: '2026-01-20',
        author: '业务经办',
        basis: '演练-010',
      },
    })
  }
  await hit('整理草稿')
  await text('筛选结果 2 场', dialog)
  assert.equal(await dialog.locator('.bd-list input').count(), 2)
  await fit()
  await shot('brief-drafts')
  await dialog.getByLabel('提纲范围').selectOption('1')
  await text('疑似错位 2', dialog)
  await take('核实字段')
  await text('逐题核实取数候选', dialog)
  await dialog.getByLabel('字段整理结果').selectOption('疑似错位')
  await text('2 / 6 个字段', dialog)
  assert.equal(await dialog.locator('tbody tr').count(), 2)
  await fit()
  await shot('brief-misplaced')
  await take('全部答复原话 · 3 题')
  await text('P6', dialog)
  await take('返回清单')
  await dialog.getByLabel('提纲范围').selectOption('0')
  await text('筛选结果 2 场', dialog)
  await take('核实字段')
  await text('逐题核实取数候选', dialog)
  const shown = await dialog.innerText()
  assert(answers.some((v) => shown.includes(v)))
  assert(!(await dialog.innerText()).includes('是否已补录'))
  await take('返回清单')
  await ctx.check()
  await text('核对所选 · 2 场', dialog)
  const download = p.waitForEvent('download')
  await take('导出内部核实表')
  const file = await download
  assert.match(file.suggestedFilename(), /^RegPilot-Interview-Review-.+xlsx$/)
  assert.equal(await file.failure(), null)
  await take('核对所选 · 2 场')
  await text('确认转为访谈草稿', dialog)
  assert(await button('确认生成 2 份草稿', dialog).isDisabled())
  await dialog.getByLabel('交接依据').fill('本周贷款条线核实纪要，继续补问关联和台账')
  await ctx.check()
  await fit()
  await shot('brief-draft-check')
  await take('确认生成 2 份草稿')
  await text('已生成 2 份独立访谈草稿', dialog)
  await fit()
  const plan = await call('briefDraftPlan')
  assert.equal(plan.total, 0)
  assert.equal(plan.version, 1)
  await take('打开草稿')
  await text('继续编辑')
  await fit()
  if (!bridge) return
  const project = await p.evaluate(() => localStorage.getItem('project'))
  const post = async (path, body) => {
    const res = await p.request.post(ctx.server.url + '/api/mapping/' + path, {
      data: { project, actor: '合成实施岗', ...body },
    })
    assert.equal(res.status(), 200)
    return res.json()
  }
  const { book } = await post('load', { version: 1 })
  const sheet = book.sheets.find((x) => x.name === '取数场景')
  sheet.rows.find((x) => x[0] === 'S2')[2] = '代理贷款 · 仅存量'
  await post('save', { book, base: 1, note: '仅更换代理贷款场景' })
  await p.reload()
  await ctx.go('需求访谈')
  await p
    .getByRole('button', { name: /记录与复核/ })
    .first()
    .click()
  await p.locator('.mt-subject').filter({ hasText: 'S1' }).first().click()
  await hit('草稿换版')
  await take('核对版本')
  await text('共 2 份 · 本页可换版 1 份', dialog)
  await text('场景或筛选变化', dialog)
  await dialog.locator('summary').first().click()
  await fit()
  await shot('meeting-bridge')
  const filter = dialog.getByLabel('查询待换版草稿')
  await filter.fill('S1')
  assert.equal(await dialog.locator('tbody tr').count(), 0)
  await take('核对版本')
  await text('共 1 份 · 本页可换版 1 份', dialog)
  await take('选择本页可换版草稿')
  await take('核对所选 · 1 份')
  await dialog.getByLabel('换版依据').fill('仅调整代理贷款，已对照确认自营贷款各项未改')
  await ctx.check()
  await fit()
  await take('另存 1 份新版草稿')
  await text('1 份草稿已由 V1 衔接至 V2', dialog)
  await take('打开新版草稿')
  await p
    .locator('.mt-history .mb-source')
    .getByText(/草稿由 V1 衔接至 V2/)
    .waitFor()
  await p
    .locator('.mt-history .mb-source')
    .getByText(/最初提纲/)
    .waitFor()
  await fit()
  await shot('meeting-bridge-result')
  const list = await call('bridgeIndex')
  assert.equal(list.groups[0].total, 1)
  assert.equal(list.current, 2)
})
