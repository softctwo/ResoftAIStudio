/** Real project, two shared scenarios and a delayed reply after changes to a second workbook. */
const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')

run('continuity', async ({ p, server, go, hit, text, button, dialog, check, fit, shot, close, assert }) => {
  await p.locator('.project-switch').click()
  await hit('新建项目')
  await p.getByPlaceholder('输入银行与项目名称').fill('信贷统计 · 口径核实')
  await hit('创建项目')
  await p.locator('.project-switch').filter({ hasText: '信贷统计 · 口径核实' }).waitFor()
  const project = await p.evaluate(() => localStorage.getItem('project'))
  async function api(path, body) {
    const res = await p.request.post(server.url + '/api/' + path, {
      data: { project, actor: '实施甲', ...body },
    })
    const data = await res.json()
    assert.equal(res.status(), 200, data.error)
    return data
  }
  const book = JSON.parse(
    execFileSync(process.env.PYTHON || 'python3', [
      '-c',
      'from server.test_brief_alignment import fixture;import json;print(json.dumps(fixture()))',
    ]).toString(),
  )
  await api('mapping/save', { book, base: 0, note: '实施原稿' })
  const meeting = (op, body) => api('meetings', { op, ...body })
  const input = {
    ...(await meeting('sample')),
    title: '借据余额与币种核定',
    version: 1,
    text: '',
    scene: 'S1',
  }
  const packet = await meeting('briefCompose', { input })
  let x = await meeting('briefSave', { input, tag: packet.packet.tag })
  for (const [key, answer] of [
    ['Q001', '同一机构每张借据每天一条'],
    ['Q007', '按原系统账号保留前导零'],
    ['Q008', '旧版误填为账号，本金余额以分为单位'],
  ]) {
    x = await meeting('briefNote', {
      id: x.record.id,
      digest: x.record.digest,
      key,
      answer: { status: '已答复', answer, author: '数据甲', day: '2026-01-10', basis: '接口确认单-008' },
    })
  }
  const pick = (name) => hit(name, dialog)
  const agree = async (note) => {
    await dialog.getByLabel('操作依据', { exact: true }).fill(note)
    await check(dialog.locator('.bn-decision'))
  }
  await hit('搜索项目与知识')
  await dialog.getByLabel('搜索项目').fill('借据余额与币种核定')
  await dialog.locator('.wl-rows button').filter({ hasText: '会前提纲' }).first().click()
  await text('3 行目标字段需核名', dialog)
  assert(await button('整理为访谈', dialog).isDisabled())
  await pick('定位字段')
  await dialog
    .locator('.bf-evidence')
    .getByText(/目标物理名重复/)
    .first()
    .waitFor()
  await pick('核定目标字段')
  const keep = dialog.locator('.bn-frow').filter({ hasText: 'F1' })
  await hit('保留', keep)
  await hit('引用本题依据', keep)
  await dialog.getByLabel('F2 核定名称').fill('BALANCE_FEN')
  await dialog.getByLabel('F2 核名依据').fill('接口规范 3.2 第 7 页')
  await dialog.getByLabel('F3 核定名称').fill('CCY')
  await dialog.getByLabel('F3 核名依据').fill('接口规范 3.2 第 8 页')
  await fit()
  await shot('names-edit')
  await pick('检查重名和影响')
  await text('第二细分场景', dialog)
  await fit()
  await shot('names-check')
  await agree('已对照两场景共同使用的接口签认单')
  await pick('提交核名复核')
  await pick('查看核名申请')
  await agree('数据负责人复核通过，取数规则未变化')
  await pick('复核并生成 V2')
  await text('核名入版 · R6 · 工作簿 V2', dialog)
  await text('旧版答复需复核', dialog)
  await pick('查看变更记录')
  await text('第二细分场景', dialog)
  await pick('返回提纲')
  await close()
  const { book: newBook } = await api('mapping/load', { version: 2 })
  const rows = newBook.sheets[1].rows
  assert.deepEqual(
    rows.slice(1).map((r) => r[2]),
    ['acct_no', 'BALANCE_FEN', 'CCY', 'BIZ_DATE'],
  )
  const date = rows.pop()
  rows.splice(1, 0, date)
  rows[2][4] = 'VARCHAR(56)'
  await api('mapping/save', { book: newBook, base: 2, note: '日期前置，变更账号宽度' })
  await go('需求访谈')
  await hit('会前提纲', p.locator('.mt-work'))
  await dialog.locator('.bf-register button').first().click()
  await pick('核对新版')
  await text('核对新版工作簿与字典', dialog)
  await text('Q007 → Q008', dialog)
  await fit()
  await shot('names-sync')
  await agree('旧版答复按字段 ID 保留，受影响项重新补证')
  await pick('按新版衔接答复')
  await text('衔接新版 · R7 · 工作簿 V3', dialog)
  await dialog.getByRole('button', { name: /Q009.*余额分/ }).click()
  assert((await dialog.getByLabel('答复原文').inputValue()).includes('本金余额'))
  await dialog.getByLabel('提纲版本').selectOption({ index: 3 })
  await text('回到最新版', dialog)
  await text('3 行目标字段需核名', dialog)
  assert.equal(await button('核定目标字段', dialog).count(), 0)
  await fit()
})
