/** Reordered XML and CSV · the history and the initialized report can both be wrong. */
const run = require('./scenario.cjs')
const sample = process.argv.includes('--sample')
const field = process.argv.includes('--fields')
const inquiry = process.argv.includes('--investigate') || field
const pages = process.argv.includes('--pages')
const mirror = process.argv.includes('--mirror')
run(
  sample
    ? 'quality-sample'
    : inquiry
      ? field
        ? 'quality-field-investigation'
        : 'quality-investigation'
      : mirror
        ? 'quality-mirror'
        : pages
          ? 'quality-twin-pages'
          : 'quality-twins',
  async ({ p, server, go, hit, text, dialog, close, fit, shot, assert, check }) => {
    await p.locator('.project-switch').click()
    await hit('新建项目')
    await p.getByPlaceholder('输入银行与项目名称').fill('报文双侧核验练习')
    await hit('创建项目')
    await p.locator('.project-switch').filter({ hasText: '报文双侧核验练习' }).waitFor()
    const project = await p.evaluate(() => localStorage.getItem('project'))
    const post = async (route, data, headers) => {
      const r = await p.request.post(server.url + '/api/' + route, { data, headers })
      const body = await r.json()
      assert.equal(r.status(), 200, body.error)
      return body
    }
    const api = (route, op, opts = {}) => post(route, { project, actor: '交付核验', op, ...opts })
    const upload = async (name, content) => ({
      id: (
        await post('batches/upload?' + new URLSearchParams({ project, name }), Buffer.from(content), {
          'Content-Type': 'application/octet-stream',
        })
      ).id,
    })
    const done = async (route, { id }) => {
      for (let i = 0; i < 120; i++) {
        const row = await api(route, 'detail', { id })
        if (row.state === 'ready') return row
        if (row.state === 'failed') throw Error(row.step)
        await p.waitForTimeout(50)
      }
      throw Error('等待原件测试超时')
    }
    const amounts = ['-1.24', '7.56', '-36.91', '-20.15', '4.00', '-9.30', '66.02', '']
    const history = ['-1.24', '-4.56', '-36.05', '20.15', '4.00', '-9.30', '66.02', '-1.35']
    if (pages) {
      for (let i = 0; i < 53; i++) {
        amounts.push('-1.24')
        history.push('-1.24')
      }
    }
    const xml =
      '<报送 报告日="20261130">\n<机构 机构号="010">\n' +
      amounts.map((m, i) => '<账户 账号="JK00' + i + '"><本金余额>' + m + '</本金余额></账户>').join('\n') +
      '\n</机构><笔数>' +
      amounts.length +
      '</笔数></报送>'
    const csv =
      '机构号,账号,账面金额\n' +
      history
        .map((m, i) => '010,JK00' + i + ',' + m)
        .reverse()
        .join('\n')
    const plan = {
      name: '账户余额历史核对',
      date: '2026-11-30',
      scheme: '历史报送',
      units: { left: '元', right: '元' },
      left: {
        ...(await upload('账户明细.xml', xml)),
        method: 'xml',
        xml: {
          record: '/报送/机构/账户',
          day: '/报送/@报告日',
          count: '/报送/笔数',
          inherit: ['/报送/机构/@机构号'],
        },
      },
      right: await upload('历史同日转储.csv', csv),
      columns: ['机构号', '账号', '本金余额'].map((left) => ({
        left,
        right: left === '本金余额' ? '账面金额' : left,
        kind: left === '本金余额' ? (field ? 'number' : 'money') : 'key',
      })),
    }
    const { stamp } = await api('batches', 'wireCheck', { plan })
    const batch = await done('batches', await api('batches', 'wireSubmit', { plan, confirmed: true, stamp }))
    const { items } = await api('quality', 'wireChoices')
    for (const side of mirror ? ['left'] : ['right', 'left']) {
      const { source } = items.find((d) => d.wire.run === batch.id && d.wire.side === side)
      const request = {
        source,
        plan: {
          name: '月末本金余额核验',
          keys: ['机构号', '账号'],
          rules: [
            {
              id: 'DQ-01',
              field: side === 'left' ? '本金余额' : '账面金额',
              check: 'nonnegative',
              skipBlank: true,
              message: '本金余额非负',
            },
            { id: 'DQ-02', field: '账号', check: 'required', message: '账户标识不可缺失' },
          ],
        },
      }
      const { digest } = await api('quality', 'check', request)
      await done('quality', await api('quality', 'submit', { ...request, digest, confirmed: true }))
    }
    await go('数据测试')
    await hit('双侧命中核对')
    if (mirror) {
      await text('选择基准测试 · 0 份', dialog)
      await hit('生成基准测试计划', dialog)
      await text('按同一口径送测对侧报文', dialog)
      await text('账面金额', dialog)
      await text('本金余额', dialog)
      assert.equal(await dialog.getByLabel('送测报文').count(), 0)
      await fit()
      await shot('quality-mirror')
      await hit('锁定口径', dialog)
      await text('账面金额', dialog.locator('table:visible').last())
      await hit('预检计划', dialog)
      await text('表头和 2 条规则预检通过', dialog)
      await fit()
      await check()
      await hit('开始测试', dialog)
      await text('查看来源测试')
      await text('共 5 项异常')
      await hit('双侧命中核对')
      await text('筛选结果 6 项', dialog)
      await fit()
      await shot('quality-mirror-result')
      await hit('重选轮次', dialog)
      await text('选择本次测试 · 1 份', dialog)
      await close()
      await hit('查看来源测试')
      await text('共 4 项异常')
      return
    }
    await text('2 条同口径规则', dialog)
    await fit()
    await hit('核对两侧', dialog)
    if (pages) {
      await text('筛选结果 59 项', dialog)
      await hit('末页', dialog)
      await text('3 / 3', dialog)
      assert.equal(await dialog.locator('.qt-events tbody tr').count(), 9)
      await dialog.getByLabel('跳至核查页').fill('2')
      await hit('跳页', dialog)
      await text('2 / 3', dialog)
      assert.equal(await dialog.locator('.qt-events tbody tr').count(), 25)
      await fit()
      await shot('quality-twin-pages')
      return
    }
    await text('筛选结果 6 项', dialog)
    await fit()
    await shot('quality-twins')
    if (sample) {
      const desk = p.locator('main .dt-desk').first()
      await hit('按组抽查', dialog)
      await text('筛选范围 · 6 项', dialog)
      const cap = dialog.getByLabel('抽查键数上限')
      await cap.fill('301')
      await text('请输入 1 到 300 的整数。', dialog)
      await cap.fill('3')
      await hit('生成样本', dialog)
      await text('调查样本 · 3 键', dialog)
      await text('3 / 5', dialog)
      await fit()
      await hit('未抽到 · 2 组', dialog)
      assert.equal(await dialog.locator('tbody tr').count(), 2)
      await cap.fill('5')
      await hit('生成样本', dialog)
      await text('5 / 5', dialog)
      await text('调查样本 · 5 键', dialog)
      await fit()
      await shot('quality-sample')
      await hit('业务键清单', dialog)
      assert.equal(await dialog.locator('tbody tr').count(), 5)
      await fit()
      await shot('quality-sample-keys')
      await hit('导出抽查清单', dialog)
      const file = p.waitForEvent('download')
      await hit('确认内部导出', dialog)
      const book = await file
      assert.match(book.suggestedFilename(), /^quality-sample-.+xlsx$/)
      assert.equal(await book.failure(), null)
      await text('调查样本 · 5 键', dialog)
      await hit('调查样本 · 5 键', dialog)
      await text('核实原因', desk)
      await hit('保存调查草稿', desk)
      await text('已保存 R1', desk)
      await go('数据测试')
      await hit('双侧命中核对')
      await hit('核对两侧', dialog)
      await text('已有调查', dialog)
      await hit('按组抽查', dialog)
      await hit('生成样本', dialog)
      await text('调查样本 · 1 键', dialog)
      await text('1 / 1', dialog)
      assert.match(await dialog.locator('.qs-skip').innerText(), /排除已有调查 5 项/)
      await shot('quality-sample-held')
      await fit()
      return
    }
    await dialog.locator('.qt-totals button').filter({ hasText: '报文一致仍命中' }).click()
    await text('筛选结果 2 项', dialog)
    if (inquiry) {
      const desk = p.locator('main .dt-desk').first()
      await hit('选本页可调查键', dialog)
      await text('调查所选 · 2 键', dialog)
      await fit()
      await shot('quality-inquiry-pick')
      await hit('调查所选 · 2 键', dialog)
      await text('核实原因', desk)
      await text('同键质量命中 · 1 项', desk)
      await text('双侧质量命中 2 项 · 1 条规则 · 原报文一致 2 键', desk)
      await desk.locator('.dt-rule-origin summary').first().click()
      await desk
        .locator('.dt-rule-origin')
        .first()
        .evaluate((e) => e.scrollIntoView({ block: 'center' }))
      await shot('quality-inquiry-proof')
      if (field) {
        await hit('追查字段', desk)
        await text('命中质量规则或存在比对差异的字段', dialog)
        await text('已选 1 个字段 · 2 处待核', dialog)
        const download = p.waitForEvent('download')
        await hit('下载取证表', dialog)
        assert.equal(await (await download).failure(), null)
        await fit()
        await close()
      }
      await fit()
      await hit('保存调查草稿', desk)
      await text('已保存 R1', desk)
      await go('数据测试')
      await hit('双侧命中核对')
      await hit('核对两侧', dialog)
      await text('已有调查', dialog)
      assert.equal(await dialog.getByRole('button', { name: '已有调查', exact: true }).count(), 2)
      await hit('已有调查', dialog)
      await text('调查说明', desk)
      await text('调查底稿', desk)
      await fit()
      for (const name of ['调查底稿', '调查说明']) {
        const pending = p.waitForEvent('download')
        await hit(name, desk)
        assert.equal(await (await pending).failure(), null)
      }
      return
    }
    await dialog.getByLabel('按业务键搜索').fill('JK000')
    await hit('查找业务键', dialog)
    await text('筛选结果 1 项', dialog)
    await hit('核实依据', dialog)
    await text('账面金额', dialog)
    await text('"-1.24"', dialog)
    await fit()
    await shot('quality-twin-proof')
    await hit('本次XML定位', dialog)
    await text('记录 1 / 8', dialog)
    await close()
    await close()
    await hit('导出核对底稿', dialog)
    const save = p.waitForEvent('download')
    await hit('确认内部导出', dialog)
    const download = await save
    assert.match(download.suggestedFilename(), /^quality-twins-.*zip$/)
    assert.equal(await download.failure(), null)
    await hit('重置', dialog)
    await text('筛选结果 6 项', dialog)
    await dialog.getByLabel('命中类型').selectOption('blank')
    await text('对侧跳过空值', dialog.locator('.qt-events'))
    await dialog.locator('.qt-rules summary').click()
    await text('7 / 1 / 4', dialog)
    await fit()
    await hit('查看基准测试', dialog)
    await p.locator('.qa-panel .qa-caption').filter({ hasText: '历史同日转储.csv' }).waitFor()
    await hit('双侧命中核对')
    await text('选择本次测试 · 1 份', dialog)
    await close()
  },
)
