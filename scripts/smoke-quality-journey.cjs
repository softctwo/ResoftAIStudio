/** Exercise the real workbook, five independent streams and cell proof using only synthetic loans. */
const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
const { join } = require('node:path')
const { readdirSync } = require('node:fs')
run('quality-journey', async ({ p, dir, dialog, hit, go, text, assert, check, shot, fit }) => {
  const python = process.platform === 'win32' ? 'python' : 'python3'
  const take = (s) => hit(s, dialog)
  await p.setViewportSize({ width: 1600, height: 1160 })
  await go('ETL 开发')
  await hit('组合取数')
  const practice = join(dir, 'practice')
  execFileSync(python, [
    '-c',
    'import zipfile,sys; z=zipfile.ZipFile(sys.argv[1]); assert z.testzip() is None; z.extractall(sys.argv[2])',
    'docs/RegPilot-Composition-Practice.zip',
    practice,
  ])
  const file = (i) =>
    join(
      practice,
      readdirSync(practice).find((s) => s.startsWith('0' + i + '-')),
    )
  await p.locator('.mp input[type=file]').first().setInputFiles(file(1))
  await p.locator('.mp-results').waitFor()
  await hit('组合取数')
  await p.locator('.cp-head input[type=date]').fill('2026-11-30')
  await text('结构检查通过')
  assert.equal(await p.locator('.cp-route tbody tr').count(), 5)
  assert.equal(await p.locator('.cp-parts tbody tr').count(), 3)
  await hit('保存联调版本')
  await take('确认保存')
  await p.locator('dialog').waitFor({ state: 'detached' })
  await p.getByText('工作簿已归档至 V1，下载作业或导出工程前须由另一复核身份确认', { exact: true }).waitFor({
    state: 'hidden',
  })
  await text('结构检查通过')

  await hit('进入联调')
  await hit('绑定源表')
  await take('批量识别源表')
  await dialog.getByLabel('批量选择源表').setInputFiles([file(2), file(3), file(4), file(5), file(6)])
  await check()
  await take('采用 5 项绑定')
  await text('已核对 5 / 5 张源表', dialog)
  await check()
  await take('开始联调')
  await text('合成夹具通过，只证明规则形状，不能当作项目材料已核对')
  await text('2002.00')

  await fit()
  const fs = require('node:fs')
  const panel = p.locator('.qa-panel')
  let prev = ''
  async function selectTest(retest) {
    await go('数据测试')
    await hit(retest ? '发起复测' : '新建单表测试')
    await dialog
      .getByRole('button', { name: /项目材料 · [1-9]/ })
      .first()
      .click()
    const opts = dialog.getByLabel('待测明细项目材料')
    const outputs = opts.locator('option').filter({ hasText: 'ETL-RPT_CUSTOMER_LOAN-V1' })
    const items = await outputs.allTextContents()
    assert.equal(items.length, retest ? 2 : 1)
    const idx = items.findIndex((s) => s !== prev)
    const value = await outputs.nth(idx).getAttribute('value')
    prev = items[idx]
    await opts.selectOption(value)
    await text('2002.00', dialog)
    if (!retest) {
      await dialog.getByLabel('计划名称').fill('信贷日终')
      await take('检查规则')
      for (const k of ['org_id', 'customer', 'as_of', 'ccy'])
        await dialog.getByLabel('加入业务键').selectOption(k)
      const addRule = async (n, name, check, arg) => {
        await take('添加规则')
        await dialog.getByLabel('规则编号 ' + n).fill('QA-L0' + n)
        await dialog.getByLabel('检查字段 ' + n).selectOption(name)
        await dialog.getByLabel('检查项 ' + n).selectOption(check)
        if (arg) await dialog.getByLabel('参数 ' + n).fill(arg)
        await dialog.getByLabel('口径说明 ' + n).fill('合成样本核对' + n)
      }
      await addRule(1, 'principal', 'range', '0|3000')
      await addRule(2, 'loan_count', 'range', '0|12')
      await addRule(3, 'principal', 'nonnegative')
    } else {
      await take('锁定口径')
    }
    await take('预检计划')
    await text('表头和 3 条规则预检通过', dialog)
    if (retest) await shot('qa-journey-confirm')
    await check()
    await take(retest ? '开始复测' : '开始测试')
    await text('共 0 项异常', panel)
  }
  await selectTest(false)
  await fit()
  await go('ETL 开发')
  await hit('源表联调')
  await hit('换源复测')
  await dialog.locator('.ex-table-tabs button').filter({ hasText: 'CREDIT' }).click()
  const revised = fs
    .readFileSync(file(4), 'utf-8')
    .replace('"10101"', '"22601"')
    .replace('"20202"', '"7702"')
    .split('\n')
  ;[revised[1], revised[2]] = [revised[2], revised[1]]
  await dialog
    .locator('input[type=file]')
    .first()
    .setInputFiles({
      name: '04-CREDIT-R2.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from(revised.join('\n')),
    })
  await dialog
    .getByText(/04-CREDIT-R2.csv/)
    .first()
    .waitFor()
  await take('核验其余绑定')
  await text('已核对 5 / 5 张源表', dialog)
  await check()
  await take('开始联调')
  await p.locator('dialog[open]').waitFor({ state: 'detached' })
  await text('合成夹具通过，只证明规则形状，不能当作项目材料已核对')
  await text('2002.00')
  await selectTest(true)
  await hit('核对组成变化', panel)
  await text('筛选到 1 项 · 内部底稿含全部线索', panel)
  await hit('查看变动', panel)
  await text('已检查 · 未命中', dialog)
  await take('逐笔对照')
  await text('6 项中 2 项有变化', dialog)
  await text('筛选结果 2 项', dialog)
  await text('+125 元', dialog)
  await text('-125 元', dialog)
  await fit()
  await shot('qa-journey-final')
  await check(dialog)
  const download = p.waitForEvent('download')
  await hit('导出全部 6 项', dialog)
  const f = await download
  assert(!(await f.failure()))
  execFileSync(python, [
    '-c',
    String.raw`
import sys,json,base64,zipfile
from pathlib import Path
from server import mapping_excel
path=Path(sys.argv[1])
with zipfile.ZipFile(path) as z:assert z.testzip() is None
book=mapping_excel.read_workbook("QA.xlsx",base64.b64encode(path.read_bytes()).decode("ascii"))
sheets={s["name"]:s["rows"] for s in book["sheets"]}
assert len(sheets)==5
info=dict(sheets["核对范围"][1:])
assert info["上轮 R1 送测"]==info["本轮 R2 送测"]=="2002.00"
assert info["上轮 R1 检查"]==info["本轮 R2 检查"]=="已检查 · 未命中"
assert info["相互抵消"]=="125" and info["贡献净变动"]=="0"
rows=sheets["逐笔对照"][1:]
assert len(rows)==6
assert [(json.loads(r[1])[1],r[4],r[8],r[-1]) for r in rows[:2]]==[("K01","2","3","125"),("K02","3","2","-125")]
assert all(r[0]=="未变" and r[-1]=="0" for r in rows[2:])
evidence=sheets["归档证据"][1:]
a,b=(r for r in evidence if r[1]=="送测文件")
assert a[3]!=b[3] and len(a[-1])==64 and a[-1]==b[-1]
a,b=(r for r in evidence if r[1]=="联调")
assert a[3]!=b[3] and a[-1]!=b[-1]
a,b=(r for r in evidence if r[1]=="工作簿")
assert a[-1]==b[-1]
`,
    await f.path(),
  ])
  console.log('Both tests had 0 hits, 1 changed composition, 2 shifted records (+125 and -125), downloaded.')
})
