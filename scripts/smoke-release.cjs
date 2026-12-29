const run = require('./scenario.cjs')
run('release', async ({ p, server, hit, go, dialog, text, fit, close, shot, assert }) => {
  await go('应用部署')
  await text('本地沙箱')
  const project = await p.evaluate(() => localStorage.getItem('project'))
  async function api(path, options) {
    const res = await p.request.post(server.url + '/api/' + path, {
      data: { project, actor: '测试', ...options },
    })
    const body = await res.json()
    assert.equal(res.status(), 200, body.error)
    return body
  }
  const uploaded = await p.request.post(
    server.url + '/api/batches/upload?' + new URLSearchParams({ project, name: '金额.csv' }),
    { headers: { 'Content-Type': 'application/octet-stream' }, data: Buffer.from('id,amt\nA,10.50') },
  )
  const material = await uploaded.json()
  assert.equal(uploaded.status(), 200, material.error)
  const plan = dictPlan(material.id)
  const checkedPlan = await api('quality', { op: 'check', ...plan })
  const submitted = await api('quality', { op: 'submit', digest: checkedPlan.digest, confirmed: true, ...plan })
  for (let i = 0; i < 300; i++) {
    const detail = await api('quality', { op: 'detail', id: submitted.id })
    if (detail.state === 'ready') break
    if (i === 299) assert.fail('合成测试未完成')
    await new Promise((resolve) => setTimeout(resolve, 50))
  }
  async function attachProof() {
    const proof = dialog.getByLabel('关联验证依据')
    await proof.waitFor()
    for (let i = 0; i < 40; i++) {
      if ((await proof.locator('option').count()) > 1) break
      if (i === 39) assert.fail('未找到可引用的验证依据')
      await new Promise((resolve) => setTimeout(resolve, 100))
    }
    await proof.selectOption({ index: 1 })
  }
  async function reviewAsOther() {
    await dialog.getByLabel('操作人').fill('复核乙')
    await dialog.locator('input[type=checkbox]').first().check()
  }
  const dl = p.waitForEvent('download')
  await hit('接入包')
  assert.equal((await dl).suggestedFilename(), 'regpilot-ssh-kit.zip')
  await fit()
  await hit('离线演练')
  await fit()
  await hit('运行演练', dialog)
  await p
    .locator('.rl-detail[open]')
    .getByText(/模拟接收端返回码 40/)
    .waitFor()
  await hit('生成复核清单', dialog)
  await text('演练复盘', dialog)
  await fit()
  await shot('release-drill')
  await close()
  for (const version of ['1.0.0', '1.0.1']) {
    await hit('发布本地应用')
    await dialog.getByLabel('目标版本').fill(version)
    await hit('一键发布', dialog)
    await text('沙箱已验证', dialog)
    await close()
    await p
      .getByText(new RegExp('活动版本 ' + version))
      .first()
      .waitFor()
  }
  await hit('打开应用')
  await p.frameLocator('iframe[title="G01 核对应用"]').getByText('核对平衡关系').click()
  await close()
  await hit('回滚至 1.0.0')
  await hit('确认回滚', dialog)
  await text('沙箱已验证', dialog)
  await close()
  await hit('发起预检')
  await dialog.getByLabel('变更编号').fill('TEST-105')
  await dialog.getByLabel('变更说明').fill('合成用例验证预检撤回，不连接服务器')
  await attachProof()
  await fit()
  await hit('只做本地预检', dialog)
  await hit('撤回', dialog)
  await dialog.locator('textarea').fill('演练撤回')
  await hit('撤回预检', dialog)
  await text('已撤回', dialog)
  await close()
  await hit('发起预检')
  await dialog.getByLabel('变更编号').fill('TEST-106')
  await dialog.getByLabel('变更说明').fill('浏览器自动化用例，模拟接收端回执')
  await dialog.getByLabel('恢复预案').fill('恢复上一版并复验')
  await attachProof()
  await hit('只做本地预检', dialog)
  await hit('核对发布信息', dialog)
  await fit()
  await reviewAsOther()
  await dialog.locator('textarea').fill('本地自动化模拟审批')
  await hit('确认并连接服务器', dialog)
  await text('已收到健康回执', dialog)
  await fit()
  const download = p.waitForEvent('download')
  await hit('发布记录表', dialog)
  assert.match((await download).suggestedFilename(), /\.xlsx$/)
  await hit('任务详情', dialog)
  await hit('打开发布记录', dialog)
  await text('已收到健康回执', dialog)
  await close()
  await text('TEST-106')
  await hit('登记合成工程包')
  await text('1.0.0')
  await hit('预检工程包')
  await dialog.getByLabel('变更编号').fill('PKG-100')
  await dialog.getByLabel('变更说明').fill('合成工程包预检，不连接客户库')
  await attachProof()
  await hit('只做本地预检', dialog)
  await hit('核对发布信息', dialog)
  await reviewAsOther()
  await dialog.locator('textarea').fill('已核对合成工程包摘要')
  await hit('确认并切换版本', dialog)
  await text('已收到健康回执', dialog)
  await close()
  await p.getByLabel('工程包版本').fill('1.0.1')
  await hit('登记合成工程包')
  await hit('预检工程包')
  await dialog.getByLabel('变更编号').fill('PKG-101')
  await dialog.getByLabel('变更说明').fill('合成工程包第二版')
  await attachProof()
  await hit('只做本地预检', dialog)
  await hit('核对发布信息', dialog)
  await reviewAsOther()
  await dialog.locator('textarea').fill('已核对第二版摘要')
  await hit('确认并切换版本', dialog)
  await text('已收到健康回执', dialog)
  await close()
  await hit('回退至 1.0.0')
  await attachProof()
  await hit('只做本地预检', dialog)
  await hit('核对发布信息', dialog)
  await reviewAsOther()
  await dialog.locator('textarea').fill('回退到上一版工程包')
  await hit('确认并切换版本', dialog)
  await text('已收到健康回执', dialog)
  await close()
  await text('当前 1.0.0')
  await fit()
  await shot('release')
  await hit('离线演练', p.locator('.rl-filter'))
  await p.locator('.rl-records .rl-scroll tbody tr').nth(1).waitFor({ state: 'detached' })
  await text('离线演练', p.locator('.rl-records .rl-scroll'))
  assert.equal(await p.locator('.rl-records .rl-scroll tbody tr').count(), 1)
})

function dictPlan(id) {
  return {
    source: { id },
    plan: {
      keys: ['id'],
      name: '日终金额',
      rules: [{ id: 'R', field: 'amt', check: 'money', arg: '', message: '金额格式' }],
    },
  }
}
