const run = require('./scenario.cjs')
run('extract-groups', async (ctx) => {
  const { p, server, go, hit, dialog, text, button, check, shot, fit, assert } = ctx
  const take = (name) => hit(name, dialog)
  await p.locator('.project-switch').click()
  await hit('新建项目')
  await p.getByPlaceholder('输入银行与项目名称').fill('多场景联调 · 分产品余额')
  await hit('创建项目')
  await p.locator('.project-switch').filter({ hasText: '多场景联调 · 分产品余额' }).waitFor()
  const project = await p.evaluate(() => localStorage.getItem('project'))
  async function api(path, body) {
    const r = await p.request.post(server.url + '/api/' + path, {
      data: { project, actor: '实施甲', ...body },
    })
    const d = await r.json()
    assert.equal(r.status(), 200, d.error)
    return d
  }
  const book = await api('mapping/sample', {})
  const scenes = book.sheets[2].rows
  const links = book.sheets[3].rows
  const template = links.filter((x) => x[0] === 'S03')
  scenes[3][2] = '自营贷款'
  scenes[3][3] = "biz_date=:day8 AND record_type='A'"
  for (let i = 4; i <= 12; i++) {
    const key = 'S' + String(i).padStart(2, '0')
    scenes.push([
      key,
      'T02',
      i === 4 ? '代理贷款' : '分部' + i,
      "biz_date=:day8 AND record_type='" + (i === 4 ? 'B' : 'C') + "'",
      '财务组',
    ])
    links.push(...template.map((x) => [key, ...x.slice(1)]))
  }
  await api('mapping/save', { book, base: 0, note: '两个分支使用同一份原始总账' })
  await go('ETL 开发')
  await hit('源表联调')
  await p.getByLabel('联调报送日').fill('2026-11-30')
  const head = '账号,branch_no,gl_item,ccy,balance_fen,biz_date,record_type\n'
  async function bind(rows, num) {
    await take('合并来源 · ' + num + ' 场')
    await text('批量绑定源表', dialog)
    await dialog.getByText(/本表只需绑定一次/).waitFor()
    await dialog
      .getByLabel('上传T_LEDGER材料')
      .setInputFiles({
        name: '核心总账.csv',
        mimeType: 'text/csv',
        buffer: Buffer.from(
          num === 2
            ? head.replace('branch_no', 'branch no,branch-no') + rows.replaceAll(',001,', ',001,002,')
            : head + rows,
        ),
      })
    await dialog.locator('.bw-sample').waitFor()
    await dialog.getByLabel('T_LEDGER.acct_no').selectOption('账号')
    if (num === 2) {
      const branch = dialog.getByLabel('T_LEDGER.branch_no')
      assert.equal(await branch.inputValue(), '')
      await branch.selectOption('branch no')
    }
    await take('预检整组来源')
    await text('核实整组联调范围', dialog)
    await dialog.getByLabel('取数依据').fill('采集组已确认同一报送日，逐类筛选')
    const start = await button('按序执行 ' + num + ' 场', dialog)
    assert(await start.isDisabled())
    await check()
    return start
  }
  await hit('批量联调')
  const zip = p.waitForEvent('download')
  await take('下载贷款演练包')
  const lab = await zip
  assert.equal(lab.suggestedFilename(), 'RegPilot-Loan-Practice.zip')
  assert.equal(await lab.failure(), null)
  await dialog.getByLabel('显示待整改').check()
  assert(await dialog.getByLabel('选择场景 S02').isDisabled())
  await dialog.getByLabel('筛选批量联调场景').fill('贷款')
  await take('选入筛选结果 · 2 场')
  await fit()
  const start = await bind('0001,001,code,cny,12980,20261130,A\n0002,001,code,cny,abc,20261130,B\n', 2)
  await dialog.locator('.eg-binding summary').click()
  await text('acct_no ← 账号', dialog)
  await fit()
  await shot('extract-group-plan')
  await take('返回绑定')
  await take('预检整组来源')
  await dialog.getByLabel('取数依据').fill('现场核实自营和代理分开联调，日期相同')
  await check()
  await start.click()
  await text('联调组执行记录', dialog)
  await text('查看产出', dialog)
  await text('查看异常', dialog)
  await fit([1440, 1280, 1024, 800, 390, 320])
  await shot('extract-group-results')
  await take('全部联调组')
  await dialog.getByText('通过 1 / 2').first().waitFor()
  await take('查看联调组')
  await take('查看异常')
  await text('1 项异常，已拦截输出')
  await fit()
  const list = await api('extract', { op: 'groupList' })
  assert.equal(list.length, 1)
  assert.equal(list[0].blocked, 1)
  assert.equal(list[0].ready, 1)

  // Stop an independent queue, long enough to exercise real cancellation under load.
  await p.reload()
  await go('ETL 开发')
  await hit('源表联调')
  await p.getByLabel('联调报送日').fill('2026-11-30')
  await hit('批量联调')
  await dialog.getByLabel('筛选批量联调场景').fill('分部')
  await take('选入筛选结果 · 8 场')
  const data = Array.from(
    { length: 35000 },
    (_, i) => String(i + 1).padStart(6, '0') + ',001,code,cny,121,20261130,C\n',
  ).join('')
  await (await bind(data, 8)).click()
  await take('停止未完成场景')
  await take('确认停止剩余场景')
  await text('已停止', dialog)
  await take('完成')
  const after = await api('extract', { op: 'groupList' })
  assert.equal(after.length, 2)
  assert.equal(after[0].active, 0)
  assert(after[0].ready < 8)
})
