const run = require('./scenario.cjs')
run('rerun', async ({ p, go, hit, text, dialog, fit, shot, assert, button }) => {
  await p.locator('.project-switch').click()
  await hit('新建项目')
  await p.getByPlaceholder('输入银行与项目名称').fill('信贷报送实施项目')
  await hit('创建项目')
  await p.locator('.project-switch').filter({ hasText: '信贷报送实施项目' }).waitFor()
  await go('交付批次')
  await hit('批量复测')
  await text('当前项目还没有复测起点')
  await hit('关闭', dialog)
  await p.evaluate(async () => {
    const project = localStorage.getItem('project')
    const send = async (path, op, data) => {
      const r = await fetch('/api/' + path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project, actor: '报送测试组', op, ...data }),
      })
      const v = await r.json()
      if (!r.ok) throw Error(v.error)
      return v
    }
    const file = async (name, body) => {
      const r = await fetch('/api/batches/upload?' + new URLSearchParams({ project, name }), {
        method: 'POST',
        headers: { 'Content-Type': 'application/octet-stream' },
        body,
      })
      const v = await r.json()
      if (!r.ok) throw Error(v.error)
      return { id: v.id }
    }
    const source = await file('贷款明细_1130.csv', 'id,amt\nA101,1234.56\nA102,待补\nA103,3824.58\n')
    const right = await file('历史报送_1130.csv', 'id,amt\nA101,1234.56\nA102,85.61\nA103,3824.58\n')
    const ids = []
    for (const [name, kind] of [
      ['贷款余额金额精度', 'test'],
      ['贷款明细合规检查', 'compliance'],
    ]) {
      const plan = {
        name,
        kind,
        scope: '信贷明细 · 余额格式校验',
        keys: ['id'],
        rules: [{ id: 'C11', field: 'amt', check: 'money', arg: '', message: '核对余额' }],
      }
      const { digest } = await send('quality', 'check', { source, plan })
      ids.push(['quality', (await send('quality', 'submit', { source, plan, digest, confirmed: true })).id])
    }
    const pair = (v) => ({ left: v, right: v })
    ids.push([
      'batches',
      (
        await send('batches', 'submit', {
          config: {
            left: source,
            right,
            name: '贷款余额与历史报送逐笔核对',
            date: '2026-11-30',
            mode: 'detail',
            scheme: '历史报送',
            keys: [pair('id')],
            units: pair('元'),
            value: pair('amt'),
          },
        })
      ).id,
    ])
    for (const [path, id] of ids)
      for (let i = 0; i < 100; i++) {
        const v = await send(path, 'detail', { id })
        if (v.state === 'ready') break
        if (v.state === 'failed') throw Error(v.step)
        await new Promise((ok) => setTimeout(ok, 40))
      }
  })
  await hit('批量复测')
  await hit('关联 3 项', dialog)
  await text('已选 3 项', dialog)
  await fit()
  await shot('rerun-pick')
  await hit('更换材料', dialog)
  await fit()
  const picker = p.waitForEvent('filechooser')
  await hit('批量匹配同名文件', dialog)
  await (
    await picker
  ).setFiles({
    name: '贷款明细_1130.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from('id,amt\nA101,1234.56\nA102,85.61\nA103,3824.59\n'),
  })
  await text('已覆盖 3 / 3 项', dialog)
  await shot('rerun-files')
  await hit('预检复测清单', dialog)
  await text('锁定基准', dialog)
  await fit()
  await dialog.getByLabel('复测名称').fill('11 月信贷余额整改 · 第二轮')
  await dialog.locator('.rr-confirm input').check()
  await shot('rerun-plan')
  await hit('执行 3 项复测', dialog)
  await text('需复核', dialog)
  await dialog.locator('.rr-result .rr-state.ready').last().waitFor()
  await button('导出复测记录', dialog).waitFor()
  await fit()
  await shot('rerun')
  assert.equal(await dialog.locator('.rr-result').count(), 3)
  await dialog.getByLabel('仅看需复核').check()
  assert.equal(await dialog.locator('.rr-result').count(), 1)
  const download = p.waitForEvent('download')
  await hit('导出复测记录', dialog)
  assert.match((await download).suggestedFilename(), /\.xlsx$/)
  await hit('本轮结果', dialog)
  await p.locator('.bc-run-head').filter({ hasText: '贷款余额与历史报送逐笔核对' }).waitFor()
  await hit('批量复测')
  await hit('执行记录', dialog)
  await dialog.locator('.rr-headline').first().click()
  await hit('沿用本组范围', dialog)
  await text('已选 3 项', dialog)
  await hit('执行记录', dialog)
  await dialog.locator('.rr-headline').first().click()
  await hit('本轮结果', dialog)
  await p.locator('.qa-panel').waitFor()
})
