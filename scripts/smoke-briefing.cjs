/** A real XLSX round trip starting with an empty transcript. */
const exercise = require('./scenario.cjs')
const fs = require('node:fs')
const { execFileSync } = require('node:child_process')
exercise('briefing', async ({ p, go, hit, fit, text, button, check, close, dialog, shot, assert }) => {
  await go('需求访谈')
  const desk = p.locator('main .mt-work').first()
  const take = (s) => hit(s, desk)
  const pick = (s) => hit(s, dialog)
  await take('多源示例')
  await desk.getByLabel('业务原话').fill('')
  await take('生成访谈提纲')
  await text('记录粒度', dialog.locator('.bf-ask'))
  await dialog.getByRole('button', { name: /Q010.*本金余额/ }).click()
  await text('ODS_LOAN.PRIN_FEN', dialog)
  await text('单位待核', dialog.locator('.bf-tags'))
  await fit()
  await shot('brief-preview')
  await pick('保存提纲')
  await text('提纲已保存，可记录或回收答复', dialog)
  await dialog.getByLabel('会议时长').selectOption('15')
  await dialog.getByLabel('访谈重点').selectOption('来源与关联')
  await pick('重排议程')
  await text('已按所选时间重排，可在「本次」查看顺序', dialog)
  await dialog.getByLabel('岗位范围').selectOption('业务负责人')
  const started = p.waitForEvent('download')
  await pick('下载业务负责人 · 6 题')
  const file = await started
  const bytes = fs.readFileSync(await file.path())
  const filled = execFileSync(
    process.env.PYTHON || 'python3',
    [
      '-c',
      `
from server import mapping_excel as excel
import base64,sys
forms=excel.read_workbook("brief.xlsx",base64.b64encode(sys.stdin.buffer.read()).decode())["sheets"]
assert "PRIN_FEN" not in str(forms)
rows=forms[1]["rows"]
answers={"Q001":"每个报告日按机构、借据号唯一","Q002":"只取自营贷款","Q010":"取自 ODS_LOAN.PRIN_FEN，分转元。"}
for row in rows[1:]:
 if row[0] in answers: row[4:9]=["已答复",answers[row[0]],"张甲","2026-01-05","编号-177"]
sys.stdout.buffer.write(excel.write_workbook(forms))
`,
    ],
    { input: bytes },
  )
  await dialog.getByRole('button', { name: /Q010.*本金余额/ }).click()
  await dialog.getByLabel('答复原文').fill('请数据经理核实来源单位和小数位')
  await pick('需补证')
  await dialog.getByLabel('答复人', { exact: true }).fill('数据甲')
  await dialog.getByLabel('依据编号', { exact: true }).fill('现场记录-04')
  await fit()
  await shot('brief-collect')
  await pick('保存并下一题')
  await text('Q010 已保存到 R2', dialog)
  const feed = () =>
    dialog
      .getByLabel('上传会前答复')
      .setInputFiles({
        name: '会前答复.xlsx',
        buffer: filled,
        mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      })
  await feed()
  await text('回收核对 · 业务负责人', dialog)
  const conflict = dialog.getByLabel('采纳 Q010')
  assert.equal(await conflict.isChecked(), false)
  await fit()
  await shot('brief-conflict')
  await check(dialog.locator('.modal-footer'))
  await pick('回收 2 题')
  await text('已回收 2 题 · R3', dialog)
  await feed()
  await text('相同 2', dialog)
  await conflict.check()
  await check(dialog.locator('.modal-footer'))
  await pick('回收 1 题')
  await text('已回收 1 题 · R4', dialog)
  await dialog.getByLabel('提纲版本').selectOption({ index: 2 })
  await text('回到最新版', dialog)
  assert.equal(await button('回收 Excel', dialog).count(), 0)
  await pick('回到最新版')
  await pick('整理为访谈')
  await text('核对带入访谈的内容', dialog)
  await fit()
  await shot('brief-ready')
  await check(dialog.locator('.modal-footer'))
  await pick('转为访谈草稿')
  await button('继续编辑', desk).waitFor()
  await take('会前提纲')
  await text('已转草稿', dialog)
  await dialog.locator('.bf-register button').first().click()
  await text('查看访谈草稿', dialog)
  await close()
  await go('工作台')
  await hit('搜索项目与知识')
  await dialog.getByLabel('搜索项目').fill('会前提纲')
  await dialog.locator('.wl-rows button').filter({ hasText: '会前提纲' }).first().click()
  await text('查看访谈草稿', dialog)
  await pick('查看访谈草稿')
  await button('继续编辑', desk).waitFor()
  p.once('dialog', (x) => x.dismiss())
  await take('继续编辑')
  await take('逐项核实')
  await desk.locator('.mt-target-list button').filter({ hasText: 'BALANCE' }).click()
  assert.equal(
    await desk.locator('.mt-decision').getByLabel('加工方式', { exact: false }).first().inputValue(),
    '分转元',
  )
  assert.equal(await desk.locator('.mt-decision input[type=checkbox]').isChecked(), false)
  await fit()
})
