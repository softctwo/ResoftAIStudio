const { execFileSync } = require('node:child_process')
const run = require('./scenario.cjs')
run('dossier', async ({ p, hit, text, go, dialog, fit, shot, check, assert }) => {
  await p.locator('.project-switch').click()
  await hit('新建项目')
  await p.getByPlaceholder('输入银行与项目名称').fill('合成交付一期')
  await hit('创建项目')
  await p.locator('.project-switch').filter({ hasText: '合成交付一期' }).waitFor()
  await p.evaluate(async () => {
    const project = localStorage.getItem('project')
    const req = async (data) => {
      const res = await fetch('/api/quality', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project, actor: '测试组', ...data }),
      })
      const v = await res.json()
      if (!res.ok) throw Error(v.error)
      return v
    }
    const material = await fetch(
      '/api/batches/upload?' + new URLSearchParams({ project, name: '信贷.csv' }),
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/octet-stream' },
        body: 'id,amt\nAC1,234\nAC2,0.21\n',
      },
    )
    const { id } = await material.json()
    const ids = []
    for (const [name, kind] of [
      ['贷款余额金额精度', 'test'],
      ['报送金额格式检查', 'compliance'],
    ]) {
      const opt = {
        plan: {
          name,
          kind,
          keys: ['id'],
          rules: [{ id: 'A01', field: 'amt', check: 'money', arg: '', message: '核对金额' }],
        },
        source: { id },
      }
      const { digest } = await req({ op: 'check', ...opt })
      ids.push((await req({ op: 'submit', digest, confirmed: true, ...opt })).id)
    }
    for (const id of ids) {
      for (let n = 0; n < 50; n++) {
        const r = await req({ op: 'detail', id })
        if (r.state === 'ready') break
        if (r.state === 'failed') throw Error(r.step)
        await new Promise((ok) => setTimeout(ok, 40))
      }
    }
  })
  await go('项目交付')
  await text('贷款余额金额精度')
  await hit('智能整理')
  await hit('使用建议范围')
  await text('已选 2 份')
  await shot('dossier')
  await fit()
  await hit('编制交接单')
  await dialog.getByLabel('交接主题').fill('一期回归成果')
  await dialog.getByLabel('用途').selectOption('client')
  await dialog.getByLabel('客户可见说明').fill('已核对报送范围和统计区间。')
  await hit('预检交接')
  await dialog.locator('.ds-public').waitFor()
  await shot('dossier-preview')
  await fit()
  await check()
  await hit('提交复核')
  await text('交接单 #1 · 待复核')
  await hit('退回修改')
  await dialog.getByLabel('操作意见').fill('补充交接事项')
  await hit('退回修改')
  await text('交接单 #1 · 已退回')
  await hit('按现版重编')
  await hit('编制交接单')
  await dialog.getByLabel('内部交接说明').fill('经测试组复核，范围已确认')
  await hit('预检交接')
  await dialog.locator('.ds-public').waitFor()
  await check()
  await hit('提交复核')
  await text('交接单 #2 · 待复核')
  await hit('完成', dialog)
  await p.keyboard.press('Control+k')
  await dialog.getByLabel('搜索项目', { exact: true }).fill('一期回归成果')
  await dialog.locator('.wl-dossier').first().click()
  await text('交接单 #2 · 待复核')
  await hit('确认复核', dialog)
  await dialog.getByLabel('操作意见').fill('已复查材料、版本与说明')
  await check()
  await hit('确认复核', dialog)
  await text('交接单 #2 · 已复核')
  await fit()
  await shot('dossier-approved')
  for (const scope of ['客户摘要', '内部底稿']) {
    const name = '下载' + scope
    await hit(name, dialog)
    await check()
    const got = p.waitForEvent('download')
    await hit(name, dialog)
    const download = await got
    assert.match(download.suggestedFilename(), /Handover/)
    const result = execFileSync('python3', ['scripts/verify-delivery.py', await download.path()]).toString()
    assert(result.includes(scope))
    await dialog.locator('.ds-operation').waitFor({ state: 'hidden' })
    await text('交接单 #2 · 已复核')
  }
  await hit('登记客户回执', dialog)
  await dialog.getByLabel('回执结论').selectOption('附条件签收')
  await dialog.getByLabel('回执编号或档案索引').fill('QD-01')
  await dialog.getByLabel('回执意见').fill('补充联调覆盖情况')
  await dialog.getByLabel('接收部门').fill('数据部')
  await dialog.getByLabel('整改责任人').fill('数据组')
  await dialog.getByLabel('计划完成日').fill('2099-12-20')
  await dialog.locator('summary').click()
  await dialog
    .getByLabel('计算原件指纹')
    .setInputFiles({ name: 'receipt.txt', mimeType: 'text/plain', buffer: Buffer.from('Test file') })
  await p.waitForFunction(() => document.querySelector('input[aria-label="文件指纹"]')?.value.length === 64)
  await fit()
  await check()
  await hit('登记并生成问题单', dialog)
  await text('查看整改问题', dialog)
  await shot('dossier-receipt')
  await hit('完成', dialog)
  await text('一期回归成果')
})
