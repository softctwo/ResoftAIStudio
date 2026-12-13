/** Open the role pack on a disposable HTTP service, answer two scenes, then stop the pack. */
const run = require('./scenario.cjs')
const { readFileSync } = require('node:fs')
const { execFileSync } = require('node:child_process')

run('dispatch', async ({ p, dialog, go, hit, button, text, shot, close, fit, assert, server }) => {
  async function api(op, args = {}) {
    const resp = await p.request.post(server.url + '/api/meetings', {
      data: { op, actor: '项目甲', project: 'huadong', ...args },
    })
    assert.equal(resp.status(), 200)
    return resp.json()
  }
  const sample = await api('sample')
  for (const [title, name] of [
    ['对公贷款 · 人民币', 'T_LOAN_CNY'],
    ['个人贷款 · 非信用卡', 'T_LOAN_RETAIL'],
    ['委托贷款 · 独立台账', 'T_LOAN_TRUST'],
  ]) {
    const input = { ...sample, title, table: { ...sample.table, table: name }, text: '' }
    const { packet } = await api('briefCompose', { input })
    await api('briefSave', { input, tag: packet.tag })
  }
  const take = (name) => hit(name, dialog)
  const download = async (name) => {
    const finished = p.waitForEvent('download')
    await take(name)
    const d = await finished
    return readFileSync(await d.path())
  }
  await go('需求访谈')
  await hit('分岗发放')
  await take('选择可发 3 场')
  await dialog.getByLabel('分发批次名称').fill('信贷主题 · 第 1 轮业务访谈')
  await dialog.getByLabel('回收负责人').fill('项目负责人')
  await fit()
  await shot('dispatch-pool')
  await take('预检发放范围')
  await text('3 场 · 36 题', dialog)
  await fit()
  await dialog.locator('.modal-footer input[type=checkbox]').check()
  await take('冻结分发批次')
  await text('全部岗位 ZIP', dialog)
  const zip = await download('全部岗位 ZIP')
  assert.equal(zip.subarray(0, 2).toString(), 'PK')
  const file = await download('下载业务负责人表')
  const buffer = execFileSync(
    process.env.PYTHON || 'python3',
    [
      '-c',
      [
        'import sys',
        'from server import test_brief_dispatch as d, mapping_excel',
        'v=d.opened(sys.stdin.buffer.read())',
        'd.fill(v,"S001-Q001",d.kit.reply("按借据号逐笔核对"))',
        'd.fill(v,"S002-Q001",d.kit.reply("外包台账是否包含待核实",status="需补证"))',
        'd.fill(v,"S003-Q001",d.kit.reply("机构与贷款号构成唯一标识"))',
        'sys.stdout.buffer.write(mapping_excel.write_workbook(v))',
      ].join('\n'),
    ],
    { input: file },
  )
  await take('进入答复回收')
  await dialog
    .getByLabel('上传多份访谈答复')
    .setInputFiles({
      buffer,
      name: '分岗.xlsx',
      mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    })
  await take('勾选筛选内新增已答复 2 项')
  const item = dialog.locator('.bret-group').filter({ hasText: '外包台账是否包含待核实' })
  await item.locator('input[type=checkbox]').check()
  await dialog.locator('.bret-ack input').check()
  await take('采纳 3 项')
  await text('已采纳 3 项 · 3 份提纲已更新', dialog)
  await close()
  await hit('分岗发放')
  await take('分发记录')
  await take('查看进度')
  await text('R1 → R2', dialog)
  assert.equal(await dialog.locator('tbody tr').count(), 3)
  await fit()
  await shot('dispatch-tracking')
  await dialog.getByLabel('跟进范围').selectOption('need')
  assert.equal(await dialog.locator('tbody tr').count(), 1)
  await dialog.getByLabel('查看岗位').selectOption('业务负责人')
  await take('按岗位补访')
  assert.equal(await dialog.getByLabel('补访题目').inputValue(), 'need')
  await take('预检补访范围')
  await text('1 场 · 1 题', dialog)
  await dialog.locator('.modal-footer input[type=checkbox]').check()
  await take('冻结分发批次')
  await dialog.getByText(/补访自 #/).waitFor()
  assert.equal(await dialog.locator('tbody tr').count(), 1)
  const again = await download('下载业务负责人表')
  assert(again.length > 500)
  await take('停止发放')
  await dialog.getByLabel('停发原因').fill('主题调整，分支重访')
  await take('确认停发')
  await dialog.getByText(/已停发 · /).waitFor()
  assert(!(await button('全部岗位 ZIP', dialog).isVisible()))
  const history = await api('briefDispatches')
  assert.equal(history.items[0].stopped, 1)
  assert.equal(history.items[1].stopped, 0)
})
