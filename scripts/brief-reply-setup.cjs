/** Load a synthetic mapping and two independent statement sets via the public UI and endpoints. */
module.exports = async function prepare({ p, server, hit, go, dialog, close, text, assert }) {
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

  return { call, answers }
}
