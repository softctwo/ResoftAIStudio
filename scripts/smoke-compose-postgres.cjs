/** Run only with scripts/check-postgres.py --browser against the private test database. */
const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
const { existsSync, readdirSync } = require('node:fs')
const { join } = require('node:path')
const execute = String.raw`
import base64,json,sys,subprocess,zipfile
from pathlib import Path
from server import mapping_excel,compose_practice as lab
root=Path(sys.argv[2])/'engine'
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    c=mapping_excel.read_workbook("contract.xlsx",base64.b64encode(z.read("contract.xlsx")).decode())
    assert [s["name"] for s in c["sheets"]][-2:]==["取数来源","字段组成"]
    assert [len(s["rows"]) for s in c["sheets"]][-2:]==[6,7]
    z.extractall(root)
for i,v in enumerate(lab.inputs(),1):(root/f'source_{i}.csv').write_bytes(v)
for code in ('clean','blocked'):
    if code=='blocked': (root/'source_5.csv').write_bytes(lab.conflicting())
    c=subprocess.run([sys.executable,'run.py','--source-dir','.','--date',lab.DAY,'--out',code],cwd=root,timeout=30)
    assert c.returncode==(2 if code=='blocked' else 0)
    assert (root/code/'contributions.zip').exists()==(code=='clean')
`
run('compose-postgres', async ({ p, dir, dialog, button, hit, text, go, check, fit, shot, assert }) => {
  const socket = process.env.PGHOST || ''
  assert(
    /^\/(?:private\/)?tmp\/rp-pg-[\w-]+$/.test(socket) &&
      process.env.PGUSER === 'rp_runner' &&
      existsSync(join(socket, 'pg', 'postmaster.pid')),
  )
  const python = (code, ...args) => execFileSync('python3', ['-c', code, ...args])
  const practice = join(dir, 'materials')
  python(
    'from server import compose_practice;import zipfile,io,sys;zipfile.ZipFile(io.BytesIO(compose_practice.package())).extractall(sys.argv[1])',
    practice,
  )
  const files = readdirSync(practice)
    .sort()
    .map((s) => join(practice, s))
  await go('ETL 开发')
  await p.locator('.mp input[type=file]').first().setInputFiles(files[1])
  await p.locator('.mp-results').waitFor()
  await hit('组合取数')
  await p.locator('.cp-head input[type=date]').fill('2026-11-30')
  await text('结构检查通过')
  await hit('保存联调版本')
  await hit('确认保存')
  await dialog.waitFor({ state: 'detached' })
  await hit('进入联调')
  await hit('PostgreSQL 工程')
  await text('来源与取数范围', dialog)
  assert.equal(await dialog.locator('.pga-program tbody tr').count(), 5)
  assert.equal(await dialog.locator('.pga-program section span').count(), 6)
  await fit()
  await shot('pc-plan')
  await hit('SQL 预览', dialog)
  await dialog.locator('.pg-editor').waitFor()
  assert((await dialog.locator('.pg-editor').innerText()).includes('GROUP BY'))
  await shot('pc-sql')
  await hit('字段契约', dialog)
  await fit()
  await hit('执行说明', dialog)
  await text('contributions.zip', dialog)
  await check()
  const [download] = await Promise.all([p.waitForEvent('download'), hit('下载 PostgreSQL 工程')])
  python(execute, await download.path(), dir)
  await hit('完成', dialog)
  await dialog.waitFor({ state: 'detached' })
  await hit('绑定源表')
  await hit('批量识别源表', dialog)
  await dialog.getByLabel('批量选择源表').setInputFiles(files.slice(2, 7))
  await text('采用 5 项绑定', dialog)
  await check()
  await hit('采用 5 项绑定', dialog)
  await text('已核对 5 / 5 张源表', dialog)
  await check()
  await hit('开始联调')
  await text('合成夹具通过，只证明规则形状，不能当作项目材料已核对')
  await hit('联调记录')
  await hit('工程回执')
  const receive = async (code) => {
    await hit('登记回执')
    await dialog
      .getByLabel('回执与附件')
      .setInputFiles(
        ['receipt.json', code === 'clean' ? 'output.csv' : 'triage.csv'].map((s) =>
          join(dir, 'engine', code, s),
        ),
      )
    await check()
    await hit('预检回执', dialog)
    await text(code === 'clean' ? '同源一致' : '仅核对附件', dialog)
    await dialog.locator('textarea').fill('在临时测试库独立核对合成案例')
    await check()
    if (code === 'clean') {
      await text('回执中的来源覆盖', dialog)
      assert.equal(await dialog.locator('.pga-receipt tbody tr').count(), 5)
      await dialog.getByText(/已与本地联调逐路核对/).waitFor()
      await fit()
      await dialog.locator('.pga-receipt').evaluate((e) => e.scrollIntoView({ block: 'center' }))
      await shot('pc-preview')
    }
    await hit('确认登记', dialog)
    await dialog.waitFor({ state: 'detached' })
  }
  await p.setViewportSize({ width: 1480, height: 1100 })
  await receive('clean')
  await text('回执中的来源覆盖')
  await p.locator('.pga-receipt').evaluate((e) => e.scrollIntoView({ block: 'center' }))
  await fit()
  await p.getByText('已登记工程回执', { exact: true }).waitFor({ state: 'hidden' })
  await shot('pc-receipt')
  assert(!(await button('发起历史比对').isDisabled()))
  await hit('核对底稿')
  await check()
  const [zip] = await Promise.all([p.waitForEvent('download'), hit('下载底稿')])
  python(
    'from server import mapping_excel;import zipfile,sys,base64;z=zipfile.ZipFile(sys.argv[1]);wb=mapping_excel.read_workbook("review.xlsx",base64.b64encode(z.read("回执核对.xlsx")).decode());assert len(wb["sheets"][2]["rows"][1])==12 and "contributions.zip" not in z.namelist()',
    await zip.path(),
  )
  await receive('blocked')
  await p.locator('.pgr-table').getByText('跨源流水重复').first().waitFor()
  await p.getByText('已登记工程回执', { exact: true }).waitFor({ state: 'hidden' })
  await shot('pc-block')
})
