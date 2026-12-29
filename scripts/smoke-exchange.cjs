/** Actual packet download from site A and reviewed reception at a separate site B. */
const run = require('./scenario.cjs')
const { mkdtempSync, readFileSync, rmSync } = require('node:fs')
const { join } = require('node:path')
const { tmpdir } = require('node:os')
const { startServer, stopServer } = require('./browser-harness.cjs')
const { enterWorkbench } = require('./enter-workbench.cjs')
run('exchange', async ({ p, go, hit, dialog, server, assert, shot, text, close, fit }) => {
  const data = mkdtempSync(join(tmpdir(), 'regpilot-site-b-'))
  const dest = await startServer(data)
  try {
    const entry = {
      project: 'huadong',
      op: 'publish',
      confirmed: true,
      kind: '解决方案',
      status: '已发布',
      area: '业务主键',
      title: '多来源借据主键去重',
      context: '同一机构导入多个分区后，部分记录存在重复。',
      solution: '按业务键和生效时点核查来源，优先保留有效版本。',
      acceptance: '同一借据在报告日只应命中一行。',
    }
    async function publish(body) {
      const r = await p.request.post(server.url + '/api/knowledge', { data: body })
      assert.equal(r.status(), 200)
      return (await r.json()).find((i) => i.title === body.title)
    }
    const first = await publish(entry)
    const rule = {
      ...entry,
      kind: '测试规则',
      title: '业务日期有效性',
      rules: 'id,field,check,arg,message\nR1,biz_date,date,,检查日期格式',
    }
    await publish(rule)
    async function download(two) {
      await p.goto(server.url)
      await enterWorkbench(p, '华东银行监管报送项目')
      await go('交付经验库')
      await hit('离线交换')
      await hit('导出知识包', dialog)
      await dialog.getByLabel('导出 ' + entry.title).check()
      if (two) await dialog.getByLabel('导出 ' + rule.title).check()
      await hit('预览选中 ' + (two ? 2 : 1) + ' 条', dialog)
      await text('仅有内容摘要', dialog)
      await fit()
      await dialog.locator('.qa-consent input').check()
      const saved = p.waitForEvent('download')
      await hit('下载知识包', dialog)
      const file = await saved
      assert.match(file.suggestedFilename(), /RegPilot-Library.*\.json/)
      const buffer = readFileSync(await file.path())
      assert.ok(!buffer.toString().includes(first.id))
      assert.ok(!buffer.toString().includes('huadong'))
      await text('已导出', dialog)
      await hit('完成', dialog)
      return { name: file.suggestedFilename(), mimeType: 'application/json', buffer }
    }
    async function inspect(blob) {
      await p.goto(dest.url)
      await enterWorkbench(p, '华东银行监管报送项目')
      await go('交付经验库')
      await hit('离线交换')
      await dialog.getByLabel('选择知识包文件').setInputFiles(blob)
      await text('仅有内容摘要', dialog)
    }
    const old = await download(true)
    await inspect(old)
    await text('可新增', dialog)
    await hit('全选可接收项', dialog)
    await fit()
    await shot('exchange')
    await dialog.locator('.qa-consent input').check()
    await hit('确认接收 2 条', dialog)
    await text('已接收 2 条，现可在交付经验库查看。', dialog)
    await fit()
    await hit('完成', dialog)
    await text(entry.title)
    await inspect(old)
    await text('已收录', dialog)
    assert.equal(await dialog.getByRole('button', { name: '确认接收 0 条' }).isEnabled(), false)
    await close()
    await publish({
      ...entry,
      id: first.id,
      version: first.version,
      solution: '先按来源过滤无效版本，再按主键和币种分组，分别核对报告日。',
    })
    const updated = await download(false)
    await inspect(updated)
    await text('可更新', dialog)
    await text('本地 V1', dialog)
    await dialog.locator('.lx-changed').first().waitFor()
    await shot('exchange-diff')
    await fit()
    await dialog.getByLabel('选择 ' + entry.title).check()
    await dialog.locator('.qa-consent input').check()
    await hit('确认接收 1 条', dialog)
    await text('已接收 1 条，现可在交付经验库查看。', dialog)
    await fit()
    await close()
    const list = await p.request.post(dest.url + '/api/knowledge', {
      data: { project: 'huadong', op: 'list' },
    })
    const local = (await list.json()).find((r) => r.title === entry.title)
    assert.equal(local.version, 2)
    assert.notEqual(local.id, first.id)
  } finally {
    await stopServer(dest)
    rmSync(data, { recursive: true, force: true })
  }
})
