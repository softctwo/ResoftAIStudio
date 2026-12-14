/** Match a brand-new reporting target against a synthetic dictionary with ambiguous source fields. */
const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
run('source', async ({ p, server, go, hit, text, button, dialog, check, fit, shot, close, assert }) => {
  await p.locator('.project-switch').click()
  await hit('新建项目')
  await p.getByPlaceholder('输入银行与项目名称').fill('对公信贷实施一期')
  await hit('创建项目')
  await p.locator('.project-switch').filter({ hasText: '对公信贷实施一期' }).waitFor()
  const project = await p.evaluate(() => localStorage.getItem('project'))
  async function api(path, body) {
    const res = await p.request.post(server.url + '/api/' + path, {
      data: { project, actor: '实施甲', ...body },
    })
    const data = await res.json()
    assert.equal(res.status(), 200, data.error)
    return data
  }
  const book = await api('mapping/sample', { blank: true })
  book.name = '对公贷款取数设计.xlsx'
  const rows = (i) => book.sheets[i].rows
  const fields = [
    ['LOAN_ID', '借据编号', 'VARCHAR(32)'],
    ['CUST_ID', '客户编号', 'VARCHAR(32)'],
    ['ACCT_NO', '账户编号', 'VARCHAR(32)'],
    ['CONTRACT_NO', '合同编号', 'VARCHAR(40)'],
    ['ORG_CODE', '机构编码', 'VARCHAR(12)'],
    ['CCY', '币种', 'CHAR(3)'],
    ['LOAN_BAL', '贷款余额', 'DECIMAL(18,2)'],
    ['START_DATE', '发放日期', 'DATE'],
    ['MATURITY_DT', '到期日期', 'DATE'],
    ['BIZ_DATE', '报送日期', 'DATE'],
    ['RISK_CLASS', '五级分类', 'CHAR(2)'],
    ['LOAN_RATE', '执行利率', 'DECIMAL(9,6)'],
  ]
  rows(0).push(['T1', 'RPT_LOAN_DETAIL', '对公贷款明细', '信贷业务'])
  rows(2).push(['S1', 'T1', '存量合同', ''])
  const dictionary = ['table,field,type,name,nullable,pk,tableName']
  for (const [i, field] of fields.entries()) {
    const [code, name, type] = field
    const key = i === 0 ? 'Y' : 'N'
    rows(1).push(['T1', 'F' + i, ...field, key, i === 10 ? 'N' : 'Y'])
    rows(3).push(['S1', 'F' + i, ...(code === 'BIZ_DATE' ? ['', '', '', '当期日期'] : [])])
    if (['RISK_CLASS', 'BIZ_DATE'].includes(code)) continue
    for (const t of ['LOAN_FACT', 'LOAN_ARCHIVE', 'CONTRACT_BASE', 'LOAN_ITEM']) {
      if (t !== 'LOAN_FACT' && (i > 4 || (i > 2 && t !== 'LOAN_ARCHIVE'))) continue
      const labels = {
        LOAN_FACT: '贷款余额明细',
        LOAN_ARCHIVE: '贷款历史归档',
        CONTRACT_BASE: '合同基础信息',
        LOAN_ITEM: '借据索引',
      }
      dictionary.push(
        [
          t,
          code === 'CUST_ID' ? 'PARTY_ID' : code,
          '"' + (code === 'LOAN_RATE' ? 'DECIMAL(12,8)' : type) + '"',
          name,
          'N',
          key,
          labels[t],
        ].join(','),
      )
    }
  }
  dictionary.push('LOAN_FACT,BORROWER_ID,VARCHAR(32),客户编号,N,N,贷款余额明细')
  await api('mapping/save', { book, base: 0, note: '标准接口初始基线' })
  const uploaded = await p.request.post(
    server.url + '/api/batches/upload?' + new URLSearchParams({ project, name: '信贷元数据.csv' }),
    { headers: { 'Content-Type': 'application/octet-stream' }, data: Buffer.from(dictionary.join('\n')) },
  )
  const id = (await uploaded.json()).id
  const opts = {
    source: { id },
    system: '信贷核心',
    columns: {
      table: 'table',
      field: 'field',
      type: 'type',
      name: 'name',
      nullable: 'nullable',
      key: 'pk',
      tableName: 'tableName',
    },
    confirmed: true,
  }
  const pre = await api('customer', { ...opts, op: 'preview' })
  await api('customer', { ...opts, op: 'save', parent: pre.parent, token: pre.token })
  await go('ETL 开发')
  await hit('智能对源')
  await text('勾选低风险 8')
  assert.equal(await p.locator('.sd-sources-scroll button.on strong').innerText(), 'LOAN_FACT')
  await fit()
  await p.setViewportSize({ width: 390, height: 860 })
  await p.locator('.sd-sources').waitFor({ state: 'detached' })
  await shot('source-mobile')
  await hit('切换来源表')
  await p.locator('.sd-sources-scroll button.on').click()
  await p.locator('.sd-sources').waitFor({ state: 'detached' })
  await p.setViewportSize({ width: 1440, height: 950 })
  await shot('sources')
  await hit('勾选低风险 8')
  await text('已选 8 / 12 行')
  await hit('对源草稿')
  await dialog.getByLabel('接续说明').fill('请确认借款主体定义')
  await hit('暂存 8 行')
  await dialog.waitFor({ state: 'detached' })
  const saved = p.locator('.toast[role="status"]').filter({ hasText: '本次选择已暂存' })
  assert.equal(await saved.evaluate((e) => getComputedStyle(e).pointerEvents), 'none')
  await hit('清空选择')
  await hit('工作簿')
  await hit('智能对源')
  await hit('对源草稿 · 1')
  await dialog.getByText('请确认借款主体定义', { exact: true }).click()
  await text('可恢复 8 行')
  await fit()
  await shot('source-draft')
  await hit('恢复 8 行')
  await text('已选 8 / 12 行')
  await hit('核对 CUST_ID')
  await text('候选 2')
  assert(await button('采用此字段').isDisabled())
  await dialog.locator('.sd-choice-list button').filter({ hasText: 'BORROWER_ID' }).click()
  await dialog.getByLabel('已核实语义与单位', { exact: false }).check()
  await fit()
  await shot('source-choice')
  await hit('采用此字段')
  await hit('核对 LOAN_RATE')
  await text('小数位收窄', dialog)
  assert.equal(await dialog.locator('input[type=checkbox]').count(), 0)
  await hit('采用此字段')
  await hit('核对 RISK_CLASS')
  await text('全部源字段 11')
  await dialog.getByPlaceholder('查找字段、类型或值域').fill('余额')
  await dialog.locator('.sd-choice-list button').first().click()
  await text('无名称匹配', dialog)
  await close()
  await text('已选 10 / 12 行')
  const [xlsx] = await Promise.all([p.waitForEvent('download'), hit('导出核对表')])
  execFileSync('python3', [
    '-c',
    'import zipfile,sys; z=zipfile.ZipFile(sys.argv[1]); assert "小数位收窄" in z.read("xl/worksheets/sheet2.xml").decode() and "来源候选" in z.read("xl/workbook.xml").decode()',
    await xlsx.path(),
  ])
  await hit('预检选择 · 10')
  await dialog.getByLabel('选择依据').fill('已核实合同、借据粒度和时点。利率单位后续确认。')
  assert(await button('归档新版本').isDisabled())
  await check()
  await fit()
  await shot('source-preview')
  await hit('归档新版本')
  await dialog.waitFor({ state: 'detached' })
  await text('V2 · 12 条取数')
  const res = await api('mapping/load', {})
  const after = res.book.sheets[3].rows
  assert.equal(after[2][4], 'BORROWER_ID')
  assert.equal(after[2][5], '直取')
  assert.equal(after[10][5], '当期日期')
  assert(!after[12][5])
  assert(!after[11][4])
  await hit('回填记录')
  await hit('查看变更')
  await text('已核实合同、借据粒度和时点。利率单位后续确认。', dialog)
  await fit()
  await close()
})
