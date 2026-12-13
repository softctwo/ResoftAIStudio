const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')

const mixed = process.argv.includes('--mixed')
run(mixed ? 'brief-deferred' : 'brief-carry', async (ctx) => {
  const { p, server, dialog, hit, close, go, fit, text, button, assert, shot } = ctx
  const { call } = await require('./brief-reply-setup.cjs')(ctx)
  await close()
  const project = await p.evaluate(() => localStorage.getItem('project'))
  async function post(path, body) {
    const res = await p.request.post(server.url + '/api/' + path, {
      data: { project, actor: '合成实施岗', ...body },
    })
    assert.equal(res.status(), 200)
    return res
  }
  const { items, roles } = await call('briefPool')
  const args = {
    ids: items.sort((a, b) => a.scene.localeCompare(b.scene)).map((x) => x.id),
    roles,
    title: '跨期核实币种',
    owner: '实施负责人',
    due: new Date(Date.now() + 86400000 * 15).toISOString().slice(0, 10),
    mode: 'alone',
  }
  const plan = await call('briefDispatchPlan', args)
  assert.equal(plan.total, 2)
  const { record } = await call('briefDispatchSave', { ...args, token: plan.token, confirmed: true })
  const response = await post('meetings', {
    op: 'briefDispatchFile',
    id: record.id,
    digest: record.digest,
    role: '业务负责人',
  })
  const buffer = execFileSync(
    process.env.PYTHON || 'python3',
    [
      '-c',
      [
        'import sys',
        'from server import mapping_excel, test_brief_dispatch as kit',
        'book=kit.opened(sys.stdin.buffer.read())',
        "kit.fill(book,'S001-Q009',kit.kit.reply('币种按当期交易原币确认'))",
        mixed ? "kit.fill(book,'S002-Q009',kit.kit.reply('暂停内容不应展示'))" : '',
        'sys.stdout.buffer.write(mapping_excel.write_workbook(book))',
      ].join('\n'),
    ],
    { input: await response.body() },
  )
  const { book } = await (await post('mapping/load', { version: 1 })).json()
  const sheet = book.sheets.find((x) => x.name === '取数场景')
  sheet.rows.find((x) => x[0] === 'S2')[2] = '代理贷款 · 补充统计范围'
  await post('mapping/save', { book, base: 1, note: '代理贷款统计口径修订' })
  await p.reload()
  await go('需求访谈')
  await hit('分岗发放')
  const take = (x) => hit(x, dialog)
  await text('需衔接新版', dialog)
  await take('批量衔接')
  await text('场景或筛选变化', dialog)
  await text('两版一致', dialog.locator('tbody'))
  assert.equal(await dialog.locator('tbody input:disabled').count(), 1)
  await dialog.getByLabel('换版核对结果').selectOption('blocked')
  assert.equal(await dialog.locator('tbody tr').count(), 1)
  await dialog.getByLabel('换版核对结果').selectOption('')
  await take('选择一致 1 份')
  await dialog
    .getByLabel('衔接依据')
    .fill('变更单 J-108 只修改了代理贷款的统计范围，自营范围和问题保持一致。')
  assert(await button('衔接 1 份提纲', dialog).isDisabled())
  await dialog.locator('.modal-footer input').check()
  await fit()
  assert((await dialog.getByLabel('衔接依据').boundingBox()).height <= 42)
  await shot('carry-compare')
  await take('衔接 1 份提纲')
  await text('已衔接 1 份提纲 · 保留 2 项答复', dialog)
  await fit()
  await shot('carry-result')
  await take('进入答复回收')
  await dialog.getByLabel('上传多份访谈答复').setInputFiles({
    name: '上轮答复.xlsx',
    buffer,
    mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  })
  if (mixed) {
    await dialog.locator('.bret-by-scene summary').first().click()
    assert.match(
      await dialog.locator('.bret-by-scene p').first().innerText(),
      /发出 R3 → 回收核对时 R3\s+S002-Q009 第 3 行/,
    )
    assert(!(await dialog.innerText()).includes('暂停内容不应展示'))
    await fit()
    await shot('defer-before')
    await take('仅核对可回收的 1 行')
    await take('恢复整表暂停')
    await take('仅核对可回收的 1 行')
    await dialog.locator('.bret-why input[type=checkbox]').check()
    await dialog.getByLabel('暂缓处理依据').fill('变更单 J-108 代理部分待业务重新确认，原件已归档。')
    await fit()
    await shot('defer-plan')
  }
  await take('勾选筛选内新增已答复 1 项')
  await dialog.locator('.bret-ack input').check()
  await take('采纳 1 项')
  await text('已采纳 1 项 · 1 份提纲已更新', dialog)
  if (mixed) {
    await text('共暂缓 1 行', dialog)
    const pending = p.waitForEvent('download')
    await take('下载暂缓清单')
    const workbook = await pending
    execFileSync(process.env.PYTHON || 'python3', [
      '-c',
      [
        'import sys',
        'from server.test_brief_dispatch import opened',
        "book=opened(open(sys.argv[1],'rb').read())",
        "assert book[1]['rows'][1][:3]==['1','3','S002-Q009']",
        "assert '暂停内容不应展示' not in str(book)",
      ].join('\n'),
      await workbook.path(),
    ])
    await fit()
    await shot('defer-accepted')
  }
  await close()
  await hit('分岗发放')
  await take('分发记录')
  await take('查看进度')
  await text('R3 → R5', dialog)
  await dialog.locator('td.bs-hot').filter({ hasText: '需衔接新版' }).first().waitFor()
  const result = await call('briefDispatch', { id: record.id })
  assert.equal(result.roles['业务负责人'].unlinked, 1)
  assert.equal(result.roles['业务负责人'].resolved, 1)
})
