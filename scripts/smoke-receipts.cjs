/** Run via check-postgres.py --browser, inside its throwaway Unix-socket cluster. */
const scenario = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
const { existsSync } = require('node:fs')
const path = require('node:path')

function returned(zip) {
  const socket = process.env.PGHOST || ''
  if (
    !/^\/(?:private\/)?tmp\/rp-pg-[\w-]+$/.test(socket) ||
    process.env.PGUSER !== 'rp_runner' ||
    !existsSync(path.join(socket, 'pg', 'postmaster.pid'))
  )
    throw Error('Run this scenario with scripts/check-postgres.py --browser')
  const reports = execFileSync(
    'python3',
    [
      '-c',
      String.raw`
from server.extracts import _sample
import base64,json,sys,zipfile,subprocess,tempfile
from pathlib import Path
with tempfile.TemporaryDirectory() as d:
    root=Path(d)
    with zipfile.ZipFile(sys.argv[1]) as z:
        z.extractall(root)
    (root/'inputs').mkdir(exist_ok=True)
    data=[]
    for i in (1,2,0):
        src=_sample(i!=0)[0]
        if i==2: src=src.replace('异常金额'.encode(),b'NA')
        (root/'inputs/source_1.csv').write_bytes(src)
        out=root/('result'+str(i))
        r=subprocess.run([sys.executable,'run.py','--source-dir','inputs','--date','2026-11-30','--out',out.name],cwd=root,stdout=subprocess.PIPE,timeout=25)
        assert r.returncode==(2 if i else 0), r.stdout[:180]
        data.append({p.name:base64.b64encode(p.read_bytes()).decode() for p in out.iterdir() if p.name!='issues.csv'})
    print(json.dumps(data))
`,
      zip,
    ],
    { encoding: 'utf8' },
  )
  return JSON.parse(reports).map((files) =>
    Object.entries(files).map(([name, b]) => ({
      name,
      buffer: Buffer.from(b, 'base64'),
      mimeType: name.endsWith('json') ? 'application/json' : 'text/csv',
    })),
  )
}

scenario('receipts', async ({ p, dialog, button, hit, go, text, assert, check, close, shot, fit }) => {
  await go('ETL 开发')
  await hit('源表联调')
  await hit('保存首个版本')
  await hit('确认保存')
  await dialog.waitFor({ state: 'detached' })
  await p.locator('.ex-scenes tr').filter({ hasText: 'S03' }).click()
  await p.locator('.ex-flow').getByText('T_LEDGER', { exact: true }).waitFor()
  await hit('PostgreSQL 工程')
  await dialog.locator('.pg-editor').waitFor()
  await check()
  const [download] = await Promise.all([p.waitForEvent('download'), hit('下载 PostgreSQL 工程')])
  const [blocked, external, matched] = returned(await download.path())
  await hit('完成')
  await dialog.waitFor({ state: 'detached' })
  await hit('绑定源表')
  await hit('载入异常样例')
  await p.locator('.bw-sample').waitFor()
  await check()
  await hit('开始联调')
  await text('3 项异常，已拦截输出')
  await hit('联调记录')
  await hit('工程回执')
  await text('归档 PostgreSQL 执行结果')
  await fit()
  let uploads = 0
  p.on('request', (r) => {
    if (r.url().includes('/batches/upload?')) uploads++
  })
  async function importFiles(files, status) {
    await hit('登记回执')
    const file = dialog.getByLabel('回执与附件')
    if (files === blocked && status) {
      await file.setInputFiles([
        blocked.find((f) => f.name.endsWith('json')),
        matched.find((f) => f.name.endsWith('csv')),
      ])
      await check()
      await hit('预检回执')
      await dialog.getByText(/本次未上传附件/).waitFor()
      assert.equal(uploads, 0)
    }
    await file.setInputFiles(files)
    await check()
    await hit('预检回执')
    if (status) {
      await text(status, dialog)
      await dialog.locator('textarea').fill('联调验证区 · 交接人与文件来源已核对')
      await check()
      if (files === blocked) {
        await fit()
        await shot('receipt-import')
      }
      await hit('确认登记', dialog)
    }
    await dialog.waitFor({ state: 'detached' })
  }
  await importFiles(blocked, '同源一致')
  await p
    .locator('.pgr-table')
    .getByText(/沿用联调/)
    .first()
    .waitFor()
  assert.equal(await p.locator('.pgr-table tbody tr').count(), 2)
  assert.equal(await p.locator('.pgr-table input:enabled').count(), 0)
  await fit()
  await shot('receipt')
  await hit('核对底稿')
  await check()
  const [review] = await Promise.all([p.waitForEvent('download'), hit('下载底稿')])
  execFileSync('python3', [
    '-c',
    'import sys, zipfile; z=zipfile.ZipFile(sys.argv[1]);assert set(z.namelist())=={"receipt.json","triage.csv","回执核对.xlsx","SHA256SUMS"}',
    await review.path(),
  ])
  await importFiles(blocked)
  assert.equal(uploads, 1)
  assert.equal(await p.locator('.pgr-records button').count(), 1)
  await importFiles(external, '仅核对附件')
  await p.getByLabel('选择本页待登记分组').check()
  await hit('登记问题 · 2')
  await dialog.getByLabel('问题分类').selectOption('产品问题')
  await dialog.getByLabel('责任人').fill('回执测试员')
  await hit('确认登记 2 项')
  await p.locator('.pgr-table').getByText('回执测试员', { exact: true }).first().waitFor()
  await go('问题台账')
  await hit('更多筛选')
  await p.getByLabel('问题来源').selectOption('pg')
  await p.locator('.cs-source').filter({ hasText: '工程回执' }).nth(3).waitFor()
  assert.equal(await p.locator('.cs-source').filter({ hasText: '工程回执' }).count(), 4)
  await p.locator('.cs-source').filter({ hasText: '工程回执' }).first().click()
  await p.locator('.pgr-table').waitFor()
  await importFiles(matched, '仅核对附件')
  await p.locator('.pgr-forward').waitFor()
  await p.locator('.pgr-detail .pgr-proof summary').click()
  await fit()
  await shot('receipt-passed')
  assert(!(await button('发起历史比对').isDisabled()))
  await hit('发起历史比对')
  await p.locator('.bw-sample').first().waitFor()
  await close()
})
