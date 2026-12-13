/** Compare two separate replies, edit just one, then verify the exported internal record. */
const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
run(
  'brief-consistency',
  async ({ p, server, button, hit, go, fit, dialog, check, close, shot, text, assert }) => {
    const { call, answers } = await require('./brief-reply-setup.cjs')({
      p,
      server,
      hit,
      go,
      dialog,
      close,
      text,
      assert,
    })
    await fit()
    await shot('replies-compare')
    const down = p.waitForEvent('download')
    await hit('导出该议题', dialog)
    const book = await down
    assert.match(book.suggestedFilename(), /Interview-Check-V1/)
    execFileSync(process.env.PYTHON || 'python3', [
      '-c',
      "import sys,zipfile\nwith zipfile.ZipFile(sys.argv[1]) as f:\n b=f.read('xl/worksheets/sheet3.xml').decode();assert '合成纪要-01' in b and '合成纪要-02' in b and b.count('<row ')==3 and '不公开兜底值' not in b and '<f>' not in b",
      await book.path(),
    ])
    await dialog
      .locator('.bq-entry')
      .filter({ hasText: 'ODS_AGENT.AMT' })
      .getByRole('button', { name: '定位 Q008' })
      .click()
    await dialog.locator('.bf-ask').filter({ hasText: '本金余额（元）' }).waitFor()
    const edit = dialog.getByLabel('答复原文')
    assert.equal(await edit.inputValue(), answers[1])
    const replacement = '余额取自 ODS_AGENT.AMT，按分转元。'
    await edit.fill(replacement)
    assert(await button('保存并下一题', dialog).isDisabled())
    await dialog.getByLabel('核实更正内容', { exact: false }).check()
    await hit('保存并下一题', dialog)
    await text('Q008 已保存到 R4', dialog)
    await close()
    await text('加工与原版不同', dialog.locator('.bq-tags'))
    assert.equal(await dialog.getByLabel('搜索答复核查').inputValue(), '本金余额')
    await text(answers[0], dialog)
    await text(replacement, dialog)
    assert(!(await dialog.innerText()).includes(answers[1]))
    await dialog.locator('.bq-entry').filter({ hasText: 'ODS_AGENT.AMT' }).locator('summary').click()
    await fit()
    await shot('replies-change')
    await dialog.getByLabel('搜索答复核查').fill('')
    await dialog.getByLabel('核查分类').selectOption('需补证')
    await text('提到台账', dialog.locator('.bq-tags'))
    await fit()
    await shot('replies-ledger')
    await close()
    const x = await call('briefList')
    assert.deepEqual(x.items.map((v) => v.revision).sort(), [3, 4])
  },
)
