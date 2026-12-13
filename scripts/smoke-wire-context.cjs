/** Distinguish the same drawdown in two branches using file, branch, agreement and row coordinates. */
const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
run('wire-context', async ({ p, dialog, hit, go, check, text, close, fit, shot, assert }) => {
  const [input, flat] = JSON.parse(
    execFileSync(
      'python3',
      [
        '-c',
        'import json; from server.test_wire_context import SRC, HEADER, BASE; print(json.dumps([SRC,HEADER+"\\n"+BASE]))',
      ],
      { encoding: 'utf8' },
    ),
  )
  await go('交付批次')
  await hit('报文比对')
  await dialog.locator('.wm-meta input').first().fill('机构合同与逐笔借据 · 合成练习')
  await dialog.locator('.wm-meta input[type=date]').fill('2026-11-30')
  const upload = async (side, name, src) => {
    await dialog
      .getByLabel('导入' + side + '报文')
      .setInputFiles({ name, mimeType: 'application/octet-stream', buffer: Buffer.from(src) })
    await dialog
      .locator('.wm-source')
      .nth(side === '本次' ? 0 : 1)
      .locator('.wm-file')
      .waitFor()
  }
  await upload('本次', '机构与合同.xml', input)
  await upload('基准', '历史借据.csv', flat)
  await dialog.getByLabel('本次 XML 记录路径').selectOption('/F/Office/Agreement/R')
  await dialog.getByLabel('本次 XML 报告日').selectOption('/F/@day')
  await dialog.getByLabel('本次 XML 声明笔数').selectOption('/F/N')
  await dialog.locator('.wx-parents summary').click()
  for (const path of ['@unit', 'Name', 'Agreement/@contract']) {
    await dialog.getByLabel('本次上级 /F/Office/' + path, { exact: true }).check()
  }
  assert.equal(await dialog.locator('.wx-options input:checked').count(), 3)
  await text('另取上级 3 列', dialog)
  await fit()
  await shot('xml-parent-selection')
  await hit('识别字段', dialog)
  for (const [i, method] of ['key', 'money', 'key', 'text', 'key'].entries()) {
    await dialog.getByLabel('比较方式 ' + (i + 1), { exact: true }).selectOption(method)
  }
  await text('上级 · /F/Office/Agreement/@contract', dialog)
  await fit()
  await shot('xml-parent-columns')
  await hit('预检业务键', dialog)
  await text('3 列业务键', dialog)
  await check()
  await hit('提交报文比对')
  await text('业务键明细')
  await hit('报文字段')
  await text('共 2 处')
  await p.locator('.wm-panel tbody tr').filter({ hasText: '002' }).getByText('本次 XML 定位').first().click()
  await text('记录 4 / 4', dialog)
  await text('"002"', dialog)
  await text('"二部"', dialog)
  await text('取自上级 /F/Office/Agreement', dialog)
  await fit()
  await shot('xml-parent-origin')
  await close()
  await hit('导入复测')
  await upload('本次', '借据确认.xml', input.replace('>101<', '>100<').replace('>39<', '>40<'))
  await dialog
    .locator('select[aria-label="本次已有文件"] option:checked')
    .filter({ hasText: '借据确认.xml' })
    .waitFor({ state: 'attached' })
  assert.equal(await dialog.locator('.wx-parents').count(), 0)
  await hit('识别字段', dialog)
  await text('上级 · /F/Office/@unit', dialog)
  assert(await dialog.getByLabel('比较方式 3', { exact: true }).isDisabled())
  await hit('预检业务键', dialog)
  await text('排除 0 列')
  await check()
  await hit('提交报文复测', dialog)
  await text('业务键明细')
  await hit('报文字段')
  await text('当前范围内没有此类字段异常')
})
