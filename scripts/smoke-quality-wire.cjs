/** Quality must catch a shared mistake and trace it after reordered XML output. */
const run = require('./scenario.cjs')
run('quality-wire', async ({ p, server, go, hit, text, dialog, check, close, fit, shot, assert }) => {
  await p.locator('.project-switch').click()
  await hit('新建项目')
  await p.getByPlaceholder('输入银行与项目名称').fill('报文治理练习项目')
  await hit('创建项目')
  await p.locator('.project-switch').filter({ hasText: '报文治理练习项目' }).waitFor()
  const project = await p.evaluate(() => localStorage.getItem('project'))
  const api = async (op, opt = {}) => {
    const response = await p.request.post(server.url + '/api/batches', {
      data: { project, actor: '实施人员', op, ...opt },
    })
    const body = await response.json()
    assert.equal(response.status(), 200, body.error)
    return body
  }
  const upload = async (name, content) => {
    const response = await p.request.post(
      server.url + '/api/batches/upload?' + new URLSearchParams({ project, name }),
      {
        headers: { 'Content-Type': 'application/octet-stream' },
        data: Buffer.from(content),
      },
    )
    const data = await response.json()
    assert.equal(response.status(), 200, data.error)
    return { id: data.id }
  }
  const submit = async (payload) => {
    const pre = await api('wireCheck', payload)
    const { id } = await api('wireSubmit', { ...payload, stamp: pre.stamp, confirmed: true })
    for (let i = 0; i < 120; i++) {
      const d = await api('detail', { id })
      if (d.state === 'ready') return d
      if (d.state === 'failed') throw Error(d.step)
      await p.waitForTimeout(50)
    }
    throw Error('等待报文比对结果超时')
  }
  const source = (v) =>
    '<报送 报告日="20261130">\n  <机构 机构号="010">\n' + v + '\n  </机构>\n  <笔数>2</笔数>\n</报送>'
  const a = '    <账户 账号="JK007"><本金余额>-1.24</本金余额></账户>'
  const b = '    <账户 账号="JK011"><本金余额>9.21</本金余额></账户>'
  const first = await submit({
    plan: {
      name: '账户余额历史核对 · 同错练习',
      date: '2026-11-30',
      scheme: '历史报送',
      units: { left: '元', right: '元' },
      left: {
        ...(await upload('账户首次.xml', source(a + '\n' + b))),
        method: 'xml',
        xml: {
          record: '/报送/机构/账户',
          day: '/报送/@报告日',
          count: '/报送/笔数',
          inherit: ['/报送/机构/@机构号'],
        },
      },
      right: await upload('历史同日转储.csv', '机构号,账号,本金余额\n010,JK007,-1.24\n010,JK011,9.21\n'),
      columns: ['机构号', '账号', '本金余额'].map((left) => ({
        left,
        right: left,
        kind: left === '本金余额' ? 'money' : 'key',
      })),
    },
  })
  assert.equal(first.diff, 0)
  await go('交付批次')
  await text('业务键明细')
  await fit()
  await hit('报文送测')
  await text('"-1.24"', dialog)
  const selector = dialog.getByLabel('送测报文')
  await selector.selectOption(first.id + '-right')
  await dialog.locator('.qw-sample-title').filter({ hasText: '历史同日转储.csv' }).waitFor()
  await selector.selectOption(first.id + '-left')
  await dialog.locator('.qw-sample-title').filter({ hasText: '账户首次.xml' }).waitFor()
  await fit()
  await shot('quality-wire')
  await hit('检查规则', dialog)
  await hit('添加规则', dialog)
  await dialog.getByLabel('检查字段 1').selectOption('本金余额')
  await dialog.getByLabel('检查项 1').selectOption('nonnegative')
  await dialog.getByLabel('口径说明 1').fill('合成练习要求本金余额非负')
  await hit('预检计划', dialog)
  await text('表头和 1 条规则预检通过', dialog)
  await fit()
  await check()
  await hit('开始测试', dialog)
  const panel = p.locator('.qa-panel')
  await text('共 1 项异常', panel)
  await fit()
  await shot('quality-wire-issue')
  await panel.locator('.qa-find').first().click()
  await hit('核验源行', panel)
  await hit('本轮XML定位', dialog)
  await text('记录 1 / 2', dialog)
  await text('"-1.24"', dialog)
  await fit()
  await close()
  await close()
  const next = await submit({
    parent: first.id,
    left: await upload('账户整改.xml', source(b + '\n' + a.replace('-1.24', '1.24'))),
  })
  assert.equal(next.diff, 1)
  await hit('发起复测', panel)
  await dialog.getByLabel('送测报文').selectOption(next.id + '-left')
  await text('"1.24"', dialog)
  assert.equal(await dialog.getByLabel('送测报文').locator('option').count(), 2)
  await hit('锁定口径', dialog)
  await hit('预检计划', dialog)
  await text('表头和 1 条规则预检通过', dialog)
  await check()
  await hit('开始复测', dialog)
  await text('共 0 项异常', panel)
  await hit('本轮未检出 1', panel)
  await hit('核验源行', panel)
  await text('上轮 · 记录 1', dialog)
  await text('本轮 · 记录 2', dialog)
  await fit()
  await shot('quality-wire-recheck')
  await hit('上轮XML定位', dialog)
  await text('记录 1 / 2', dialog)
  await text('"-1.24"', dialog)
  await close()
  await hit('本轮XML定位', dialog)
  await text('记录 2 / 2', dialog)
  await text('"1.24"', dialog)
  await shot('quality-wire-origin')
  await close()
  await close()
  await hit('原核对批次', panel)
  await text('业务键明细')
  await text('报文送测')

  const demo = await api('wireDemo', { fixed: true })
  const fixed = await submit({ plan: demo.plan })
  await hit('报文送测')
  await dialog.getByLabel('送测报文').selectOption(fixed.id + '-left')
  await dialog.locator('.qw-sample-title').filter({ hasText: '定长本次.dat' }).waitFor()
  await dialog.locator('.qw-labels').filter({ hasText: '本金分（分）' }).waitFor()
  await hit('检查规则', dialog)
  await hit('添加规则', dialog)
  await dialog.getByLabel('检查字段 1').selectOption('客户类型')
  await dialog.getByLabel('检查项 1').selectOption('enum')
  await dialog.getByLabel('参数 1').fill('小微')
  await dialog.getByLabel('口径说明 1').fill('合成范围仅允许小微')
  await hit('预检计划', dialog)
  await text('表头和 1 条规则预检通过', dialog)
  await check()
  await hit('开始测试', dialog)
  await text('共 1 项异常', panel)
  await panel.getByText('定长本次.dat').first().waitFor()
  await panel.locator('.qa-find').first().click()
  await hit('核验源行', panel)
  await hit('本轮定长定位', dialog)
  await dialog.getByText('原始行 6').first().waitFor()
  await text('一般企业␠␠', dialog)
  await text('12 – 21 字节', dialog)
  await fit()
  await shot('quality-wire-fixed')
  await close()
  await close()
})
