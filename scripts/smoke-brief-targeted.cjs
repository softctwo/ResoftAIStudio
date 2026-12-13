/** Re-issue just the two balance questions, then adopt only one answer. */
const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
run(
  'brief-targeted',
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

    const take = (n) => hit(n, dialog)
    await take('选本页可访题')
    await text('补访所选 2 题', dialog)
    await take('清空')
    await check(dialog.locator('.bt-select'))
    await fit()
    await shot('targeted-compare')
    await take('补访所选 2 题')
    await dialog.getByLabel('回收负责人').fill('访谈统筹')
    assert.match(await dialog.getByLabel('追加在每道原题后的追问').inputValue(), /舍入/)
    await fit()
    await shot('targeted-ask')
    await take('预检补访范围')
    await text('S002-Q008', dialog)
    await dialog.locator('.modal-footer input[type=checkbox]').check()
    await fit()
    await shot('targeted-plan')
    await take('冻结补访批次')
    await text('全部岗位 ZIP', dialog)
    await dialog.locator('.bt-issued').waitFor()
    assert.equal(await button('按岗位补访', dialog).count(), 0)
    const [record] = (await call('briefDispatches')).items
    const progress = async () => (await call('briefDispatch', { id: record.id })).roles['业务负责人']
    assert.deepEqual(await progress(), { total: 2, scenes: 2, blank: 2 })
    const evt = p.waitForEvent('download')
    await take('全部岗位 ZIP')
    const buffer = execFileSync(process.env.PYTHON || 'python3', [
      '-c',
      [
        'from zipfile import ZipFile',
        'import sys',
        'from server import test_brief_dispatch as d,mapping_excel',
        'with ZipFile(sys.argv[1]) as z:',
        ' assert len(z.namelist())==1',
        ' book=d.opened(z.read(z.namelist()[0]))',
        'assert [r[0] for r in book[2]["rows"][1:]]==["S001-Q008","S002-Q008"]',
        'assert "Q010" not in str(book) and "合成纪要" not in str(book) and "余额取自" not in str(book)',
        'assert all("【本次补访】" in r[3] and "舍入" in r[3] for r in book[2]["rows"][1:])',
        'd.fill(book,"S001-Q008",d.kit.reply("自营本金按分转元，合成值 12345 分应报 123.45 元。",basis="补访纪要-07",day="2026-01-22"))',
        'sys.stdout.buffer.write(mapping_excel.write_workbook(book))',
      ].join('\n'),
      await (await evt).path(),
    ])
    await take('进入答复回收')
    await dialog.getByLabel('上传多份访谈答复').setInputFiles({
      name: '合成本金.xlsx',
      buffer,
      mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    })
    await dialog.locator('.bret-option input[type=checkbox]').check()
    await dialog.getByLabel('取舍依据 Q008').fill('补访纪要签认，单位核实')
    await dialog.locator('.bret-ack input').check()
    await take('采纳 1 项')
    await text('已采纳 1 项 · 1 份提纲已更新', dialog)
    assert.deepEqual(await progress(), { total: 2, scenes: 2, blank: 1, resolved: 1 })
    await close()
    await hit('分岗发放')
    await take('分发记录')
    await take('查看进度')
    await text('R3 → R4', dialog)
    await text('R3 → R3', dialog)
    await fit()
    await shot('targeted-progress')
    await close()
    await hit('答复核查')
    await dialog.getByLabel('搜索答复核查').fill('本金余额')
    await text(answers[1], dialog)
    await text('自营本金按分转元，合成值 12345 分应报 123.45 元。', dialog)
  },
)
