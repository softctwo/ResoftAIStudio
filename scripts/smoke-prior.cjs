const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
const example = String.raw`
import json,csv,io,base64
from server.test_prior import book,dictionary
out=io.StringIO()
w=csv.writer(out)
w.writerow(['table','field','type','name','nullable','pk','label'])
w.writerows(dictionary())
print(json.dumps([book('资金旧系统'),book(),base64.b64encode(out.getvalue().encode()).decode()]))
`

run('prior', async ({ p, server, button, hit, text, dialog, go, check, fit, shot, assert, close }) => {
  const [old, fresh, fields] = JSON.parse(
    execFileSync(process.platform === 'win32' ? 'python' : 'python3', ['-c', example], { encoding: 'utf8' }),
  )
  const one = (await p.evaluate(() => localStorage.getItem('project'))) || 'huadong'
  async function call(project, path, values) {
    const res = await p.request.post(server.url + '/api/' + path, {
      data: { actor: '实施经办', project, ...values },
    })
    if (!res.ok()) throw Error(path + ' ' + (await res.text()))
    return res.json()
  }
  const two = (await call(one, 'projects', { name: '资金业务接收项目' })).id
  for (const [project, system, book] of [
    [one, '资金旧系统', old],
    [two, '资金交易', fresh],
  ]) {
    await call(project, 'mapping/save', { book, base: 0, note: '合成持仓工作簿' })
    const r = await p.request.post(
      server.url + '/api/batches/upload?' + new URLSearchParams({ project, name: '合成字典.csv' }),
      { headers: { 'Content-Type': 'application/octet-stream' }, data: Buffer.from(fields, 'base64') },
    )
    const options = {
      source: { id: (await r.json()).id },
      system,
      confirmed: true,
      columns: {
        table: 'table',
        field: 'field',
        type: 'type',
        name: 'name',
        nullable: 'nullable',
        key: 'pk',
        tableName: 'label',
      },
    }
    const v = await call(project, 'customer', { ...options, op: 'preview' })
    await call(project, 'customer', { ...options, op: 'save', parent: v.parent, token: v.token })
  }
  const desk = p.locator('.pa')
  const fill = (name, val) => dialog.getByLabel(name).fill(val)
  const action = (name) => hit(name, dialog)
  const tags = async (version) => {
    await fill('上游产品代号', 'COMSTAR')
    await fill('适用版本', version)
    await fill('业务场景代号', 'BOND')
  }
  const file = (content = 'approved synthetic exercise') =>
    dialog
      .locator('input[type=file]')
      .setInputFiles({ name: 'exercise.txt', mimeType: 'text/plain', buffer: Buffer.from(content) })
  async function enter() {
    await go('ETL 开发')
    await hit('业务分析', p.locator('.mp-tabs'))
    await text('4 个目标字段', desk)
  }
  await enter()
  await hit('本项目验收参考', desk)
  await action('提报已验收取法')
  await tags('LAB-1')
  await dialog.getByLabel('已验收场景').selectOption('B')
  await dialog.getByLabel('验收时字典').selectOption({ index: 1 })
  await fill('验收日期', '2020-12-01')
  await fill('内部档案索引', '档案 A01 第三页')
  await file()
  await action('预览可复用取法')
  await fill('实际操作人', '登记员')
  await fill('内部授权依据及验收范围', '演练授权 A03，债券持仓字段及适用版本')
  await check()
  await fit()
  await shot('prior-submit')
  await action('提交独立复核')
  await text('验收参考待复核', dialog)
  await dialog.locator('.pt-item').first().click()
  await fill('实际操作人', '独立复核岗')
  await fill('复核或停用原因', '已查验合成验收件及授权记录')
  await check()
  await file('unrelated document')
  await text('摘要不同，不能发布', dialog)
  assert(await button('复核发布', dialog).isDisabled())
  await file()
  await text('与提报时的原件一致', dialog)
  await action('复核发布')
  await text('验收参考已发布', dialog)
  await close()
  await p.evaluate((project) => localStorage.setItem('project', project), two)
  await p.reload()
  await text('项目总览')
  await enter()
  await desk.getByLabel('选择主表 资金交易 / POSITION').check()
  await hit('验收参考 资金交易 / POSITION', desk)
  await tags('LAB-2')
  await action('查找参考')
  await text('匹配 0 / 4 个字段', dialog)
  assert(await button('带入初稿候选', dialog).isDisabled())
  await tags('LAB-1')
  await action('查找参考')
  await text('匹配 4 / 4 个字段', dialog)
  assert(!/资金旧系统|档案 A01|演练授权/.test(await dialog.innerText()))
  await check()
  await fit([1440, 1280, 1024, 800, 390, 320])
  await shot('prior-match')
  await action('带入初稿候选')
  await hit('生成初版 Mapping · 4 项', desk)
  await hit('组合名称', desk)
  await text('资金交易 / POSITION.book_a', desk)
  await fit()
  await shot('prior-draft')
  await hit('评审范围', desk)
  await action('纳入')
  await fill('主表过滤条件', 'as_of = :date')
  await fill('评审专家', '资金专家')
  await fill('口径与评审依据', '逐笔核实债券持仓及报价时点')
  await fill('凭据位置', '验算会议记录第三项')
  await action('保存评审')
  await text('余项转补访 4', desk)
  assert.equal(await desk.getByText(/核对直取/).count(), 0)
  assert(!/资金旧系统|档案 A01|演练授权/.test(await desk.innerText()))
})
