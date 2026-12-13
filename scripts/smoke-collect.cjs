const scenario = require('./scenario.cjs')
const { PGlite } = require('@electric-sql/pglite')
const { execFileSync } = require('node:child_process')

async function run(sql) {
  const db = new PGlite()
  try {
    await db.exec(
      "CREATE TABLE t_ledger(acct_no VARCHAR(32),biz_date DATE,balance_fen DECIMAL(18,0),branch_no CHAR(6),ccy CHAR(3),PRIMARY KEY(acct_no,biz_date)); CREATE TABLE t_cust(cust_id VARCHAR(32) PRIMARY KEY, name varchar(100));CREATE TABLE t_addr(cust_id VARCHAR(32),addr varchar(260));INSERT INTO t_cust VALUES('TEST-ONLY','SAMPLE_VALUE');",
    )
    await db.exec('BEGIN READ ONLY;')
    const { rows } = await db.query(sql)
    await db.exec('ROLLBACK;')
    if (rows.length !== 9 || JSON.stringify(rows).includes('SAMPLE_VALUE')) throw Error('确认回收范围')
    const csv = [Object.keys(rows[0]), ...rows.map(Object.values)]
      .map((row) => row.map((v) => '"' + String(v).replaceAll('"', '""') + '"').join(','))
      .join('\r\n')
    return { name: 'catalog.csv', mimeType: 'text/csv', buffer: Buffer.from(csv) }
  } finally {
    await db.close()
  }
}

scenario('collect', async ({ p, button, dialog, hit, go, text, check, close, shot, fit, assert }) => {
  await go('ETL 开发')
  await hit('保存版本')
  await hit('确认保存')
  await dialog.waitFor({ state: 'detached' })
  await go('项目资产')
  await hit('采集任务')
  await dialog.getByLabel('源系统', { exact: true }).fill('核心')
  await dialog.getByLabel('库或模式').fill('public')
  await hit('从字典和映射补齐')
  await dialog.locator('.gc-alert').waitFor()
  await hit('转小写')
  assert((await dialog.locator('textarea').inputValue()).includes('t_ledger'))
  await fit()
  await shot('collect-draft')
  await hit('预览采集 SQL')
  await dialog.locator('pre').waitFor()
  assert(await button('登记采集单').isDisabled())
  await check()
  await fit()
  await shot('collect-preview')
  await hit('登记采集单')
  await hit('导出采集包')
  await check()
  const [file] = await Promise.all([p.waitForEvent('download'), hit('下载采集包')])
  const sql = execFileSync(
    'python3',
    [
      '-c',
      'import sys,zipfile;print(zipfile.ZipFile(sys.argv[1]).read("metadata.sql").decode(),end="")',
      await file.path(),
    ],
    { encoding: 'utf-8' },
  )
  assert.equal(await dialog.locator('pre').textContent(), sql)
  const data = await run(sql)
  await hit('回收验收')
  await dialog.locator('input[type=file]').setInputFiles(data)
  await hit('核验回传')
  await dialog.locator('.md-preview').waitFor()
  assert(await button('验收回传').isDisabled())
  await check()
  await fit()
  await shot('collect-intake')
  await hit('验收回传')
  await dialog.locator('.gc-proof').waitFor()
  await fit()
  await shot('collect')
  await hit('登记缺口')
  await dialog.getByLabel('核查责任人').fill('联调负责人')
  await hit('确认登记问题')
  await dialog.locator('.gc-proof').filter({ hasText: '待处理' }).waitFor()
  await hit('验收底稿')
  await check()
  const [report] = await Promise.all([p.waitForEvent('download'), hit('下载验收底稿')])
  assert(report.suggestedFilename().startsWith('receipt-'))
  await hit('查看字典 V1')
  await dialog.waitFor({ state: 'detached' })
  await p.locator('.md-defs tbody tr').first().waitFor()
  await hit('归档依据')
  await p.getByRole('button', { name: /查看采集单/ }).click()
  await dialog.locator('.gc-proof').waitFor()
  await close()
  await go('问题台账')
  await p.locator('.cs-source').filter({ hasText: '采集缺口' }).first().click()
  await dialog.locator('.gc-proof').filter({ hasText: '待处理' }).waitFor()
  await hit('新建采集')
  await hit('从字典和映射补齐')
  await dialog.locator('.gc-alert').waitFor()
  await hit('转小写')
  await hit('预览采集 SQL')
  await dialog.locator('pre').waitFor()
  await check()
  await hit('登记采集单')
  await hit('取消任务')
  await dialog.getByLabel('取消原因').fill('采集周期调整')
  await hit('确认取消任务')
  await text('已取消采集')
  await close()
})
