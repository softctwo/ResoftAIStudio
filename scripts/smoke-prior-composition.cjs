/** Register and review a synthetic accepted mapping in one project, then rebind and adopt it in another. */
const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
const { join } = require('node:path')
const { writeFileSync } = require('node:fs')
const seed = String.raw`
import json,sys,zipfile
from server import prior_lab as lab,workbench
with zipfile.ZipFile(sys.argv[2]) as z, zipfile.ZipFile('docs/RegPilot-Reuse-Composition.zip') as static:
 assert z.testzip() is None and len(z.namelist())==12
 assert z.namelist()==static.namelist()
 for n in z.namelist():
  if not n.endswith(".xlsx"): assert z.read(n)==static.read(n)
 z.extractall(sys.argv[1])
dest=workbench.Workbench(sys.argv[1])
try:
 old=dest.new_project("已验收 · 客户融资明细")["id"]
 new=dest.new_project("本期 · 分客户本金核实")["id"]
 print(json.dumps([old,new,lab.DONOR,lab.LOCAL,lab.PRODUCTS]))
finally:
 dest.workers.shutdown()
`
run(
  'prior-composition',
  async ({ p, server, dir, button, hit, text, dialog, go, check, fit, shot, assert, close }) => {
    const file = join(dir, 'reuse.zip')
    const project = (await p.evaluate(() => localStorage.getItem('project'))) || 'huadong'
    const raw = await p.request.post(server.url + '/api/extract', { data: { project, op: 'priorLab' } })
    assert(raw.ok(), raw.ok() ? '' : await raw.text())
    writeFileSync(file, await raw.body())
    const [one, two, before, after, codes] = JSON.parse(
      execFileSync(process.platform === 'win32' ? 'python' : 'python3', ['-c', seed, dir, file], {
        encoding: 'utf8',
      }),
    )
    const origin = (s) => join(dir, '01-来源项目', s),
      dest = (s) => join(dir, '02-接收项目', s)
    const desk = p.locator('.pa')
    const act = (s) => hit(s, desk),
      click = (s) => hit(s, dialog)
    const fill = (name, value) => dialog.getByLabel(name, { exact: true }).fill(value)
    async function load(id) {
      await p.evaluate((v) => localStorage.setItem('project', v), id)
      await p.reload()
      await text('项目总览')
      // Keep the initial blank template in flight until a workbook has already been selected.
      const order = []
      let resume
      const gate = new Promise((resolve) => {
        resume = resolve
      })
      await p.route(
        '**/api/mapping/sample',
        async (route) => {
          await gate
          await route.continue()
        },
        { times: 1 },
      )
      const template = p.waitForRequest('**/api/mapping/sample')
      const loaded = p.waitForResponse('**/api/mapping/sample').then(() => order.push('template'))
      const imported = p.waitForRequest('**/api/mapping/read').then(() => order.push('import'))
      await go('ETL 开发')
      await template
      const old = id === one
      await p
        .locator('.mp input[type=file]')
        .first()
        .setInputFiles(old ? origin('取数工作簿.xlsx') : dest('目标接口.xlsx'))
      resume()
      await Promise.all([loaded, imported])
      assert.deepEqual(order, ['template', 'import'])
      await p.locator('.mp-results').waitFor()
      const title = await p.locator('.mp .rp-title small').first().innerText()
      assert(title.includes((old ? '取数工作簿.xlsx' : '目标接口.xlsx') + ' · 未保存'), title)
      await hit('保存版本')
      await hit('确认保存')
      await p.locator('dialog').waitFor({ state: 'detached' })
      await go('项目资产')
      await hit('批量登记')
      await dialog
        .getByLabel('批量字典原件')
        .setInputFiles(old ? origin('五套验收字典.xlsx') : dest('本项目字典.xlsx'))
      await text('5 / 24 份字典', dialog)
      await click('预检全部字典')
      await text('5 个系统将归档，0 个无变化', dialog)
      await check()
      await click('确认批量归档')
      await dialog.waitFor({ state: 'hidden' })
      await go('ETL 开发')
      await hit('业务分析', p.locator('.mp-tabs'))
      await text('5 个系统', desk)
    }
    async function pins(list, donor) {
      await fill('上游产品代号', codes[0])
      await fill('适用版本', 'LAB-1')
      await fill('业务场景代号', 'DEMO.LOAN')
      for (const [i, s] of list.entries()) {
        if (!i) continue
        if (donor) await dialog.getByLabel(s + '字典', { exact: true }).selectOption({ index: 1 })
        await fill(s + '产品代号', codes[i])
        await fill(s + '产品版本', 'LAB-1')
      }
    }
    const proof = () => dialog.locator('input[type=file]').setInputFiles(origin('合成验收记录.txt'))
    await load(one)
    await act('本项目验收参考')
    await click('提报已验收取法')
    await dialog.getByLabel('已验收场景').selectOption('JOINT')
    await dialog.getByLabel('主表验收时字典').selectOption({ index: 1 })
    await pins(before, true)
    await fill('验收日期', '2026-11-30')
    await fill('内部档案索引', '合成档案 A19')
    await proof()
    await fit()
    await click('预览可复用取法')
    await fill('实际操作人', '验收归档岗')
    await fill('内部授权依据及验收范围', '合成授权 A19，主表及三路本金、客户属性')
    await check()
    await fit()
    await dialog
      .locator('.pt-table')
      .first()
      .evaluate((e) => e.scrollIntoView({ block: 'center' }))
    await shot('prb-publish')
    await click('提交独立复核')
    await text('验收参考待复核', dialog)
    await dialog.locator('.pt-item').first().click()
    await fill('实际操作人', '独立复核岗')
    await fill('复核或停用原因', '已查验五套字典、各路标识与签收记录')
    await check()
    await proof()
    await text('与提报时的原件一致', dialog)
    await click('复核发布')
    await text('验收参考已发布', dialog)
    await close()
    await load(two)
    await act('验收参考 应报范围 / CUSTOMER_SCOPE')
    await click('多源组合取法')
    await pins(after, false)
    await fill(after[3] + '产品版本', 'OTHER')
    await click('查找参考')
    await text('匹配 0 / 8 个字段')
    assert(await button('带入初稿候选', dialog).isDisabled())
    await fill(after[3] + '产品版本', 'LAB-1')
    await click('查找参考')
    await text('匹配 8 / 8 个字段')
    assert(!/统一授信|小微贷系统|合成档案|合成授权|验收归档岗/.test(await dialog.innerText()))
    await check()
    await fit()
    await shot('prb-match')
    await dialog.locator('.prv-check details summary').first().click()
    await fit()
    await dialog.locator('.prv-check').evaluate((e) => e.scrollIntoView({ block: 'center' }))
    await dialog
      .getByText(/按验收定义补入/)
      .first()
      .waitFor()
    await shot('prb-links')
    await click('带入初稿候选')
    await act('生成初版 Mapping · 8 项')
    await act('评审范围')
    await click('纳入')
    await dialog.getByRole('button', { name: /采用建议时点/ }).click()
    await dialog.getByLabel('评审专家').fill('本期业务岗')
    async function sign(note) {
      await fill('口径与评审依据', note)
      await fill('凭据位置', '本期访谈 B-18')
      await click('保存评审')
      await dialog.waitFor({ state: 'hidden' })
    }
    await sign('核对当日客户清单范围一致')
    await act('核对主键 4')
    await check()
    await sign('按机构、客户、报告日和币种唯一出数')
    for (const col of ['授信类别', '客户类型']) {
      await act(col)
      await act('评审该字段')
      await click('采纳')
      await dialog.getByRole('radio').first().check()
      await sign('逐项确认 ' + col + ' 按当天口径')
    }
    await act('组合评审 2')
    await click('预填验收组合')
    await fit()
    await shot('prb-combine')
    await click('核对来源')
    assert.equal(await dialog.getByLabel('跨系统编号范围').inputValue(), '全局唯一')
    assert.equal(await dialog.getByLabel('D01 未命中').inputValue(), '')
    assert.equal(await dialog.getByLabel('D01 选外记录').inputValue(), '拒绝')
    assert(await button('复核提交', dialog).isDisabled())
    for (const alias of ['D01', 'D02', 'D03']) await dialog.getByLabel(alias + ' 未命中').selectOption('按零')
    await click('复核提交')
    await fill('组合评审凭据', '本期访谈 B-19 与样本复查')
    await fill('组合评审意见', '五路系统独立核实。业务确认无借据时按零，金额空值不得补零。')
    await check()
    await fit()
    await shot('prb-final')
    await click('保存组合评审')
    await dialog.waitFor({ state: 'hidden' })
    await act('预览转版')
    await dialog.getByLabel('场景写入位置').selectOption('P1')
    await dialog.getByText(/6 项组成/).waitFor()
    await dialog.getByLabel('转版说明').fill('本机构专家已完成核实，转本项目工作簿')
    await check()
    await dialog.getByText(/8 项一致/).waitFor()
    await dialog.locator('.prv-note summary').click()
    await dialog.locator('.prv-note').evaluate((e) => e.scrollIntoView({ block: 'center' }))
    await shot('prb-reconcile')
    await click('生成 V2')
    await dialog.waitFor({ state: 'hidden' })
    await hit('组合取数')
    await p.locator('.cp-head input[type=date]').fill('2026-11-30')
    await text('结构检查通过')
    assert.equal(await p.locator('.cp-route tbody tr').count(), 5)
    assert(!/统一授信|小微贷系统|合成档案|合成授权/.test(await p.locator('.cp-route').innerText()))
    await hit('进入联调')
    await hit('绑定源表')
    await click('批量识别源表')
    await dialog
      .getByLabel('批量选择源表')
      .setInputFiles(after.map((name) => join(dest('日终快照'), name + '.csv')))
    await text('采用 5 项绑定', dialog)
    await check()
    await click('采用 5 项绑定')
    await text('已核对 5 / 5 张源表', dialog)
    await check()
    await click('开始联调')
    await text('合成夹具通过，只证明规则形状，不能当作项目材料已核对')
    for (const amount of ['2002.00', '1705.61', '60.15', '0.00']) await text(amount)
    await hit('查看组成')
    await text('2002.00 元', dialog)
    await shot('prb-verify')
  },
)
