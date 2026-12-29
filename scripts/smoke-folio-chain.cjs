/** 同一演练项目连续完成取数、测试、部署和交付文档。作者：张彦龙 */
const { execFileSync } = require('node:child_process')
const run = require('./scenario.cjs')

run('folio-chain', async ({ p, server, hit, dialog, text, go, close, check, assert }) => {
  p.setDefaultTimeout(20000)
  const ack = () => p.locator('dialog input[type=checkbox]').check()
  const save = async () => {
    await hit('确认保存')
    await p.locator('dialog').waitFor({ state: 'detached' })
  }
  async function index() {
    const res = await p.request.post(server.url + '/api/dossiers', {
      data: { project: 'huadong', op: 'index' },
    })
    const body = await res.json()
    assert.equal(res.status(), 200, body.error)
    return body
  }
  async function prepare(selected, stage = '测试交付', scope = 'client') {
    const res = await p.request.post(server.url + '/api/dossiers', {
      data: {
        project: 'huadong',
        op: 'prepare',
        stage,
        selected,
        scope,
        title: '合成试用交接',
        note: '演练遗留事项由实施组跟进',
        outward: scope === 'client' ? '已核对报送范围和统计区间。' : '',
        projectConfirmed: scope === 'client',
      },
    })
    const body = await res.json()
    assert.equal(res.status(), 200, body.error)
    return body
  }

  await go('ETL 开发')
  await hit('源表联调')
  await hit('保存首个版本')
  await save()
  await p.locator('.ex-scenes tr').filter({ hasText: 'S03' }).click()
  await hit('绑定源表')
  await hit('载入异常样例')
  await ack()
  await hit('开始联调')
  await text('3 项异常，已拦截输出')
  await hit('换源复测')
  await hit('载入合成总账')
  await ack()
  await hit('开始联调')
  await text('核验通过，已归档到项目材料')
  const paused = await index()
  const extract = paused.items.find((x) => x.kind === 'extract')
  assert.match(extract.blocks.join('\n'), /源表联调/)
  assert.match(extract.blocks.join('\n'), /复测变化/)
  await hit('复测变化')
  await hit('确认复测 · 2 项')
  await p.locator('dialog textarea').fill('核实异常金额已修复，源端重复记录已去重')
  await ack()
  await hit('确认关闭 2 项')
  await text('已关闭')

  await go('数据测试')
  await hit('演练复测流程')
  await text('合成信贷明细-第1轮.csv', dialog)
  await hit('检查规则', dialog)
  await hit('预检计划', dialog)
  await text('表头和 7 条规则预检通过', dialog)
  await dialog.locator('input[type=checkbox]').check()
  await hit('开始测试', dialog)
  await text('共 10 项异常')
  const first = await index()
  const round = first.items.find((x) => x.kind === 'test')
  assert.match(round.blocks.join('\n'), /数据测试/)
  assert.match(round.blocks.join('\n'), /确认复测/)
  const panel = p.locator('.qa-panel')
  const wizard = p.locator('.qa-wizard[open]')
  for (const [stage, summary] of [
    ['部分修复样本', '共 2 项异常'],
    ['完整修复样本', '共 0 项异常'],
  ]) {
    await hit('发起复测', panel)
    await hit(stage, dialog)
    await hit('锁定口径', wizard)
    await hit('预检计划', wizard)
    await text('表头和 7 条规则预检通过', wizard)
    await check()
    await hit('开始复测', wizard)
    await text(summary, panel)
  }
  await hit('确认复测', panel)
  await dialog.locator('textarea').fill('逐笔核验全部原始键和修复记录')
  await check()
  await hit('确认关闭 4 单', dialog)
  await text('4 张已关闭', panel)

  await go('应用部署')
  await hit('离线演练')
  await hit('运行演练', dialog)
  await p.locator('.rl-detail[open]').getByText(/模拟接收端返回码 40/).waitFor()
  await close()
  await hit('发布本地应用')
  await dialog.getByLabel('目标版本').fill('1.0.0')
  await hit('一键发布', dialog)
  await text('沙箱已验证', dialog)
  await close()
  const released = await index()
  const sandbox = released.items.find((x) => x.kind === 'release' && x.title === 'sandbox')
  const offline = released.items.find((x) => x.kind === 'release' && x.title === 'offline')
  assert.match(sandbox.blocks[0], /本地沙箱已验证/)
  assert.match(sandbox.blocks[0], /应用部署/)
  assert.doesNotMatch(sandbox.blocks[0], /缺少远程健康回执/)
  assert.match(offline.blocks[0], /离线演练已完成/)
  const chosen = released.items.filter((x) => x.kind === 'release').map((x) => x.key)
  const held = await prepare(chosen)
  assert.match(held.info.blocks.join('\n'), /还不是正式部署回执/)

  await go('问题台账')
  await hit('更多筛选')
  await p.getByLabel('筛选优先级').selectOption('高')
  await p.getByLabel('处理状态').selectOption('待处理')
  await p.getByText('0103 / A02 / USD · 仅历史报送', { exact: true }).waitFor()
  for (let guard = 0; guard < 12; guard++) {
    if (await p.getByText('没有符合条件的问题').count()) break
    const row = p.locator('.cs-list tbody tr').filter({ hasText: '待处理' }).first()
    if (!(await row.count())) break
    const title = (await row.locator('.cs-title span').first().innerText()).trim()
    await row.getByRole('button', { name: '处理', exact: true }).click()
    await dialog.getByLabel('处理状态').selectOption('已关闭')
    await dialog.getByLabel('复测结论（关闭必填）').fill('合成演练种子问题已按口径确认，试用接受剩余风险。')
    await dialog.getByLabel('例外关闭理由（没有合格复测依据时填写）').fill('种子问题没有后续复测任务。')
    await hit('保存处理记录', dialog)
    await dialog.waitFor({ state: 'hidden' })
    await p.locator('.cs-list tbody').getByText(title, { exact: true }).waitFor({ state: 'hidden' })
  }
  const closed = await index()
  assert.equal(closed.counts.high, 0)
  const kept = closed.items.filter((x) => ['extract', 'test'].includes(x.kind))
  assert.equal(kept.length, 2)
  assert.deepEqual(
    kept.flatMap((x) => x.blocks),
    [],
  )

  await go('项目交付')
  await hit('成套文档')
  await hit('智能编排', dialog)
  await dialog.getByText(/当前阶段缺少正式成果/).waitFor()
  await hit('取消', dialog)
  await p.getByLabel('选择 本币及外币').check()
  await p.getByLabel('选择 合成演练 · 贷款明细质量检查').check()
  await text('已选 2 份')
  await hit('成套文档')
  await dialog.getByLabel('交接主题（内部）').fill('合成试用测试交付')
  await dialog.getByLabel('内部交接说明').fill('演练遗留的中优先级问题由实施组跟进。')
  await dialog.getByLabel('交接用途').selectOption('client')
  await dialog.getByLabel('确认客户分册所属项目').check()
  await dialog.getByLabel('客户可见项目简称').fill('信贷报送验证')
  await dialog.getByLabel('客户可见说明').fill('已核对报送范围和统计区间。')
  await hit('编辑报送数据测试与回归报告', dialog)
  await dialog.getByLabel('生成本册客户摘要').check()
  await hit('预检全套', dialog)
  await text('阻断 0')
  assert.equal(await p.getByText('未满足交付条件，仅可内部移交').count(), 0)
  await check()
  await hit('提交复核')
  await text('交接单 #1 · 待复核')
  await hit('确认复核')
  await dialog.getByLabel('操作意见').fill('已核对联调、复测和种子问题例外关闭')
  await check()
  await hit('确认复核')
  await text('交接单 #1 · 已复核')
  await hit('下载客户摘要')
  await check()
  const waiting = p.waitForEvent('download')
  await hit('下载客户摘要')
  const file = await waiting
  const result = execFileSync('python3', ['scripts/verify-delivery.py', await file.path()]).toString()
  assert.match(result, /客户摘要/)
})
