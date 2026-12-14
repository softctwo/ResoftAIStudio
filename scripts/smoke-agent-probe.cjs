const run = require('./scenario.cjs')
const { join } = require('node:path')
const { execFileSync } = require('node:child_process')
run('agent-probe', async (ctx) => {
  const { p, hit, text, assert, fit, shot, button, dialog, dir } = ctx
  const { desk } = await require('./proposal-setup.cjs')(ctx)
  const choose = (name) => hit(name, dialog)
  const save = async (note, ref) => {
    await dialog.getByLabel('口径与评审依据').fill(note)
    await dialog.getByLabel('凭据位置').fill(ref)
    await choose('保存评审')
    await p.locator('dialog.ed-panel[open]').waitFor({ state: 'hidden' })
  }
  await text('5 个系统', desk)
  await hit('生成初版 Mapping · 27 项', desk)
  for (let i = 0; i < 3; i++) {
    await desk.locator('.pa-branches button').nth(i).click()
    await hit('评审范围', desk)
    await choose('纳入')
    await dialog.getByLabel('主表过滤条件').fill('as_of = :date')
    await dialog.getByLabel('评审专家').fill('业务复核岗')
    await save('按报告日选取本场借据快照，同一借据按币种独立出数。', '范围联审单 A0' + (i + 1))
  }
  await hit('样本核验', desk)
  const download = async (name, file) => {
    const pending = p.waitForEvent('download')
    await choose(name)
    const r = await pending
    const path = join(dir, file)
    await r.saveAs(path)
    return path
  }
  const archive = await download('下载三系统样本', 'probe.zip')
  const python = process.platform === 'win32' ? 'python' : 'python3'
  execFileSync(python, ['-m', 'zipfile', '-e', archive, dir])
  await dialog.getByLabel('样本报告日').fill('2026-11-30')
  await dialog.getByLabel('样本依据').fill('合成演练 · 独立借据台账 11 月末快照及抽样审批表 S01')
  const send = async (name, file) => {
    await dialog.getByLabel('上传' + name).setInputFiles(join(dir, file + '.csv'))
    await text(file + '.csv', dialog)
  }
  for (const [i, s] of ['信贷系统', '小微贷系统', '网贷系统'].entries())
    await send(s + ' / LOAN', '0' + (i + 1) + '-' + s)
  await send('独立凭据', '04-独立凭据')
  const start = async () => {
    assert(await button('核验并归档', dialog).isDisabled())
    await dialog.getByRole('checkbox').check()
    await fit([1440, 1024, 800, 390, 320])
  }
  await start()
  await shot('sample-input')
  await choose('核验并归档')
  await text('8 / 8', dialog)
  const lane = dialog.locator('.csp-lane').filter({ hasText: '网贷系统' })
  await text('有区分证据', lane)
  assert.match(await lane.innerText(), /源第 3 行 → 对照第 9 行/)
  const id = await dialog.getByLabel('核验记录').inputValue()
  assert(id)
  await fit()
  const previous = p.viewportSize()
  await p.setViewportSize({ width: 1440, height: 1160 })
  await shot('sample-positive')
  await p.setViewportSize(previous)
  const proof = await download('下载核样底稿', 'proof.xlsx')
  execFileSync(python, [
    '-c',
    'import sys,zipfile;z=zipfile.ZipFile(sys.argv[1]);assert "金额候选" in z.read("xl/workbook.xml").decode();assert all(b"460.80" not in z.read(name) for name in z.namelist())',
    proof,
  ])
  await choose('重选样本')
  await send('网贷系统 / LOAN', '备选-网贷跨系统重号')
  await start()
  await choose('核验并归档')
  await text('6 / 8', dialog)
  await text('覆盖待核', lane)
  await choose('整理核实问题')
  await dialog.locator('.csp-advice').waitFor()
  await fit()
  await button('整理核实问题', dialog).waitFor()
  await dialog.locator('[role=status]').waitFor({ state: 'hidden' })
  await shot('sample-conflict')
  await dialog.getByLabel('核验记录').selectOption(id)
  await text('8 / 8', dialog)
  await hit('带入字段评审', lane)
  await choose('采纳')
  assert.equal(await dialog.locator('input[type=radio]:checked').count(), 0)
  const pick = (col) => dialog.locator('.ed-option').filter({ hasText: col }).getByRole('radio').check()
  await pick('principal_other')
  const checked = dialog.getByLabel(/引用本列核样/)
  await checked.check()
  await pick('unpaid_fen')
  assert(!(await checked.isChecked()))
  await checked.check()
  assert.match(await dialog.locator('.csp-confirm').innerText(), /相符 3 · 不符 0/)
  await fit()
  await shot('sample-cite')
  await save(
    '取未偿本金，不含应收利息。两笔独立凭据排除了另一列，按分转元。',
    '独立借据分户账 S01 与访谈记录 Q07',
  )
  await hit('评审记录 4', desk)
  await dialog
    .getByText(new RegExp('核样 ' + id.slice(0, 12)))
    .first()
    .waitFor()
})
