const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
run('folio', async ({ p, hit, dialog, text, go, fit, shot, assert, check }) => {
  await require('./fixture-dossier.cjs')({ p, hit, go, text })
  await hit('成套文档')
  const field = (s) => dialog.getByLabel(s, { exact: true })
  const action = (s) => hit(s, dialog)
  await action('智能编排')
  await text('2 份依据　·　3 份内部　·　0 份客户', dialog)
  await action('共用设置')
  await field('交接用途').selectOption('client')
  await field('交接主题（内部）').fill('合成一期信贷结项')
  await field('编制单位（内部）').fill('底稿仅供实施人员参考')
  await field('客户可见项目简称').fill('信贷报送验证')
  await field('客户可见说明').fill('报送前请核对相应的报告期。')
  await field('内部交接说明').fill('请核实监管口径和联调范围。')
  await action('青绿')
  await shot('folio-common')
  await fit()
  await action('编辑报送数据测试与回归报告')
  await field('本册内部补充').fill('本次联调仅作内部验收。\n本轮依据数量为 ')
  await action('成果数量')
  await field('生成本册客户摘要').check()
  await field('本册客户可见补充').fill('由业务及技术部门共同核验。')
  await action('保存草稿')
  await dialog.getByText('已保存个人草稿 V1', { exact: false }).waitFor()
  const download = async (name) => {
    const waiting = p.waitForEvent('download')
    await action(name)
    const d = await waiting
    assert.equal(await d.failure(), null)
    return d
  }
  const excel = await download('导出编排')
  assert(excel.suggestedFilename().endsWith('xlsx'))
  await field('导入编排').setInputFiles({
    name: excel.suggestedFilename(),
    mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    buffer: require('node:fs').readFileSync(await excel.path()),
  })
  await dialog.getByText('已清除 1 个对外勾选', { exact: false }).waitFor()
  await action('编辑报送数据测试与回归报告')
  assert.equal(await field('生成本册客户摘要').isChecked(), false)
  assert.equal(
    await field('本册内部补充').inputValue(),
    '本次联调仅作内部验收。\n本轮依据数量为 {{成果数量}}',
  )
  await action('返回选取')
  await go('工作台')
  await go('项目交付')
  await hit('成套文档')
  await action('载入草稿 V1')
  await action('编辑报送数据测试与回归报告')
  assert.equal(await field('生成本册客户摘要').isChecked(), false)
  await field('生成本册客户摘要').check()
  await action('预览本册')
  await text('由业务及技术部门共同核验。', dialog)
  await action('内部')
  await dialog.locator('.fo-paper').getByText('同系列轮次对照', { exact: false }).waitFor()
  await shot('folio-doc')
  await fit()
  await action('预检全套')
  await dialog.locator('.fo-reader').waitFor()
  await action('内部 3 份')
  await field('核对分册').selectOption('2')
  await dialog.locator('.fo-paper').getByText('同系列轮次对照', { exact: false }).waitFor()
  await dialog.locator('.fo-paper').scrollIntoViewIfNeeded()
  await shot('folio-review')
  await fit()
  await action('客户 1 份')
  assert(!(await dialog.locator('.fo-paper').innerText()).includes('底稿仅供'))
  const proof = await download('下载内部校样')
  assert.match(proof.suggestedFilename(), /Proof-Internal/)
  await check()
  await action('提交复核')
  await text('交接单 #1 · 待复核')
  await action('确认复核')
  await field('操作意见').fill('已审核对外说明和范围')
  await check()
  await action('确认复核')
  await text('交接单 #1 · 已复核')
  for (const mode of ['客户摘要', '内部底稿']) {
    const label = '下载' + mode
    await action(label)
    await check()
    const d = await download(label)
    const path = await d.path()
    const result = execFileSync('python3', ['scripts/verify-delivery.py', path]).toString()
    assert(result.includes(mode))
    const volumes = execFileSync('python3', [
      '-c',
      'import json,zipfile,sys;print(len(json.loads(zipfile.ZipFile(sys.argv[1]).read("manifest.json"))["volumes"]))',
      path,
    ])
    assert.equal(Number(volumes), mode === '客户摘要' ? 1 : 3)
    await dialog.locator('.ds-operation').waitFor({ state: 'hidden' })
  }
})
