/** Signed contribution trial from an empty workbook and independent documents. */
const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
const { join } = require('node:path')
const { readdirSync } = require('node:fs')
run('compose-trial', async ({ p, dir, dialog, button, hit, text, go, check, fit, shot, assert }) => {
  const python = process.platform === 'win32' ? 'python' : 'python3'
  const take = (name) => hit(name, dialog)
  await p.setViewportSize({ width: 1540, height: 1090 })
  await p.locator('.project-switch').click()
  await hit('新建项目')
  await p.getByPlaceholder('输入银行与项目名称').fill('贷款本金 · 取数核实')
  await hit('创建项目')
  await p.locator('.project-switch').filter({ hasText: '贷款本金 · 取数核实' }).waitFor()
  await go('ETL 开发')
  await hit('组合取数')
  const [dl] = await Promise.all([p.waitForEvent('download'), hit('下载试算练习')])
  assert.equal(dl.suggestedFilename(), 'RegPilot-Composition-Trial.zip')
  const folder = join(dir, 'lab')
  execFileSync(python, [
    '-c',
    'import sys,zipfile; z=zipfile.ZipFile(sys.argv[1]);assert z.testzip() is None;z.extractall(sys.argv[2])',
    await dl.path(),
    folder,
  ])
  const pick = (n) =>
    join(
      folder,
      readdirSync(folder).find((f) => Number(f.slice(0, 2)) === n),
    )
  await p.locator('.mp input[type=file]').first().setInputFiles(pick(1))
  await p.locator('.mp-results').waitFor()
  await hit('组合取数')
  await p.locator('.cp-head input[type=date]').fill('2026-11-30')
  await text('结构检查通过')
  await hit('保存联调版本')
  await take('确认保存')
  await dialog.waitFor({ state: 'detached' })
  await hit('进入联调')
  await hit('绑定源表')
  await take('批量识别源表')
  await dialog.getByLabel('批量选择源表').setInputFiles(readdirSync(pick(2)).map((k) => join(pick(2), k)))
  await text('采用 5 项绑定', dialog)
  await check()
  await take('采用 5 项绑定')
  await text('已核对 5 / 5 张源表', dialog)
  await check()
  await take('开始联调')
  await text('合成夹具通过，只证明规则形状，不能当作项目材料已核对')
  await text('2002.00')
  await hit('发起交付核对')
  await dialog.getByLabel('上传基准材料').setInputFiles(pick(3))
  await dialog.locator('.bw-sample').nth(1).waitFor()
  await take('下一步')
  for (const [i, k] of ['org_id', 'customer', 'as_of', 'ccy'].entries()) {
    if (!(await dialog.getByLabel('本次业务主键' + (i + 1)).count())) await take('添加业务主键')
    for (const side of ['本次', '基准']) await dialog.getByLabel(side + '业务主键' + (i + 1)).selectOption(k)
  }
  while ((await dialog.getByTitle('移除汇总维度').count()) > 1)
    await dialog.getByTitle('移除汇总维度').first().click()
  if (!(await dialog.getByLabel('本次汇总维度1').count())) await take('添加汇总维度')
  for (const side of ['本次', '基准']) {
    await dialog.getByLabel(side + '汇总维度1').selectOption('ccy')
    await dialog.getByLabel(side + '金额字段').selectOption('principal')
    await dialog.getByLabel(side + '原始单位').selectOption('元')
  }
  await take('下一步')
  await check()
  await take('开始核对')
  await text('导出交付包')
  const desk = p.locator('main .dt-desk').first()
  const choose = (name) => hit(name, desk)
  await go('差异调查')
  await choose('刷新调查')
  await choose('新建调查')
  await desk.getByLabel('选中本页未调查项').check()
  await text('已选 2/300 项')
  await choose('研判差异')
  await choose('匹配底稿')
  await take('同表多列复算')
  await dialog.getByLabel('上传核实底稿材料').setInputFiles(pick(4))
  await dialog.getByLabel('匹配依据').fill('独立业务核实单 T13，按月末同日客户本金核对')
  await dialog.getByLabel('独立复算底数金额列').selectOption('balance_yuan')
  await dialog.getByLabel('独立复算底数单位').selectOption('元')
  await dialog.getByLabel('历史调前值金额列').selectOption('before_yuan')
  await dialog.getByLabel('历史调前值单位').selectOption('元')
  await dialog.getByLabel('底稿币种列').selectOption('ccy')
  await dialog.getByLabel('底稿日期列').selectOption('as_of')
  await take('预检匹配')
  await take('选入可带回 2 笔')
  await text('已选 2 笔 · 4 个金额', dialog)
  await dialog.locator('.modal-footer input[type=checkbox]').check()
  await take('带回复算 2 项')
  await text('匹配底稿 · 2 份引用', desk)
  await choose('取数字段试算')
  await text('选择试算的一路', dialog)
  assert.equal(await dialog.locator('.st-pick button').count(), 3)
  await dialog.locator('.st-pick button').nth(2).click()
  assert.equal(await dialog.getByLabel('候选取数字段').locator('option').count(), 2)
  await dialog.locator('.st-pick button').first().click()
  const test = async (candidate, basis) => {
    await dialog.getByLabel('候选取数字段').selectOption(candidate)
    await dialog.getByLabel('试算依据').fill(basis)
    assert(await button('重跑本场景 4 笔', dialog).isDisabled())
    await check()
    if (candidate === 'posted_fen') {
      await fit([1440, 1280, 1024, 800, 390, 320])
      await shot('cst-plan')
    }
    await take('重跑本场景 4 笔')
    await dialog.locator('.st-counts').waitFor()
  }
  await test('allocated_fen', '核实摊分余额能否替代借据本金')
  await text('新增偏离', dialog.locator('.st-compare'))
  await take('原行贡献 · 3')
  await text('10.00', dialog.locator('.st-part-stats'))
  await fit()
  await p.evaluate(() =>
    Promise.all(
      document
        .getAnimations()
        .filter((a) => a.effect.getTiming().iterations === 1)
        .map((a) => a.finished.catch(() => {})),
    ),
  )
  await shot('cst-offset')
  await take('调整假设')
  await test('principal_fen', '检查信贷余额是否应作为扣减项')
  await text('减 principal_fen', dialog)
  await take('调整假设')
  await test('posted_fen', '按月末账载本金核对信贷分路，确认原列是否包含应计利息')
  await text('125.00 → 0.00', dialog)
  await dialog.locator('.st-good').waitFor()
  await fit()
  await button('导出补访核实单', dialog).waitFor()
  await p.waitForFunction(() => !document.querySelector('dialog .st-body[aria-busy="true"]'))
  await p.waitForFunction(() =>
    Array.from(document.querySelectorAll('dialog .modal-footer button')).every((e) => !e.disabled),
  )
  await shot('cst-result')
  await take('原行贡献 · 3')
  await text('-25.00', dialog)
  await text('-100.00', dialog)
  await shot('cst-ledger')
  await dialog.getByLabel('核对贡献的业务键').selectOption({ index: 1 })
  assert.equal(await dialog.locator('.st-detail tbody tr').count(), 1)
  const [out] = await Promise.all([p.waitForEvent('download'), take('导出补访核实单')])
  execFileSync(python, [
    '-c',
    'import sys,zipfile;z=zipfile.ZipFile(sys.argv[1]);assert z.testzip() is None and b"K01" in z.read("xl/worksheets/sheet6.xml")',
    await out.path(),
  ])
  await take('纳入调查草稿')
  await choose('查看试算依据')
  await text('125.00 → 0.00', desk.locator('.st-evidence'))
  await fit()
  await choose('保存调查草稿')
  await text('已保存 R1')
  await p.reload()
  await go('差异调查')
  await choose('调查记录')
  await desk.locator('.dt-register tbody tr button').first().click()
  await choose('查看试算依据')
  await text('125.00 → 0.00', desk.locator('.st-evidence'))
  await choose('继续调查')
  await choose('解除试算引用')
  await choose('确认解除试算引用')
  await desk.locator('.st-evidence').waitFor({ state: 'detached' })
  await choose('取数字段试算')
  await test('posted_fen', '按月末账载本金复核信贷借据，关注应计利息是否应剔除')
  await take('纳入调查草稿')
  await require('./trial-response.cjs')({
    p,
    python,
    pick,
    go,
    desk,
    choose,
    dialog,
    check,
    assert,
    text,
    shot,
    fit,
    take,
    button,
  })
})
