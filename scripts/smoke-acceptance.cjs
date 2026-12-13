/** Run a release through actual signed-off project evidence, without client data. */
const run = require('./scenario.cjs')
run('acceptance', async ({ p, server, hit, button, go, text, dialog, close, check, shot, fit, assert }) => {
  await p.locator('.project-switch').click()
  await hit('新建项目')
  await p.getByPlaceholder('输入银行与项目名称').fill('回归核对一期')
  await hit('创建项目')
  await p.locator('.project-switch').filter({ hasText: '回归核对一期' }).waitFor()
  const project = await p.evaluate(() => localStorage.getItem('project'))
  const title = '余额报送的金额精度与负数处理'
  async function api(path, options) {
    const res = await p.request.post(server.url + '/api/' + path, {
      data: { project, actor: '实施甲', ...options },
    })
    const body = await res.json()
    assert.equal(res.status(), 200, body.error)
    return body
  }
  await api('knowledge', {
    op: 'publish',
    confirmed: true,
    kind: '产品需求',
    status: '待评估',
    area: '数据质量',
    title,
    context: '余额明细在不同报表使用了不同精度。',
    solution: '统一金额小数处理并验证负值冲正。',
    acceptance: '两位小数原值保留。允许带负号冲正。',
  })
  await go('产品需求池')
  const detail = p.locator('.pd-detail')
  await text(title, detail)
  async function move(status) {
    await hit('推进研发', detail)
    await dialog.getByLabel('目标状态').selectOption(status)
    await dialog.getByLabel('负责组').selectOption('数据质量组')
    if (status !== '已验收') await dialog.getByLabel('目标版本').fill('3.7.1')
    await dialog.locator('input[type=date]').fill('2027-01-28')
    await dialog.getByLabel('变更依据').fill('按验证范围推进研发版本。')
    if (status === '待验收') {
      await dialog.getByLabel('验收方式').selectOption('proof')
      await dialog.getByText('验收条件 · 2 / 12 项', { exact: false }).waitFor()
      await fit()
      await shot('acceptance-policy')
    }
    await check()
    await hit('保存进度', dialog)
    await dialog.waitFor({ state: 'detached' })
    await text(status, detail)
  }
  for (const status of ['已排期', '研发中', '待验收']) await move(status)
  await hit('项目回访', detail)
  await dialog.getByText('请使用当前版本完成数据测试', { exact: false }).waitFor()
  assert(await button('提交回访').isDisabled())
  await fit()
  await close()
  const mat = await p.request.post(
    server.url + '/api/batches/upload?' + new URLSearchParams({ project, name: '虚拟实测.csv' }),
    {
      headers: { 'Content-Type': 'application/octet-stream' },
      data: Buffer.from('id,amt\nD1,13.04\nD2,-50.36\n'),
    },
  )
  const { id } = await mat.json()
  const opt = {
    plan: {
      name: '余额精度与负数验证',
      kind: 'test',
      keys: ['id'],
      rules: [{ id: 'A01', field: 'amt', check: 'money', arg: '', message: '核对金额' }],
    },
    source: { id },
  }
  const { digest } = await api('quality', { op: 'check', ...opt })
  const qa = await api('quality', { op: 'submit', digest, confirmed: true, ...opt })
  for (let i = 0; i < 100; i++) {
    const r = await api('quality', { op: 'detail', id: qa.id })
    if (r.state === 'ready') break
    assert(r.state !== 'failed', r.step)
    await new Promise((done) => setTimeout(done, 30))
  }
  await hit('项目回访', detail)
  await text('1 份成果可用 · 0 份不可用')
  await dialog.getByLabel('实测版本').fill('3.7.1')
  await dialog.getByLabel('验证环境').selectOption('用户验收')
  for (const i of [1, 2]) {
    await dialog.getByLabel('第 ' + i + ' 项结论').selectOption('通过')
    await dialog.getByLabel('第 ' + i + ' 项成果').selectOption({ index: 1 })
  }
  await dialog.getByLabel('回访说明').fill('对照测试版本的两笔余额，保留金额精度及冲正符号。')
  await check()
  await fit()
  await shot('acceptance')
  await hit('提交回访', dialog)
  await dialog.waitFor({ state: 'detached' })
  await text('可申请验收', detail)
  await p.getByLabel('验收筛选').selectOption('可验收')
  await hit('查看逐项覆盖', detail)
  await text('未执行', dialog)
  await fit()
  await shot('acceptance-grid')
  await close()
  const [book] = await Promise.all([p.waitForEvent('download'), hit('导出本项目回访底稿', detail)])
  assert.match(book.suggestedFilename(), /回访底稿.*xlsx$/)
  assert.equal(await book.failure(), null)
  await move('已验收')
  await text('重新打开', detail)
  await fit()
  await shot('accepted')
})
