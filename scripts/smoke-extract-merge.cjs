const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
run('extract-merge', async ({ p, server, go, hit, dialog, text, button, check, shot, fit, assert }) => {
  const take = (name) => hit(name, dialog)
  await p.locator('.project-switch').click()
  await hit('新建项目')
  await p.getByPlaceholder('输入银行与项目名称').fill('贷款余额 · 跨场景核对')
  await hit('创建项目')
  await p.locator('.project-switch').filter({ hasText: '贷款余额 · 跨场景核对' }).waitFor()
  const project = await p.evaluate(() => localStorage.getItem('project'))
  const call = async (path, body) => {
    const r = await p.request.post(server.url + '/api/' + path, {
      data: { actor: '测试实施', project, ...body },
    })
    if (!r.ok()) throw Error(path + ' ' + (await r.text()))
    return r
  }
  const zip = await (await call('extract', { op: 'groupLab' })).body()
  const files = JSON.parse(
    execFileSync(
      process.platform === 'win32' ? 'python' : 'python3',
      [
        '-c',
        String.raw`
import base64,io,sys,json,zipfile
with zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())) as z:
 print(json.dumps({int(k[:2]):base64.b64encode(z.read(k)).decode() for k in z.namelist()}))
`,
      ],
      { input: zip, encoding: 'utf8' },
    ),
  )
  const book = await (await call('mapping/read', { name: '贷款余额.xlsx', encoded: files[1] })).json()
  await call('mapping/save', {
    book: { name: '贷款余额.xlsx', sheets: book.sheets },
    base: 0,
    note: '测试两类贷款',
  })
  await go('ETL 开发')
  await hit('源表联调')
  await p.getByLabel('联调报送日').fill('2026-11-30')
  const file = (k, name) => ({ name, mimeType: 'text/csv', buffer: Buffer.from(files[k], 'base64') })
  async function apply(k) {
    await hit('批量联调')
    await take('选入筛选结果 · 2 场')
    await take('合并来源 · 2 场')
    await dialog.getByLabel('上传T_LEDGER材料').setInputFiles(file(k, '月末贷款总账.csv'))
    await dialog.locator('.bw-sample').waitFor()
    await take('预检整组来源')
    await dialog.getByLabel('取数依据').fill('核实 A 类自营与 B 类代理贷款，按同一月末取数')
    await check()
    await take('按序执行 2 场')
    await dialog.getByText(/完整装载 1 次，复用组内只读数据 1 次/).waitFor()
    await take('跨场景核对与合并送测')
    await take('核对主键与覆盖')
    await dialog.locator('.em-details tbody tr').first().waitFor()
  }
  await apply(7)
  await text('拦截送测 · 1 组重复主键，涉及 2 笔输出', dialog)
  assert.equal(await dialog.locator('.em-details tbody tr').count(), 2)
  assert((await dialog.locator('td.em-diff').count()) >= 2)
  assert.equal(await button('复核送测范围', dialog).count(), 0)
  await fit([1440, 1280, 1024, 800, 390, 320])
  await shot('extract-merge-blocked')
  await dialog.locator('.em-counts button').filter({ hasText: '未取源行' }).click()
  await dialog.locator('.em-values').filter({ hasText: '000011' }).waitFor()
  await take('导出核对底稿')
  const download = p.waitForEvent('download')
  await take('确认内部导出')
  assert.match((await download).suggestedFilename(), /^RegPilot-Merge-.*[.]zip$/)
  await take('返回联调组')
  await take('完成')
  await apply(3)
  await text('未发现重复主键 · 12 笔待复核', dialog)
  await take('复核送测范围')
  assert(await button('生成合并送测材料', dialog).isDisabled())
  await dialog.getByLabel('送测依据').fill('核实各六笔贷款，范围完整，无重号及未取记录。')
  await take('生成合并送测材料')
  await button('比对历史报送', dialog).waitFor()
  await fit()
  await shot('extract-merge-ready')
  await take('比对历史报送')
  await dialog.getByLabel('上传基准材料').setInputFiles(file(4, '历史报送.csv'))
  await dialog.locator('.bw-sample').nth(1).waitFor()
  await take('下一步')
  assert.equal(await dialog.getByLabel('本次业务主键1').inputValue(), 'account_id')
  assert.equal(await dialog.getByLabel('本次业务主键2').inputValue(), 'as_of')
  assert.equal(await dialog.getByLabel('基准业务主键2').inputValue(), 'as_of')
  await take('下一步')
  await check()
  await take('开始核对')
  await text('导出交付包')
  assert.equal(await p.locator('dialog.eg-box[open]').count(), 0)
  await p.locator('.bc-evidence').getByText('000008', { exact: false }).first().waitFor()
  await hit('追溯取数行')
  await dialog.locator('tr.eg-on').filter({ hasText: '812636' }).waitFor()
  await text('第 12 行', dialog)
  await text('分转元', dialog)
  await dialog.locator('.em-path').filter({ hasText: 'LOAN_B' }).waitFor()
  await fit([1440, 1280, 1024, 800, 390, 320])
  await shot('extract-trace')
  await dialog.getByLabel('筛选取数列').fill('balance')
  assert.equal(await dialog.locator('tbody tr').count(), 1)
  await take('返回差异证据')
  await hit('材料与口径')
  await take('追溯跨场景合并')
  await text('追溯合并送测依据', dialog)
  await dialog.locator('.em-details tbody tr').first().waitFor()
  assert.equal(await dialog.locator('.em-details tbody tr').count(), 12)
  assert.equal(await button('比对历史报送', dialog).count(), 0)
  await dialog.getByLabel('定位合并序号').fill('8')
  await take('定位')
  await dialog.locator('.em-details tr.eg-on').filter({ hasText: '000008' }).waitFor()
  await fit()
  await shot('extract-merge-trace')
  await take('返回批次依据')
})
