const run = require('./scenario.cjs')
run('ledger', async ({ p, go, hit, button, dialog, text, shot, fit, assert, close, server }) => {
  const desk = p.locator('main .lg-desk').first()
  const choose = (name) => hit(name, desk)
  const label = (s, exact = true) => desk.getByLabel(s, { exact }).first()
  const field = (s, v) => label(s).fill(v)
  const confirm = async (f, r) => {
    await field('处理意见', '已按业务编号核实三笔数据及凭据')
    if (r) await field('复核凭据', '复核-001')
    await desk.locator('.lg-confirm input[type=checkbox]').check()
    await choose('确认' + f)
  }
  const link = (s) => desk.getByText(s, { exact: false }).first().waitFor({ state: 'visible' })
  await go('补录台账')
  await text('台账字段来源', desk)
  await fit()
  await label('上传未补录的系统明细材料').setInputFiles({
    name: '总账明细.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(
      '业务编号,数据日期,币种,余额\n0001,2026-11-30,CNY,10.00\n0002,2026-11-30,CNY,25.50\n0007,2026-11-30,CNY,0.00',
    ),
  })
  await choose('生成台账设计')
  await text('本期范围', desk)
  await field('台账编号', 'TB_LOAN')
  await field('台账名称', '分行在途业务补录')
  await field('责任岗位', '分行运营')
  await field('数据日期', '2026-11-30')
  await field('停止使用日', '2099-01-01')
  await field('覆盖范围与系统边界', '境内分行未接入在途交易，按业务编号和快照核实')
  await field('补录事由与依据', '运营原始凭单，经办与复核双人确认')
  await field('退出机制', '系统并账后核对同键差异，停用补录表')
  await choose('研判业务键')
  await choose('选择组合')
  assert(await label('业务键 1').isChecked())
  await shot('ledger-plan')
  await fit()
  await choose('登记明细')
  await choose('批量粘贴')
  await dialog
    .getByLabel('粘贴新增台账行')
    .fill(
      '0001\t2026-11-30\tCNY\t10\t凭证 01\n0002\t2026-11-30\tCNY\t2.55\t凭证 02\n0003\t2026-11-30\tCNY\t48123.00\t凭证 03',
    )
  await hit('查看 3 条新增', dialog)
  await fit()
  await hit('采用 3 笔变更', dialog)
  await text('逐笔登记 · 3 笔', desk)
  await choose('全量查重')
  await text('入账冲突', desk)
  await link('1 个字段不一致')
  await shot('ledger-block')
  await fit()
  await choose('返回逐笔核实')
  await field('第2笔 余额', '25.50')
  await choose('保存台账草稿')
  await text('已保存 R1')
  await shot('ledger-grid')
  await p.locator('.toast').first().waitFor({ state: 'hidden' })
  await shot('ledger-grid')
  const wait = p.waitForEvent('download')
  await choose('回填模板')
  const downloaded = await wait
  assert(downloaded.suggestedFilename().endsWith('.xlsx'))
  await label('导入台账回填表').setInputFiles(await downloaded.path())
  await text('内容未变化', dialog)
  await close()
  await choose('全量查重')
  await text('确认提交复核', desk)
  await fit()
  await confirm('提交复核')
  await text('复核发布', desk)
  await choose('复核发布')
  await confirm('复核发布', true)
  await text('本期可用', desk)
  await shot('ledger-live')
  await fit()
  await choose('台账底稿')
  await choose('单表测试')
  await text('新建单表测试', dialog)
  await dialog.getByText('合并明细-TB_LOAN-2026-11-30-R3.csv', { exact: false }).first().waitFor()
  await close()
  await go('补录台账')
  await choose('新建核对')
  await text('新建交付批次', dialog)
  await dialog.getByText('合并明细-TB_LOAN-2026-11-30-R3.csv', { exact: false }).first().waitFor()
  await close()
  await go('补录台账')
  await choose('复用到新一期')
  await text('本期范围', desk)
  assert.equal(await label('停止使用日').inputValue(), '')
  assert.equal(await label('台账编号').inputValue(), 'TB_LOAN')
  await field('数据日期', '2026-12-31')
  await choose('登记明细')
  await text('逐笔登记 · 0 笔', desk)
  await choose('台账目录')
  await desk.locator('.lg-list').waitFor()
  await text('分行在途业务补录', desk)
  await shot('ledger-list')
  await fit()
  // A second system is missing a loan. Start from the investigation and verify the independent reproduction.
  const { request, created } = await require('./fixture-batch.cjs')(
    p,
    server,
    '承兑业务月末核对',
    'ID,金额\n01,10\n02,25',
    'ID,金额\n01,10\n02,25\n03,48200',
  )
  const result = await request('batches', 'records', { id: created.id, filter: 'diff' })
  const scope = { run: created.id, view: 'results', keys: [result.items[0].k] }
  const x = await request('deltas', 'analyze', scope)
  const form = {
    ...x.proof.form,
    owner: '分行运营',
    due: '2027-01-01',
    finding: '分行承兑在途交易未接入系统',
    action: '按凭据登记台账',
    retest: '比对同键金额及合计',
    causes: ['手工台账缺口'],
    control: '按合同号去重，入账后停止补录',
    references: ['手工台账', '加工依据'].map((kind) => ({ kind, reference: '凭据 01' })),
  }
  const data = { ...scope, form, stamp: x.facts.stamp }
  const proof = await request('deltas', 'preview', data)
  const submitted = await request('deltas', 'submit', { ...data, proof: proof.digest, confirmed: true })
  await request('deltas', 'approve', {
    id: submitted.id,
    version: submitted.current,
    digest: submitted.digest,
    confirmed: true,
    note: '经核实仅手工台账存在，按批准单据登记',
  })
  await go('差异调查')
  const investigation = p.locator('main .dt-desk')
  await hit('调查记录 1 待办理', investigation)
  await hit('查看', investigation)
  p.once('dialog', (dlg) => dlg.accept())
  await hit('建补录台账', investigation)
  await link('调查来源')
  await field('台账编号', 'TB_MISSING')
  await field('停止使用日', '2099-01-01')
  await field('覆盖范围与系统边界', '承兑未入账合同')
  await choose('登记明细')
  assert.equal(await label('第1笔 ID').inputValue(), '03')
  assert.equal(await label('第1笔 金额').inputValue(), '')
  await field('第1笔 金额', '48200')
  await field('第1笔 原始凭据', '运营底账第 3 号')
  await choose('全量查重')
  await confirm('提交复核')
  await choose('复核发布')
  await confirm('复核发布', true)
  await choose('复测原批次')
  await text('导入复测', dialog)
  await dialog.getByText('合并明细-TB_MISSING-2026-11-30-R2.csv', { exact: false }).first().waitFor()
  await hit('下一步', dialog)
  await dialog.locator('input[type=checkbox]').last().check()
  await hit('开始核对', dialog)
  await text('100.00%')
  await go('差异调查')
  await text('查看复测', investigation)
  await hit('验证处置', investigation)
  await investigation.getByLabel('处理意见').fill('补录材料到账，原始差异项已按键复测')
  await investigation.locator('input[type=checkbox]').first().check()
  await hit('确认验证处置', investigation)
  await text('已验证', investigation)
  await go('项目交付')
  const entries = p.locator('.ds-table tbody tr')
  await entries.filter({ hasText: '新增 1 笔' }).first().waitFor()
  await shot('delivery-ledger')
  await fit()
  await hit('查看来源', entries.filter({ hasText: '差异调查' }).first())
  await text('已验证', investigation)
  await go('项目交付')
  await hit('查看来源', entries.filter({ hasText: '分行在途业务补录' }).first())
  await text('本期可用', desk)
  await desk.getByText('分行在途业务补录', { exact: false }).first().waitFor()
})
