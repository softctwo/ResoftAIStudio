const run = require('./scenario.cjs')
run('brief-sources', async (ctx) => {
  const { server, p, dialog, close, assert, text, hit, button, shot, fit, check } = ctx
  const { call } = await require('./brief-reply-setup.cjs')(ctx)
  await close()
  const project = await p.evaluate(() => localStorage.getItem('project'))
  const api = async (body) => {
    const res = await p.request.post(server.url + '/api/customer', {
      data: { ...body, project, actor: '数据组' },
    })
    const o = await res.json()
    assert.equal(res.status(), 200, JSON.stringify(o).slice(0, 160))
    return o
  }
  for (const [system, table, desc, nullable] of [
    ['信贷', 'ODS_LOAN', '自营信贷余额', 'N'],
    ['代理', 'ODS_AGENT', '代理信贷余额', 'N'],
    ['历史迁移', 'ODS_AGENT', '迁移余额', 'Y'],
  ]) {
    const data = Buffer.from(
      'table,field,type,name,nullable,pk,tableName\n' +
        table +
        ',ID,VARCHAR(32),借据编号,N,Y,' +
        desc +
        '\n' +
        table +
        ',AMT,"DECIMAL(16,2)",本金余额,' +
        nullable +
        ',N,' +
        desc +
        '\n',
    )
    const req = await p.request.post(
      server.url + '/api/batches/upload?' + new URLSearchParams({ project, name: system + '合成字典.csv' }),
      { headers: { 'Content-Type': 'application/octet-stream' }, data },
    )
    const opts = {
      source: { id: (await req.json()).id },
      system,
      confirmed: true,
      columns: {
        table: 'table',
        field: 'field',
        type: 'type',
        name: 'name',
        nullable: 'nullable',
        key: 'pk',
        tableName: 'tableName',
      },
    }
    const pre = await api({ ...opts, op: 'preview' })
    await api({ ...opts, op: 'save', parent: pre.parent, token: pre.token })
  }
  const take = (name) => hit(name, dialog)
  await hit('整理草稿')
  await text('筛选结果 2 场', dialog)
  await take('按答复查字典')
  await text('核实草稿主来源', dialog)
  await take('选择唯一匹配 · 1 场')
  await dialog.locator('.bs-scenes button').filter({ hasText: 'S2' }).click()
  await dialog.locator('.bs-evidence article').nth(1).waitFor()
  await dialog.locator('.bs-options').getByText('迁移余额').first().waitFor()
  assert(
    await dialog
      .locator('.bs-options label')
      .first()
      .evaluate((el) => getComputedStyle(el).display === 'grid'),
  )
  await dialog.getByLabel('起草主表 代理 ODS_AGENT').check()
  await dialog.getByLabel('筛选引用证据').fill('未命中词')
  await text('当前筛选没有引用。', dialog)
  await dialog.getByLabel('筛选引用证据').fill('Q008')
  await dialog.locator('.bs-evidence article').nth(1).waitFor()
  await fit([1440, 1280, 1024, 810, 390, 320])
  await shot('brief-sources')
  await take('重算取数候选 · 2 场')
  await take('选择已对源 · 2 场')
  await fit()
  const review = await dialog.locator('.bd-list').innerText()
  assert(review.includes('ODS_LOAN') && review.includes('ODS_AGENT'))
  await shot('brief-sources-result')
  const download = p.waitForEvent('download')
  await take('导出内部核实表')
  const f = await download
  assert.equal(await f.failure(), null)
  await take('核对所选 · 2 场')
  await dialog.getByLabel('交接依据').fill('逐项核实贷款部和代理部的字典及联调口径')
  await check()
  const confirmed = dialog.locator('.bd-check').filter({ hasText: '客户字典版本和主表' }).locator('input')
  await confirmed.uncheck()
  assert(await button('确认生成 2 份草稿', dialog).isDisabled())
  await confirmed.check()
  await fit()
  await take('确认生成 2 份草稿')
  await text('已生成 2 份独立访谈草稿', dialog)
  const m = await call('list')
  assert.equal(m.total, 2)
  for (const row of m.items) {
    const d = await call('detail', { id: row.id })
    const b = d.sourceBrief.binding
    assert.equal(b.system, row.title.includes('S1') ? '信贷' : '代理')
    assert.equal(d.analysis.origin.table, b.table)
    assert.equal(d.analysis.origin.id, b.asset)
    assert.equal(b.before, 0)
    assert.equal(b.after, row.title.includes('S1') ? 1 : 0)
    assert(!d.plan.picks.some((v) => v.ack))
  }
  await take('打开草稿')
  await dialog.waitFor({ state: 'hidden' })
  await p
    .locator('.mt-history .mb-source')
    .getByText(/起草主来源/)
    .waitFor()
  await fit()
})
