const run = require('./scenario.cjs')
run('assistant', async ({ p, server, hit, go, text, dialog, fit, assert, shot, close }) => {
  const added = await p.request.post(server.url + '/api/cases', {
    data: {
      project: 'huadong',
      title: '展期贷款重复计入当期余额',
      actor: '实施一组',
      owner: '陈明',
      status: '修复中',
      priority: '高',
      category: '产品问题',
      due: '2026-01-01',
      evidence: '演示用余额口径，项目内部核实',
    },
  })
  assert.equal(added.status(), 200)
  await p.reload()
  await text('项目研判')
  await fit()
  await shot('advisor-home')
  async function send(prompt) {
    await p.locator('.prompt textarea').fill(prompt)
    await hit('发送任务')
    await dialog.locator('.as-head').waitFor()
  }
  await send('今天项目交付要优先处理什么')
  await dialog.locator('.as-action').filter({ hasText: '展期贷款' }).first().waitFor()
  await fit()
  await shot('advisor')
  await hit('归档简报', dialog)
  await text('内部简报 Word', dialog)
  const download = p.waitForEvent('download')
  await hit('内部简报 Word', dialog)
  assert.match((await download).suggestedFilename(), /^RegPilot-Brief-.*\.docx$/)
  await hit('已存简报', dialog)
  await dialog.locator('.as-archive button').first().click()
  await text('内部简报 Word', dialog)
  await dialog.getByLabel('研判问题').fill('我负责的逾期产品问题')
  await hit('研判', dialog)
  await dialog.locator('.as-head p').filter({ hasText: '当前范围有 1 个未关闭问题' }).waitFor()
  await fit()
  await shot('advisor-issues')
  await dialog.locator('.as-table button').first().click()
  await dialog.locator('input').first().waitFor()
  await close()
  await hit('交付缺口')
  await dialog.locator('.as-head p').filter({ hasText: '项目验收参考清单' }).waitFor()
  await hit('测试复盘', dialog)
  await dialog.locator('.as-table').waitFor()
  await dialog.locator('.as-table button').first().click()
  await dialog.locator('.as').waitFor({ state: 'hidden' })
  await close()
  await hit('经验检索')
  await dialog.getByLabel('研判问题').fill('同业贷款差异')
  await hit('检索', dialog)
  await fit()
  await close()
  for (const [tool, selector] of [
    ['批量复测', '.rr-window[open]'],
    ['实施计划', '.sc-window[open]'],
    ['多项目概览', '[aria-label="筛选项目"]'],
    ['客户元数据', 'text=导入首份字典'],
    ['标准接口库', '.std-window[open]'],
    ['工程回执', '.pgr-root'],
    ['需求访谈', '.mt-work'],
    ['质量规则', '.rb-desk'],
    ['差异调查', '.dt-desk'],
    ['补录台账', '.lg-desk'],
    ['访谈协同', '.iv-desk'],
    ['智能对源', '.sd-intro'],
    ['源表联调', '.ex-root'],
    ['跨表勾稽', 'text=按机构和币种核对多套报表'],
    ['交付批次', '.bc .rp-title'],
    ['归因复盘', '.dx'],
    ['问题台账', 'text=导入历史问题'],
    ['公司知识库', '.rp-library'],
    ['产品需求池', '.pd'],
    ['要求追踪', '.tr-main'],
    ['单表批量测试', '.qa-panel'],
    ['合规校验', '.qa-panel'],
    ['交接清单', '.ds-stage'],
    ['IT-Mapping', 'text=字段设计'],
    ['发布记录', '.rl-desk'],
  ]) {
    await go('工作台')
    await hit('实施工具')
    if (tool === '批量复测') {
      await fit()
      await shot('advisor-tools')
    }
    console.log('Opening ' + tool)
    await dialog
      .locator('.as-action')
      .filter({ has: p.getByText(tool, { exact: true }) })
      .first()
      .click()
    await p.locator(selector).filter({ visible: true }).first().waitFor()
    if (await dialog.count()) await close()
  }
  await go('工作台')
  await send('帮我批量复测')
  await dialog.locator('.as-action').first().click()
  await p.locator('.rr-window[open]').waitFor()
  await close()
  await go('工作台')
  await p.locator('.prompt textarea').fill('生成项目周报')
  await hit('发送任务')
  await dialog.waitFor()
  assert.equal(await dialog.locator('.as').count(), 0)
})
