const run = require('./scenario.cjs')
run('meeting', async ({ p, hit, button, dialog, go, check, shot, fit, assert }) => {
  await p.locator('.project-switch').click()
  await hit('新建项目')
  await p.getByPlaceholder('输入银行与项目名称').fill('合成验收 · 访谈到取数')
  await hit('创建项目')
  await p.locator('.project-switch').filter({ hasText: '合成验收 · 访谈到取数' }).waitFor()
  await p.locator('.rp-start button').filter({ hasText: '需求访谈' }).click()
  const desk = p.locator('main .mt-work').first()
  const take = (name) => hit(name, desk)
  const entry = desk.getByLabel('业务原话')
  await entry.waitFor()
  assert.equal(await entry.inputValue(), '')
  await take('粘贴字段')
  const row = dialog.getByLabel('目标字段 1')
  await row.evaluate((e) => {
    const data = new DataTransfer()
    data.setData('text/plain', 'ITEM\t业务号\tVARCHAR(36)\tY\tY\nAMT\t余额\tDECIMAL(16,2)\tN\tY')
    e.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true }))
  })
  assert.equal(await dialog.getByLabel('目标字段 2').inputValue(), 'AMT')
  await fit()
  await hit('取消', dialog)
  await take('载入访谈示例')
  await p.waitForFunction(() => document.querySelector('.mt-text').value.includes('PRIN_FEN'))
  await fit()
  assert.equal(await desk.getByLabel('来源依据').inputValue(), 'manual')
  await desk.getByText('示例信贷系统 / ODS_LOAN', { exact: true }).waitFor()
  await shot('meeting-prep')
  await go('项目资产')
  await go('需求访谈')
  assert((await entry.inputValue()).includes('MANUAL_AMT') === false)
  assert((await entry.inputValue()).includes('PRIN_FEN'))
  await take('研判原话')
  await desk.locator('.mt-topic').first().waitFor()
  assert.equal(await desk.locator('.mt-topic').count(), 5)
  await fit()
  await shot('meeting-agenda')
  await take('逐项核实')
  await take('批量核对 4 项')
  await dialog.getByLabel('选择全部明确候选').check()
  await dialog.getByLabel('共同核实依据').fill('业务确认单第 1 项至第 4 项与原表核对一致')
  await fit()
  await hit('确认所选 4 项', dialog)
  const select = (field) => desk.locator('.mt-target-list button').filter({ hasText: field }).click()
  await select('BALANCE')
  const sign = async (note) => {
    await desk.locator('.mt-decision textarea').fill(note)
    await desk.locator('.mt-decision input[type=checkbox]').check()
  }
  await sign('已核对原币单位与最大整数位，样本 123 分折为 1.23 元')
  await shot('meeting-fields')
  await fit()
  await select('OFFBOOK')
  await shot('meeting-pending')
  await take('保存草稿')
  await button('已保存 R1', desk).waitFor()
  await take('预检影响')
  const submit = async (note) => {
    await desk.locator('.mt-sign textarea').fill(note)
    await check(desk.locator('.mt-sign'))
    await take('生成 Mapping 版本')
  }
  await desk.locator('.mt-proof').waitFor()
  await fit()
  await shot('meeting-proof')
  await submit('先归档可核实字段，线下台账继续追问')
  await button('查看 Mapping V1', desk).waitFor()
  await fit()
  assert.equal(await button('进入源表联调', desk).isVisible(), false)
  await go('项目交付')
  const rowInDossier = p
    .locator('.ds-table tbody tr')
    .filter({ hasText: '需求访谈' })
    .filter({ hasText: '待追问 1' })
  await rowInDossier.getByText('需处理').waitFor()
  await hit('通知中心')
  await dialog
    .locator('.wl-rows button')
    .filter({ hasText: '需求访谈' })
    .filter({ hasText: '待追问' })
    .click()
  await button('导出追问表', desk).waitFor()
  for (const [label, ext] of [
    ['确认纪要', 'docx'],
    ['核实表', 'xlsx'],
  ]) {
    const [file] = await Promise.all([p.waitForEvent('download'), take(label)])
    assert(file.suggestedFilename().endsWith('-R2.' + ext))
    assert.equal(await file.failure(), null)
  }
  const [sheet] = await Promise.all([p.waitForEvent('download'), take('导出追问表')])
  const data = require('node:child_process').execFileSync('python3', [
    '-c',
    [
      'import sys,base64',
      'from server import mapping_excel as x, interviews',
      "data=x.read_workbook('合成.xlsx',base64.b64encode(open(sys.argv[1],'rb').read()).decode())['sheets']",
      "assert len(data)==2 and 'PRIN_FEN' not in str(data)",
      "data[0]['rows'][1][3:7]=['取自 ODS_LOAN.MANUAL_AMT，原样报送，经批准补录后入库。','业务甲',interviews._today(),'合成例证-02']",
      'sys.stdout.buffer.write(x.write_workbook(data))',
    ].join('\n'),
    await sheet.path(),
  ])
  await desk.getByLabel('回收答复').setInputFiles({
    name: '合成追问表.xlsx',
    mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    buffer: data,
  })
  await desk.locator('.mt-returns .mt-check input').check()
  await fit()
  await shot('meeting-answers')
  await take('生成补访草稿')
  await take('继续编辑')
  await take('逐项核实')
  for (const field of ['LOAN_ID', 'ORG_NO', 'BALANCE', 'CCY', 'AS_OF']) {
    await select(field)
    assert.equal(await desk.locator('.mt-selection button.on').innerText(), '保留原值')
    await sign('以首轮核实结论及回访笔录为准')
  }
  await select('OFFBOOK')
  await take('采用')
  await desk.locator('.mt-decision').getByLabel('加工方式').selectOption('直取')
  await desk.locator('.mt-decision').getByLabel('来源字段').selectOption('MANUAL_AMT')
  await sign('线下登记经复核后写入已确认字段，见 P13')
  await take('预检影响')
  await desk.getByText('结构预检通过', { exact: true }).waitFor()
  await submit('补充线下调整额的取数依据并按原值接入')
  await button('查看 Mapping V2', desk).waitFor()
  await p.locator('.toast').waitFor({ state: 'hidden' })
  await shot('meeting-ready')
  await take('进入源表联调')
  await p.locator('.ex-root').waitFor()
  await go('项目交付')
  const closed = p
    .locator('.ds-table tbody tr')
    .filter({ hasText: '需求访谈' })
    .filter({ hasText: '待追问 0' })
  await closed.getByText('可归档').waitFor()
  await hit('查看来源', closed)
  await take('查看 Mapping V2')
  await p.getByText('字段设计', { exact: true }).first().waitFor()
})
