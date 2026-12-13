const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
run('delta', async ({ p, go, hit, button, dialog, text, shot, fit, assert, server, close }) => {
  const desk = p.locator('main .dt-desk').first()
  const choose = async (name) => hit(name, desk)
  const label = (s) => desk.getByLabel(s).first()
  await go('差异调查')
  await text('先对照本次结果与历史基准')
  await fit()
  await choose('进入交付批次')
  await hit('运行合成演练')
  await text('演练复测 V2')
  await hit('调查这笔差异')
  await text('核实原因')
  await fit()
  await desk.getByText('查看两侧原始记录', { exact: false }).first().click()
  await text('重新复算')
  await choose('打开原批次')
  await text('演练复测 V2')
  await go('差异调查')
  await text('核实原因')
  await choose('上一步')
  await label('差异现象').selectOption({ label: '疑似单位偏差' })
  await label('选中本页未调查项').check()
  await text('已选 3/300 项')
  await shot('delta-pick')
  await fit()
  p.once('dialog', (d) => d.accept())
  await choose('研判差异')
  await text('核实原因')
  const pending = p.waitForEvent('download')
  await choose('核实表')
  const xlsx = await pending
  const returned = execFileSync('python3', [
    '-c',
    [
      'from server import mapping_excel as m',
      'from pathlib import Path',
      'import base64,sys',
      't=m.read_workbook("核实表.xlsx",base64.b64encode(Path(sys.argv[1]).read_bytes()).decode())["sheets"]',
      'assert len(t[0]["rows"])==4',
      'for i,r in enumerate(t[0]["rows"][1:]):r[7]=r[5];r[11]="核实底稿-A"+str(i)',
      'sys.stdout.buffer.write(m.write_workbook(t))',
    ].join('\n'),
    await xlsx.path(),
  ])
  await label('导入逐笔核实表').setInputFiles({
    name: '回填核实表.xlsx',
    mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    buffer: returned,
  })
  await text('采用 6 处变更', dialog)
  await fit()
  await hit('采用 6 处变更', dialog)
  await choose('复算全部')
  await text('差额已分解')
  await text('先查本次加工')
  await shot('delta-math')
  await fit()
  await choose('核实原因')
  await label('系统加工逻辑').check()
  await label('责任人或岗位').fill('实施一组')
  await label('计划完成日期').fill('2027-01-31')
  await label('核实结论与影响').fill('三笔合成贷款余额在加载时重复换算。')
  await choose('研判与找先例')
  await text('本项目已验证先例')
  await shot('delta-guide')
  await choose('引用处置建议')
  await label('复测条件').fill('对相同业务键核实，金额与独立复算相符，重跑原规则。')
  for (const kind of ['加工依据', '独立复算']) {
    await choose('＋ ' + kind)
    await label(kind + '定位').fill('演练回执-' + kind)
  }
  await fit()
  await choose('保存调查草稿')
  await text('已保存 R1')
  await choose('预检处置')
  await text('确认提交')
  await desk.locator('input[type=checkbox]').first().check()
  await choose('确认提交')
  await text('通过复核')
  await choose('通过复核')
  await label('处理意见').fill('比对输入和复算说明一致，按核定方案重跑。')
  await desk.locator('input[type=checkbox]').first().check()
  await choose('确认通过复核')
  await text('验证处置')
  await choose('验证处置')
  assert(await button('确认验证处置', desk).isDisabled())
  await choose('打开原批次')
  await hit('演练复测 V2')
  await hit('演练复测 V3')
  await text('100.00%')
  await go('差异调查')
  await text('查看复测')
  await desk.getByText('未再检出 3', { exact: false }).first().waitFor()
  if (!(await button('确认验证处置', desk).count())) await choose('验证处置')
  await label('处理意见').fill('已逐项核实业务键、币种、金额和独立复算一致。')
  await desk.locator('input[type=checkbox]').first().check()
  await choose('确认验证处置')
  await text('已验证', desk)
  await fit()
  for (const [name, ext] of [
    ['调查底稿', '.xlsx'],
    ['调查说明', '.docx'],
  ]) {
    const download = p.waitForEvent('download')
    await choose(name)
    assert((await download).suggestedFilename().endsWith(ext))
  }
  await label('调查版本').selectOption('1')
  await text('正在查看调查历史版本。工单进度和可用复测信息按当前状态显示。')
  await choose('打开问题')
  await dialog.waitFor()
  await close()
  const api = server.url.replace(/\/$/, '') + '/api/batches'
  async function input(d) {
    const content = [
      'ID,金额',
      ...Array.from({ length: 45 }, (_, i) =>
        ['C' + String(i).padStart(4, '0'), i * (d + 1) + 1 + d].join(','),
      ),
    ].join('\n')
    const res = await p.request.post(api + '/upload?project=huadong&name=items' + d + '.csv', {
      data: Buffer.from(content),
      headers: { 'Content-Type': 'application/octet-stream' },
    })
    const file = await res.json()
    assert(res.ok(), file.error)
    return { id: file.id }
  }
  const batch = async (op, body) => {
    const res = await p.request.post(api, { data: { op, actor: '演练', project: 'huadong', ...body } })
    const msg = await res.json()
    assert(res.ok(), msg.error)
    return msg
  }
  const pair = (x) => ({ left: x, right: x })
  const created = await batch('submit', {
    config: {
      name: '跨页调查',
      mode: 'detail',
      scheme: '历史报送',
      date: '2026-11-30',
      units: pair('元'),
      keys: [pair('ID')],
      value: pair('金额'),
      left: await input(1),
      right: await input(0),
    },
  })
  let task
  for (let i = 0; i < 120; i++) {
    task = await batch('detail', { id: created.id })
    if (task.state === 'ready') break
    await p.waitForTimeout(50)
  }
  assert.equal(task.state, 'ready', task.step)
  await go('差异调查')
  await choose('刷新调查')
  await choose('新建调查')
  await label('含差异或移除项的批次').selectOption(created.id)
  await label('选中本页未调查项').check()
  await text('已选 25/300 项')
  await choose('下一页')
  await text('C0000', desk)
  await label('选中本页未调查项').check()
  await text('已选 45/300 项')
  await choose('研判差异')
  await text('核实原因')
  await fit()
})
