const exercise = require('./scenario.cjs')
const multiTrial = require('./trial-fixture.cjs')
const { execFileSync } = require('node:child_process')
exercise('trial-supplement', async (ui) => {
  const { dialog, shot, assert, text, fit, button } = ui
  const { take, pick, download, original, prepare, execute } = await multiTrial(ui)
  await prepare(original)
  await take('验算业务样例')
  await pick('载入合成样例')
  await text('业务预期', dialog)
  await execute('通过')
  const originalFile = await download('样例 Excel')
  await pick('检查样例检出能力')
  await text('基准复现通过', dialog)
  await pick('准备补测样例')
  await text('把新样例加到原文件中', dialog)
  const toggles = dialog.locator('.tx-pick input')
  assert.equal(await toggles.count(), 2)
  assert.equal(
    await dialog
      .locator('.tx-pick label')
      .first()
      .evaluate((v) => getComputedStyle(v).flexDirection),
    'row',
  )
  assert(await button('下载补测工作簿', dialog).isDisabled())
  await toggles.first().uncheck()
  await pick('匹配补测输入')
  await text('可追加 1 笔', dialog)
  await toggles.first().check()
  assert(await button('下载补测工作簿', dialog).isDisabled())
  await pick('匹配补测输入')
  await text('可追加 2 笔', dialog)
  await text('K8', dialog)
  await text('L5', dialog)
  assert.equal(await dialog.locator('tr[data-trigger=true]').count(), 2)
  await fit()
  await shot('supplement-plan')
  const input = await download('下载补测工作簿')
  const answer = execFileSync(
    'python3',
    [
      '-c',
      'import sys;from server.test_trial_seed import business_return;sys.stdout.buffer.write(business_return(sys.stdin.buffer.read()))',
    ],
    { input },
  )
  await pick('返回检出检查')
  await pick('返回验算底稿')
  await pick('新一轮验算')
  await dialog.getByLabel('导入业务样例文件').setInputFiles({
    name: '独立补测回签.xlsx',
    mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    buffer: answer,
  })
  await dialog.getByText('保留 6 笔原输入和预期', { exact: false }).first().waitFor()
  await execute('通过')
  assert.equal(await dialog.getByLabel('查看验算轮次').locator('option').count(), 2)
  await pick('检查样例检出能力')
  await text('基准复现通过', dialog)
  await text('14', dialog.locator('.tp-states'))
  await text('0', dialog.locator('.tp-states'))
  assert.equal(await button('准备补测样例', dialog).count(), 0)
  await dialog.locator('.ts-cases button').filter({ hasText: '漏掉 cust_id' }).click()
  await text('预期格 K8', dialog)
  await fit()
  await shot('supplement-check')

  await pick('返回验算底稿')
  await pick('新一轮验算')
  const flat = execFileSync(
    'python3',
    [
      '-c',
      [
        'import sys',
        'from server.test_meeting_trials import read',
        'from server.mapping_excel import write_workbook',
        'book=read(sys.stdin.buffer.read())',
        "sector=book[3]['rows'][2]",
        "assert sector[0]=='SECTOR'",
        'sector[4:]=[v.strip() for v in sector[4:]]',
        'sys.stdout.buffer.write(write_workbook(book))',
      ].join('\n'),
    ],
    { input: originalFile },
  )
  const transfer = async (buffer) => {
    await dialog.getByLabel('导入业务样例文件').setInputFiles({
      name: '维表样例.xlsx',
      mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      buffer,
    })
    await text('业务预期', dialog)
  }
  await transfer(flat)
  await execute('通过')
  await pick('检查样例检出能力')
  await pick('准备补测样例')
  await pick('匹配补测输入')
  await text('可追加 3 笔', dialog)
  await text('新增 B03', dialog)
  await dialog.getByText('新增 B03').scrollIntoViewIfNeeded()
  await fit()
  await shot('supplement-child')
  const advanced = await download('下载补测工作簿')
  const back = execFileSync(
    'python3',
    [
      '-c',
      'import sys;from server.test_trial_seed import business_return;sys.stdout.buffer.write(business_return(sys.stdin.buffer.read()))',
    ],
    { input: advanced },
  )
  await pick('返回检出检查')
  await pick('返回验算底稿')
  await pick('新一轮验算')
  await transfer(back)
  await dialog.getByText('新增关联行 关联输入1 · B03', { exact: false }).first().waitFor()
  await execute('通过')
  await pick('检查样例检出能力')
  await text('14', dialog.locator('.tp-states'))
  await text('0', dialog.locator('.tp-states'))
})
