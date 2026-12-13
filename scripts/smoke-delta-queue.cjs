/** Select the first unassigned records across pages, inspect and save, then resume from current progress. */
const run = require('./scenario.cjs')
run('delta-queue', async ({ p, server, hit, go, text, shot, fit, assert }) => {
  await p.locator('.project-switch').click()
  await hit('新建项目')
  await p.getByPlaceholder('输入银行与项目名称').fill('贷款明细治理演练')
  await hit('创建项目')
  await p.locator('.project-switch').filter({ hasText: '贷款明细治理演练' }).waitFor()
  const project = await p.evaluate(() => localStorage.getItem('project'))
  async function post(api, opt) {
    const reply = await p.request.post(server.url + '/api/' + api, {
      data: { project, actor: '项目实施', ...opt },
    })
    const data = await reply.json()
    assert.equal(reply.status(), 200, data.error)
    return data
  }
  const samples = JSON.parse(
    require('node:child_process').execFileSync('python3', ['scripts/queue-example.py'], { encoding: 'utf8' }),
  )
  async function upload(name, left) {
    const reply = await p.request.post(
      server.url + '/api/batches/upload?' + new URLSearchParams({ project, name }),
      {
        headers: { 'Content-Type': 'application/octet-stream' },
        data: Buffer.from(samples[left ? 0 : 1]),
      },
    )
    const doc = await reply.json()
    assert.equal(reply.status(), 200, doc.error)
    return { id: doc.id }
  }
  const pair = (k) => ({ left: k, right: k })
  const config = {
    name: '贷款余额与分类核对',
    scheme: '历史报送',
    mode: 'detail',
    date: '2026-11-30',
    groups: [pair('机构')],
    keys: [pair('借据号')],
    fields: [pair('风险等级'), pair('业务种类')],
    value: pair('余额'),
    units: pair('元'),
    left: await upload('本期加工_合成.csv', true),
    right: await upload('原报数据_合成.csv', false),
  }
  const { id } = await post('batches', { op: 'submit', config })
  let result
  for (let i = 0; i < 100; i++) {
    result = await post('batches', { op: 'detail', id })
    if (result.state === 'ready') break
    if (result.state === 'failed') throw Error(result.step)
    await p.waitForTimeout(50)
  }
  assert.equal(result.diff, 960)
  await go('差异调查')
  const desk = p.locator('main .dt-desk').first()
  const tap = (s) => hit(s, desk)
  await text('4 组 · 960 项', desk)
  await fit()
  await shot('delta-groups')
  const q = desk.getByLabel('搜索差异组')
  await q.fill('风险等级')
  await q.press('Enter')
  await text('1 组 · 240 项', desk)
  await tap('查看组内记录')
  await text('JK000601', desk)
  const v = desk.locator('.dq-values').first()
  await v.locator('summary').click()
  await v.getByText(/本次原值.*"02"/).waitFor()
  await v.getByText(/基准原值.*"01"/).waitFor()
  await fit()
  await shot('delta-values')
  await tap('查看取值分布')
  await text('240 项 · 4 种取值组合', desk)
  await text('前导零不同', desk)
  await fit()
  await shot('delta-pairs')
  await desk.getByLabel('取值关系').selectOption('split')
  await text('筛选后 180 项 · 2 种组合', desk)
  await desk.getByLabel('取值关系').selectOption('merge')
  await text('筛选后 160 项 · 2 种组合', desk)
  await desk.getByLabel('取值关系').selectOption('missing')
  await text('筛选后 20 项 · 1 种组合', desk)
  await desk.getByLabel('取值关系').selectOption('all')
  await desk.getByLabel('搜索两侧原值').fill('01')
  await tap('查询取值')
  await text('筛选后 180 项 · 2 种组合', desk)
  await tap('查看这 60 项')
  await text('JK000721', desk)
  await desk.getByLabel('分批选取上限').selectOption('100')
  await tap('选取未登记项')
  await text('研判所选 60 项', desk)
  await desk.locator('.dq-group tbody input:checked').first().waitFor()
  await fit()
  await shot('delta-pairs-selected')
  await tap('清空已选')
  await tap('取消取值筛选')
  await text('JK000601', desk)
  await tap('全部分组')
  await text('1 组 · 240 项', desk)
  await q.clear()
  await tap('查找分组')
  await text('4 组 · 960 项', desk)
  await tap('查看组内记录')
  await text('JK000001', desk)
  await desk.getByLabel('金额比较方向').selectOption('lower')
  await text('JK000003', desk)
  await desk.getByLabel('分批选取上限').selectOption('30')
  await tap('选取未登记项')
  await text('研判所选 30 项', desk)
  const checked = desk.locator('.dq-group tbody input:checked')
  await checked.first().waitFor()
  assert.equal(await checked.count(), 12)
  await tap('下一页')
  await text('JK000039', desk)
  assert.equal(await checked.count(), 12)
  await fit()
  await shot('delta-selection')
  await tap('研判所选 30 项')
  await text('核实原因', desk)
  await tap('保存调查草稿')
  await text('已保存 R1', desk)
  await tap('上一步')
  await text('4 组 · 960 项', desk)
  await desk.getByLabel('包含此进度的组').selectOption('active')
  await text('1 组 · 600 项', desk)
  await tap('查看组内记录')
  await text('JK000003', desk)
  await text('草稿', desk)
  await desk.getByLabel('组内登记状态').selectOption('todo')
  await desk.getByLabel('金额比较方向').selectOption('lower')
  await text('JK000093', desk)
  assert.equal(await desk.locator('.dq-group tbody').getByText('JK000003', { exact: true }).count(), 0)
  await tap('全部分组')
  await text('1 组 · 600 项', desk)
  await desk.getByLabel('包含此进度的组').selectOption('all')
  await text('4 组 · 960 项', desk)
  await desk.getByText('调查草稿已保存 · R1').first().waitFor({ state: 'hidden' })
  await shot('delta-progress')
  await tap('逐项选择')
  await desk.getByLabel('选中本页未调查项').waitFor()
  await tap('按差异分组')
  await text('4 组 · 960 项', desk)
  await tap('汇总 4')
  await desk.locator('.dq-panel .dq-table tbody tr').first().waitFor()
  await fit()
})
