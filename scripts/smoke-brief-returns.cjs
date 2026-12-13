/** Real XLSX across the HTTP boundary, two briefs, contradictory sources, audit after reload. */
const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
run('brief-returns', async ({ p, dialog, go, hit, button, text, shot, close, fit, assert, server }) => {
  async function api(op, args = {}, raw = false) {
    const resp = await p.request.post(server.url + '/api/meetings', {
      data: { op, project: 'huadong', actor: '项目甲', ...args },
    })
    assert.equal(resp.status(), 200)
    return raw ? resp.body() : resp.json()
  }
  const sample = await api('sample')
  async function create(title) {
    const input = { ...sample, title, text: '' }
    const { packet } = await api('briefCompose', { input })
    const { record } = await api('briefSave', { input, tag: packet.tag })
    return api('briefForm', { id: record.id, digest: record.digest, role: '业务负责人' }, true)
  }
  const corp = await create('华东 · 公司贷款')
  const retail = await create('华东 · 零售贷款')
  function write(source, name, rows) {
    const buffer = execFileSync(
      process.env.PYTHON || 'python3',
      [
        '-c',
        `
import sys,json,base64
from server import mapping_excel,test_briefings as helper
raw=mapping_excel.read_workbook("test.xlsx",base64.b64encode(sys.stdin.buffer.read()).decode())['sheets']
for k,v in json.loads(sys.argv[1]).items():
    helper.fill(raw,k,helper.reply(v[0],author=v[1],basis=v[2],status=v[3] if len(v)>3 else "已答复"))
sys.stdout.buffer.write(mapping_excel.write_workbook(raw))
`,
        JSON.stringify(rows),
      ],
      { input: source },
    )
    return { name, mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', buffer }
  }
  const a = write(corp, '公司组.xlsx', {
    Q001: ['按合同号逐笔核实', '业务甲', '会议底稿-02'],
    Q002: ['自营贷款，排除委托', '业务甲', '会议底稿-02'],
  })
  const b = write(corp, '系统组.xlsx', { Q001: ['按机构与借据号唯一', '数据乙', '系统主键-03'] })
  const c = write(retail, '零售组.xlsx', {
    Q001: ['按客户和借据逐笔核实', '业务丙', '零售证据-04'],
    Q002: ['代理业务尚待补证', '业务丙', '零售证据-04', '需补证'],
  })
  const bad = { ...b, name: '错版.xlsx', buffer: Buffer.from('not a workbook') }
  const take = (name) => hit(name, dialog)
  const upload = (files) => dialog.getByLabel('上传多份访谈答复').setInputFiles(files)
  await go('需求访谈')
  await hit('答复回收')
  await upload([a, b, c, { ...a, name: '又一份.xlsx' }, bad])
  await text('多方冲突', dialog)
  await text('重复 1 · 未通过 1', dialog)
  await fit()
  await take('勾选筛选内新增已答复 2 项')
  await dialog.locator('.bret-files summary').first().click()
  const conflict = dialog.locator('.bret-group').filter({ hasText: '多方冲突' })
  const choose = conflict.locator('input[type=checkbox]')
  assert.equal(await choose.count(), 2)
  await choose.nth(0).check()
  await choose.nth(1).check()
  assert(!(await choose.nth(0).isChecked()))
  assert(await button('采纳 3 项', dialog).isDisabled())
  await dialog.getByLabel('取舍依据 Q001').fill('业务会签单 015，按机构与借据号核验唯一')
  await dialog.locator('.bret-ack input').check()
  assert(await button('采纳 3 项', dialog).isDisabled())
  await dialog.locator('.mt-check.bret-warn input').check()
  await dialog.locator('.bret-ack input').check()
  await fit()
  await shot('brief-claims')
  await take('采纳 3 项')
  await text('已采纳 3 项 · 2 份提纲已更新', dialog)
  await fit()
  await shot('brief-receipt')
  const history = await api('briefReceipts')
  assert.equal(history.items[0].disputed, 1)
  assert.equal(history.items[0].files, 5)
  const log = await api('briefReceipt', { id: history.items[0].id })
  assert(!JSON.stringify(log).includes('按合同号逐笔核实'))
  await take('继续回收')
  await upload([c])
  await text('与存档相同', dialog)
  await dialog.locator('.bret-group').filter({ hasText: '代理业务尚待补证' }).waitFor()
  assert(await button('采纳 0 项', dialog).isDisabled())
  await close()
  await p.reload()
  await text('项目总览')
  await go('需求访谈')
  await hit('答复回收')
  await take('回收记录')
  await dialog.locator('.bret-ledger button').first().click()
  await text('已采纳 3 项 · 2 份提纲已更新', dialog)
  await dialog.locator('.bret-ledger button').filter({ hasText: '公司贷款' }).click()
  await text('记录粒度', dialog.locator('.bf-ask'))
  await dialog.getByRole('button', { name: /Q001/ }).first().click()
  await p.waitForFunction(() =>
    Array.from(document.querySelectorAll('dialog[open] textarea')).some(
      (v) => v.value === '按机构与借据号唯一',
    ),
  )
})
