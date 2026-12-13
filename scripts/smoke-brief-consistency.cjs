/** Compare two separate replies, edit just one, then verify the exported internal record. */
const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
run(
  'brief-consistency',
  async ({ p, server, button, hit, go, fit, dialog, check, close, shot, text, assert }) => {
    await p.locator('.project-switch').click()
    await hit('新建项目')
    await p.getByPlaceholder('输入银行与项目名称').fill('跨场景答复 · 贷款余额核实')
    await hit('创建项目')
    await p.locator('.project-switch').filter({ hasText: '跨场景答复 · 贷款余额核实' }).waitFor()
    await go('需求访谈')
    await hit('访谈统筹')
    await text('还没有已保存的 IT-Mapping', dialog)
    await close()
    const project = await p.evaluate(() => localStorage.getItem('project'))
    async function api(path, body) {
      const res = await p.request.post(server.url + '/api/' + path, {
        data: { project, actor: '测试', ...body },
      })
      const data = await res.json()
      assert.equal(res.status(), 200, data.error)
      return data
    }
    await go('ETL 开发')
    const picker = p.waitForEvent('filechooser')
    await hit('导入')
    await (await picker).setFiles('docs/Interview-Survey.xlsx')
    await text('已导入 1 个文件，保存版本后归档')
    await hit('保存版本')
    await hit('确认保存', dialog)
    await text('工作簿已归档至 V1')
    await go('需求访谈')

    const call = (op, data = {}) => api('meetings', { op, ...data })
    const { stamp } = await call('briefSurvey')
    const setup = { stamp, day: '2026-01-20', owner: '贷款业务岗', scenes: ['S1', 'S2'] }
    const draft = await call('briefPlan', setup)
    const packs = (await call('briefPlanSave', { ...setup, token: draft.token, confirmed: true })).items
    const answers = ['余额取自 ODS_LOAN.AMT，按分转元。', '余额取自 ODS_AGENT.AMT，以元存储，直取。']
    for (const [i, b] of packs.entries()) {
      const ans = {
        answer: answers[i],
        status: '已答复',
        day: '2026-01-20',
        author: ['自营岗', '代理岗'][i],
        basis: '合成纪要-0' + (i + 1),
      }
      const x = await call('briefNote', { id: b.id, digest: b.digest, answer: ans, key: 'Q008' })
      const extra = {
        ...ans,
        status: '需补证',
        answer: i ? '暂按旧系统直取，仍需确认。' : '线下台账是否已补录，请台账责任人核实。',
      }
      await call('briefNote', { id: x.record.id, digest: x.record.digest, answer: extra, key: 'Q010' })
    }
    await hit('答复核查')
    await dialog.locator('.bq-entry').first().waitFor()
    await text('提到台账', dialog.locator('.bq-tags'))
    await hit('已有答复', dialog)
    await dialog.getByLabel('搜索答复核查').fill('本金余额')
    for (const v of answers) await text(v, dialog)
    await text('加工说法不同', dialog.locator('.bq-tags'))
    assert.equal(await dialog.locator('.bq-entry').count(), 2)
    assert(!(await dialog.innerText()).includes('不公开兜底值'))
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
