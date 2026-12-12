/** Synthetic evidence grouping through review and publication. No user database or model. */
const run = require('./scenario.cjs')
run('diagnosis', async ({ p, server, hit, go, text, dialog, fit, assert, shot, close }) => {
  const titles = [
    '同一客户相同借据主键重复',
    '展期业务重复计入汇总',
    '主键重复导致下游多条记录',
    '机构代码字典缺少变更版本',
    '撤销交易遗漏',
    '报告日跨月未更新',
    '重复装载旧版余额',
  ]
  for (const [n, title] of titles.entries()) {
    const res = await p.request.post(server.url + '/api/cases', {
      data: {
        project: 'huadong',
        title,
        category: n < 3 ? '产品问题' : '数据问题',
        actor: '测试员',
        owner: ['张敏', '李薇', '陈晓'][n % 3],
        status: n % 2 ? '修复中' : '待复测',
        priority: n % 3 ? '高' : '中',
        evidence: '合成情景，仅项目内部使用 ' + n,
        note: '已复核源文件',
      },
    })
    assert.equal(res.status(), 200)
  }
  await p.reload()
  await go('问题台账')
  await hit('归因复盘')
  await text('信号分布')
  await p.getByLabel('纳入复盘 ' + titles[0]).check()
  await p.getByLabel('纳入复盘 ' + titles[2]).check()
  await fit()
  await shot('diagnosis')
  await hit('研判所选 · 2')
  await text('新建归因复盘')
  await p.getByLabel('复盘标题').fill('借据主键重复 · 版本区间相交')
  await p.getByLabel('根因所在环节').selectOption('取数与映射')
  await p.getByLabel('影响范围').fill('两张关联报表，汇总与明细同时受影响。')
  await p.getByLabel('根因与定位依据').fill('同一业务键在报告日命中两条版本，回查源行发现生效区间相交。')
  await p.getByLabel('验证记录与结论').fill('在合成样本中纠正重叠区间，复跑两组业务键，结果恢复一一对应。')
  await hit('引用措施和防复发建议')
  await p.locator('.dx-evidence summary').first().click()
  await fit()
  await shot('diagnosis-plan')
  await hit('保存归因草稿')
  await hit('修订复盘')
  await hit('追加关联问题')
  await dialog.getByPlaceholder('按标题、编号或模块查找同类问题').fill('重复装载旧版')
  await dialog.locator('label.dx-candidate').filter({ hasText: titles[6] }).locator('input').check()
  await hit('追加 1 条并重新研判')
  await dialog.waitFor({ state: 'detached' })
  await text('来源问题 · 3')
  await p.locator('.dx-check').filter({ hasText: '已逐条核实' }).locator('input').check()
  await hit('提交归因复核')
  await hit('通过复核')
  await dialog.getByLabel('核实依据或原因').fill('按同一报告日和业务键检查了处理前后的关联基数。')
  await dialog.locator('input[type=checkbox]').check()
  await hit('确认通过复核')
  await text('已复核')
  const [file] = await Promise.all([
    p.waitForEvent('download'),
    (async () => {
      await hit('复盘底稿')
      await dialog.locator('input[type=checkbox]').check()
      await hit('确认导出复盘底稿')
    })(),
  ])
  assert(file.suggestedFilename().includes('diagnosis'))
  await p.locator('.toast').waitFor({ state: 'hidden' })
  await fit()
  await shot('diagnosis-reviewed')
  await hit('提报研发')
  await dialog.getByText('复盘 V3', { exact: false }).waitFor()
  assert(!(await dialog.textContent()).includes('合成情景'))
  assert(
    !(await dialog.locator('textarea').evaluateAll((ns) => ns.map((n) => n.value).join())).includes(
      '生效区间相交',
    ),
  )
  await dialog.locator('input[type=checkbox]').last().check()
  await hit('确认发布')
  await text('重复与粒度检查与定位')
  await go('问题台账')
  const row = p.locator('.cs-scroll tr').filter({ hasText: titles[0] })
  await hit('处理', row)
  await hit('查找本项目已复核方案', dialog)
  await dialog.locator('summary').filter({ hasText: '借据主键重复 · 版本区间相交' }).click()
  await hit('引用项目处理方案')
  assert(
    (await dialog.getByPlaceholder('记录原因、修复动作及后续计划').inputValue()).includes('参考归因复盘'),
  )
  await hit('保存处理记录')
  await dialog.waitFor({ state: 'detached' })
  await hit('归因复盘')
  await p.locator('.dx-tabs button').filter({ hasText: '复盘记录 1' }).click()
  await p.locator('.dx-record').filter({ hasText: '待更新' }).click()
  await text('来源问题版本已变化。原结论保留在历史中，重新核实前不会用于推荐和新共享。')
  assert.equal(await p.getByRole('button', { name: '提炼方案' }).count(), 0)
  await hit('返回复盘记录')
  await hit('返回问题台账')
  await hit('处理', row)
  await hit('查找本项目已复核方案', dialog)
  await dialog.getByText('找到 0 项有效复盘', { exact: false }).waitFor()
  await close()
  await p.keyboard.press('Control+k')
  await dialog.getByLabel('搜索项目', { exact: true }).fill('版本区间相交')
  await dialog.locator('.wl-diagnosis').first().click()
  await text('归因详情')
  await text('待更新')
})
