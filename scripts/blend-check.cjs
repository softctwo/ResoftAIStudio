const { execFileSync } = require('node:child_process')
const { join } = require('node:path')
module.exports = async function ({
  p,
  dialog,
  practice,
  python,
  click,
  button,
  text,
  assert,
  fit,
  shot,
  act,
  dir,
}) {
  const controls = join(dir, 'blind')
  execFileSync(python, ['-m', 'zipfile', '-e', 'docs/RegPilot-Blend-Controls.zip', controls])
  const download = async (name, kind) => {
    const waiting = p.waitForEvent('download')
    await click(name)
    const file = await waiting
    assert.match(file.suggestedFilename(), /\.xlsx$/)
    const path = join(dir, kind + '.xlsx')
    await file.saveAs(path)
    execFileSync(python, [
      '-c',
      'from zipfile import ZipFile;import sys;z=ZipFile(sys.argv[1]);assert z.testzip() is None;assert all(b"1258.97" not in z.read(n) for n in z.namelist())',
      path,
    ])
  }
  await click('组合核验')
  await dialog.getByLabel('组合核验报告日').fill('2026-11-30')
  await click('核对样本列')
  await dialog.getByLabel('组合核验依据').fill('合成演练 · 分户分渠道借据凭据 S02 · 访谈 A-11')
  await download('下载凭据模板', 'control')
  const put = async (label, path, file) => {
    await dialog.getByLabel('上传' + label).setInputFiles(join(path, file))
    await text(file, dialog)
  }
  const sources = [
    ['BASE', '统一授信', 'CUSTOMER_SCOPE'],
    ['A01', '客户主数据', 'CLIENT'],
    ['D01', '小微贷系统', 'LOAN'],
    ['D02', '信贷系统', 'LOAN'],
    ['D03', '网贷系统', 'LOAN'],
  ]
  for (const [alias, name, physical] of sources)
    await put(alias + ' · ' + name + ' / ' + physical, join(practice, '03-快照'), name + '.csv')
  const submit = async (file) => {
    await put('独立凭据', controls, file + '.csv')
    assert(await button('试算并核验', dialog).isDisabled())
    await dialog.getByRole('checkbox').check()
    if (file.startsWith('02')) {
      await fit([1440, 1024, 800, 390, 320])
      await shot('blend-control')
    }
    await click('试算并核验')
  }
  await submit('02-两路差额抵消')
  await text('分路抵消', dialog)
  const content = await dialog.locator('.bck-results').innerText()
  assert.match(content, /主表 2 行 · 凭据 5 行 · D01、D02/)
  assert.match(content, /来源首行 2 · 2 笔/)
  assert.equal(await button('带入待评方案', dialog).count(), 0)
  await fit()
  const size = p.viewportSize()
  await p.setViewportSize({ width: 1440, height: 1500 })
  await shot('blend-offset')
  await p.setViewportSize(size)
  await click('整理核实问题')
  await dialog.locator('.csp-advice').waitFor()
  assert.match(await dialog.locator('.csp-advice').innerText(), /分路抵消/)
  await fit()
  await shot('blend-check-advice')
  await download('导出核验底稿', 'evidence')
  await click('另核样本')
  await submit('01-分路独立凭据')
  await text('合计与分路相符', dialog)
  const id = await dialog.getByLabel('组合核验记录').inputValue()
  assert(id)
  await fit()
  await p.setViewportSize({ width: 1440, height: 1480 })
  await shot('blend-verified')
  await p.setViewportSize(size)
  await click('返回组合评审')
  await click('上一步')
  await click('返回初稿')
  await p.locator('.mbr-dialog[open]').waitFor({ state: 'hidden' })
  await act('组合评审 2')
  const restore = async () => {
    await click('组合核验')
    const select = dialog.getByLabel('组合核验记录')
    await select.selectOption(id)
    await text('合计与分路相符', dialog)
    await click('带入待评方案')
    await dialog.locator('.bck-citation').waitFor()
  }
  await restore()
  await click('核对来源')
  assert.equal(await dialog.getByLabel('D02 未命中').inputValue(), '按零')
  await dialog.getByLabel('D02 未命中').selectOption('拒绝')
  assert.equal(await dialog.locator('.bck-citation').count(), 0)
  await restore()
  await click('核对来源')
  await fit()
  await shot('blend-checked-plan')
}
