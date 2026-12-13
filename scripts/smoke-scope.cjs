const scenario = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
scenario('scope', async ({ p, go, hit, text, dialog, fit, shot, assert, button, close, check }) => {
  await p.locator('.project-switch').click()
  await hit('新建项目')
  await p.getByPlaceholder('输入银行与项目名称').fill('秋季报表实施项目')
  await hit('创建项目')
  await p.locator('.project-switch').filter({ hasText: '秋季报表实施项目' }).waitFor()
  await p.evaluate(async () => {
    const project = localStorage.getItem('project')
    const send = async (endpoint, op, values) => {
      const res = await fetch('/api/' + endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project, op, actor: '测试专员', ...values }),
      })
      const v = await res.json()
      if (!res.ok) throw Error(v.error)
      return v
    }
    const file = async (name, body) => {
      const res = await fetch('/api/batches/upload?' + new URLSearchParams({ project, name }), {
        method: 'POST',
        headers: { 'Content-Type': 'application/octet-stream' },
        body,
      })
      const v = await res.json()
      if (!res.ok) throw Error(v.error)
      return { id: v.id }
    }
    const source = await file('本期合成.csv', 'id,amt\n01,26500\n02,320\n')
    const right = await file('历史合成.csv', 'id,amt\n02,320.00\n01,26500.0\n')
    const pair = (v) => ({ left: v, right: v })
    const pending = []
    for (const name of ['R01 资产负债口径', 'R02 贷款余额汇总']) {
      const { id } = await send('batches', 'submit', {
        config: {
          left: source,
          right,
          name,
          date: '2026-11-30',
          mode: 'detail',
          scheme: '历史报送',
          keys: [pair('id')],
          units: pair('元'),
          value: pair('amt'),
        },
      })
      pending.push(['batches', id])
    }
    const plan = {
      name: 'L01 贷款明细',
      keys: ['id'],
      kind: 'test',
      rules: [{ id: 'K1', field: 'amt', check: 'money', arg: '', message: '确认余额' }],
    }
    const { digest } = await send('quality', 'check', { source, plan })
    pending.push(['quality', (await send('quality', 'submit', { source, plan, digest, confirmed: true })).id])
    for (const [endpoint, id] of pending) {
      for (let i = 0; i < 100; i++) {
        const r = await send(endpoint, 'detail', { id })
        if (r.state === 'ready') break
        if (r.state === 'failed') throw Error(r.step)
        await new Promise((ok) => setTimeout(ok, 40))
      }
      if (endpoint === 'batches')
        await send(endpoint, 'review', {
          id,
          confirmed: true,
          actor: '批次复核员',
          note: '测试组已核对数据口径',
          versions: {},
        })
    }
  })
  const xlsx = execFileSync('python3', [
    '-c',
    String.raw`
from server import scope_plan as sp,mapping_excel
import sys
def line(key,name,unit,owner,steps,idx):
 return dict(code=key,title=name,owner=owner,unit=unit,regime="统计报表" if key.startswith("R") else "明细报送",due=f"2026-12-{idx+3:02d}",stages=steps,note="按本期分工清单，其他环节由另组验收" if len(steps)!=10 else "")
rows=[
 line("R01","资产负债口径","全行","陈青",["batch"],1),
 line("R02","贷款余额汇总","全行","林静",["batch"],2),
 line("L01","贷款明细","华东","林静",["test","batch","rulebook"],5),
 line("L02","合同要素","华北","陈青",list(sp.STAGES),8),
 line("L03","客户信息","华北","林静",list(sp.STAGES)[:-1],11),
 line("L04","账户明细","华东","李明",list(sp.STAGES),14),
 line("R03","存款分项","全行","李明",list(sp.STAGES),18)]
sys.stdout.buffer.write(mapping_excel.write_workbook([sp.sheet(rows)]))
`,
  ])
  await go('项目交付')
  await hit('报表范围')
  const desk = p.locator('.sr-desk')
  const pick = async (s) => hit(s, desk)
  const jump = async (date) => {
    await desk.getByLabel('报告日', { exact: true }).fill(date)
    await pick('前往该期')
    await text('建立 ' + date + ' 的报表范围')
  }
  await jump('2026-11-30')
  await pick('建立范围清单')
  await text('计划完成日', dialog)
  await fit()
  await shot('scope-new')
  await hit('导入清单', dialog)
  await dialog
    .getByLabel('导入报表范围文件')
    .setInputFiles({
      buffer: xlsx,
      name: '实施范围.xlsx',
      mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    })
  await text('版本差异 · 7')
  await dialog.getByLabel('清单来源和调整依据').fill('项目启动会确认范围 V1')
  await check()
  await fit()
  await shot('scope-preview')
  await hit('发布范围 V1', dialog)
  await pick('缺口研判')
  await text('建议关联 · 2 个环节', dialog)
  await fit()
  await shot('scope-advice')
  await hit('全选建议', dialog)
  await dialog.getByLabel('已逐项确认匹配建议', { exact: false }).check()
  await hit('确认采纳 2 项', dialog)
  await button('R01 全行 历史比对 已关联', desk).waitFor()
  const mark = async () => {
    for (const code of ['R01', 'R02']) await desk.getByLabel('勾选 ' + code + ' 全行').check()
  }
  const review = async (action) => {
    await pick(action)
    await dialog.getByPlaceholder('写明核实依据、结论或待整改事项').fill('按验收计划核对报表证据')
    if (action === '核验通过') await dialog.getByLabel('独立复核人').fill('复核乙')
    await check()
    await fit()
    await hit(action, dialog)
    await dialog.waitFor({ state: 'hidden' })
  }
  await mark()
  await review('提交核验')
  await mark()
  await review('核验通过')
  await pick('L01 华东 数据测试 缺证据')
  await dialog.getByLabel('选择依据 L01 贷款明细').check()
  await dialog.getByPlaceholder('适用依据、报告期凭证或解除原因').fill('对照本期材料确认报告日')
  await dialog.getByLabel('已核实选中依据', { exact: false }).check()
  await fit()
  await shot('scope-link')
  await hit('保存关联', dialog)
  await button('L01 华东 数据测试 已说明', desk).waitFor()
  await fit()
  await p.locator('.toast').waitFor({ state: 'hidden' })
  assert(
    await desk
      .locator('.sr-grid th button,.sr-grid .sr-end')
      .evaluateAll((buttons) =>
        buttons.every(
          (b) =>
            b.scrollWidth <= b.clientWidth + 1 &&
            b.parentElement.scrollWidth <= b.parentElement.clientWidth + 1,
        ),
      ),
  )
  await shot('scope')
  assert.equal(await desk.locator('.sr-grid .sr-tag.good').count(), 2)
  const wait = p.waitForEvent('download')
  await pick('导出进度')
  const file = await wait
  assert.match(file.suggestedFilename(), /2026-11-30/)
  await pick('清单 V1')
  await hit('查看变更')
  await text('版本差异 · 7', dialog)
  await close()
  await jump('2026-12-31')
  await pick('建立范围清单')
  await hit('复用往期', dialog)
  await hit('检查复用范围', dialog)
  await text('版本差异 · 7', dialog)
  await dialog.getByLabel('清单来源和调整依据').fill('复制往期后核实职责')
  await check()
  await hit('发布范围 V1', dialog)
  await button('R01 全行 历史比对 缺证据', desk).waitFor()
  assert.equal(await desk.locator('.sr-grid .sr-tag.good').count(), 0)
  await go('工作台')
  await p.locator('.prompt textarea').fill('哪些表没做')
  await hit('发送任务')
  await dialog.locator('.as-head p').filter({ hasText: '最新报告日 2026-12-31' }).waitFor()
  await hit('归档简报', dialog)
  await text('内部简报 Word', dialog)
  await fit()
  await shot('scope-brief')
  await dialog.locator('.as-table button').first().click()
  await text('核验记录', dialog)
  assert.equal(await desk.getByLabel('报告日', { exact: true }).inputValue(), '2026-12-31')
  await hit('返回清单', dialog)
})
