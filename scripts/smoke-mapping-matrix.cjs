const run = require('./scenario.cjs')
const { readFileSync } = require('node:fs')
run('mapping-matrix', async ({ p, server, go, hit, dialog, text, button, shot, fit, assert }) => {
  const project = (await p.evaluate(() => localStorage.getItem('project'))) || 'huadong'
  const call = async (op, body = {}) => {
    const r = await p.request.post(server.url + '/api/mapping/' + op, { data: { project, ...body } })
    if (!r.ok()) throw Error(op + ' ' + (await r.text()))
    return r.json()
  }
  const book = await call('sample')
  const [tables, fields, scenes, mappings, source] = book.sheets.map((s) => s.rows)
  tables[1] = ['T01', 'RPT_LOAN', '贷款明细', '信贷', '信贷业务部']
  fields.splice(
    1,
    fields.length - 1,
    ...[
      ['loan_no', '借据号', 'VARCHAR(32)', 'Y'],
      ['as_of', '数据日期', 'DATE', 'Y'],
      ['branch', '归属机构', 'VARCHAR(20)', 'N'],
      ['customer_type', '客户类型', 'VARCHAR(6)', 'N'],
      ['ccy', '币种', 'CHAR(3)', 'N'],
      ['principal', '贷款本金', 'NUMBER(18,2)', 'N'],
      ['fee', '利费合计', 'NUMBER(18,2)', 'N'],
    ].map(([col, label, kind, key], i) => ['T01', 'F' + i, col, label, kind, key, 'Y', '', '明细']),
  )
  scenes.splice(1)
  mappings.splice(1)
  source.splice(1)
  const owners = ['公司业务部', '小微金融部', '互联网金融部']
  for (const [i, sys] of ['信贷', '小微贷', '网贷'].entries()) {
    const id = ['CREDIT', 'SMALL', 'ONLINE'][i]
    scenes.push([id, 'T01', sys + '业务', 'data_dt=:day8', owners[i]])
    const origin = [
      'loan_no',
      'data_dt',
      'org_code',
      'kind_code',
      'ccy',
      ['principal_fen', 'balance_fen', 'unpaid_fen'][i],
      'fee_fen',
    ]
    for (const [j, col] of origin.entries()) {
      const sourceName = j === 3 ? '客户主数据' : sys + '系统',
        table = j === 3 ? 'CUST' : 'LOAN',
        op = ['直取', '日期转换', '直取', '直取', '转大写', '分转元', '分转元'][j]
      const row = [
        id,
        'F' + j,
        sourceName,
        table,
        col,
        op,
        '',
        '',
        ...(j === 0 ? ['CUST', '', 'client_id,org_code', 'id,org'] : ['', '', '', '']),
        j === 5 ? sys + '访谈纪要第四条，月末未偿还本金。' : '',
        '',
        '',
      ]
      if (j === 6 && i === 2) {
        row[5] = ''
        row[12] = '需核实是否应按借据号汇总利息和费用流水。'
      }
      mappings.push(row)
      if (j !== 3 || !i)
        source.push([
          sourceName,
          table,
          col,
          fields[j + 1][3],
          j >= 5 ? 'INTEGER' : j === 1 ? 'CHAR(8)' : fields[j + 1][4],
          '',
          '',
          '',
          '',
        ])
    }
  }
  await call('save', { book, base: 0, note: '访谈初稿' })
  await go('ETL 开发')
  const page = p.locator('.mp')
  await hit('多场景矩阵', page)
  const matrix = p.locator('.mmx')
  await text('3 个场景', matrix)
  await text('4 个系统', matrix)
  await text('汇总线索 1 格', matrix)
  assert.equal(await matrix.locator('.mmx-tile').count(), 21)
  await fit([1440, 1280, 1024, 800, 390, 320])
  await shot('mapping-matrix')
  await hit('来源与边界', matrix)
  await matrix
    .locator('.mmx-range')
    .getByText(/公司业务部/)
    .first()
    .waitFor()
  assert.equal(await matrix.locator('.mmx-range tbody tr').count(), 3)
  await fit()
  await shot('mapping-boundary')
  await hit('字段矩阵', matrix)
  await matrix.getByLabel('筛选矩阵字段').selectOption('汇总线索')
  assert.equal(await matrix.locator('.mmx-tile').count(), 3)
  await hit('ONLINE · fee', matrix)
  await dialog.getByText(/按借据号汇总/).waitFor()
  await fit()
  await hit('返回矩阵', dialog)
  await matrix.getByLabel('筛选矩阵字段').selectOption('全部')
  await matrix.getByLabel('搜索矩阵').fill('balance_fen')
  await hit('SMALL · principal', matrix)
  await dialog.getByText(/小微贷访谈纪要第四条/).waitFor()
  await hit('进入字段设计', dialog)
  await page.locator('.mp-results tr.on').filter({ hasText: 'principal' }).waitFor()
  assert.equal(await page.locator('.mp-results tr.on td').first().innerText(), '14')
  await hit('多场景矩阵', page)
  await hit('批量建场景', matrix)
  const input = dialog.getByLabel('场景ID1')
  await input.evaluate((e) => {
    const d = new DataTransfer()
    d.setData('text/plain', 'CARD\t卡分期\tdata_dt=:day8\t信用卡岗\r\nMORT\t住房按揭\t\t零售业务岗')
    e.dispatchEvent(new ClipboardEvent('paste', { clipboardData: d, bubbles: true, cancelable: true }))
  })
  assert.equal(await dialog.getByLabel('负责人2').inputValue(), '零售业务岗')
  await fit()
  await hit('新增 2 场 · 14 条映射', dialog)
  await text('5 个场景', matrix)
  assert.equal(await matrix.locator('.mmx-tile').count(), 35)
  await page.locator('.mp-tabs button[title="撤销"]').click()
  await text('3 个场景', matrix)
  const waiting = p.waitForEvent('download')
  await hit('导出核对表', matrix)
  const xls = await waiting
  assert.match(xls.suggestedFilename(), /RPT_LOAN.xlsx/)
  const { sheets } = await call('read', {
    name: '场景矩阵.xlsx',
    encoded: readFileSync(await xls.path()).toString('base64'),
  })
  assert.deepEqual(
    sheets.map((s) => s.name),
    ['场景矩阵', '范围与边界', '待核实清单', '工作簿依据'],
  )
  assert(sheets[0].rows[6].join(' ').includes('unpaid_fen'))
  assert(sheets[2].rows.some((r) => r.join('').includes('币种、金额单位')))
  assert.equal(await button('字段矩阵', matrix).count(), 1)
})
