/** Exercise tracker ingestion, parallel edits, issue follow-up, export and history in a disposable project. */
const run = require('./scenario.cjs')
const base = [
  '外部编号,问题标题,分类,优先级,状态,责任人,模块,截止日期,复测结论,描述,根因,版本,测试轮次,发现日期',
  'SIT-017,分币种汇总遗漏期末应收利息,产品,P1,排查中,杨帆,报表汇总,2026-12-18,已定位取数差异,汇总值少一笔,合计表达式未覆盖,3.2.1,SIT 2,2026-12-10',
  'SIT-018,展期合同重复计入本金余额,数据,P1,已修复,张欣,贷款余额,2026-12-17,请复核重复键,同号合同多笔,转换时未取最后版本,3.2.1,SIT 2,2026-12-10',
  'SIT-019,增量抽取遗漏撤销记录,实施,P2,新建,陈晓宇,ETL 联调,2026-12-16,,核对撤销前后记录,,3.2.1,SIT 2,2026-12-09',
  'SIT-020,机构字典代码未同步,数据,P2,已关闭,方敏,客户字典,2026-12-11,已复核代码和全量核对结果,新增机构无法匹配,字典版本落后,3.2.1,SIT 2,2026-12-09',
  'SIT-021,节假日到期日顺延口径待确认,口径,P2,新建,杨帆,到期日校验,2026-12-15,,节假日到期日规则不明确,,3.2.1,SIT 2,2026-12-09',
  'SIT-022,终止账户仍出现逾期天数,产品,P1,处理中,赵庆,生成报文,2026-12-09,,核对终止标记,,3.2.1,SIT 2,2026-12-09',
  'SIT-023,明细导出时丢失账号前导零,产品,P2,待复测,赵庆,明细导出,2026-12-20,已修复文本格式,文本列被自动转数值,,3.2.1,SIT 2,2026-12-09',
].join('\n')
run('issues', async ({ p, dialog, hit, go, text, assert, close, shot, fit }) => {
  const ready = async (data, n) => {
    await hit('导入历史问题')
    const field = dialog.getByPlaceholder('如 SIT 联调缺陷，更新时沿用此名称')
    await field.fill('综合联调 · SIT')
    if (n === 1) {
      const [file] = await Promise.all([p.waitForEvent('download'), hit('下载 Excel 模板')])
      assert(file.suggestedFilename().endsWith('.xlsx'))
    }
    await dialog
      .getByLabel('上传问题清单材料')
      .setInputFiles({ name: 'SIT-' + n + '.csv', mimeType: 'text/csv', buffer: Buffer.from(data) })
    await hit('确认列对应')
    await dialog.getByLabel('对应外部编号').waitFor()
    await fit()
    if (n === 1) await shot('issues-columns')
    else await hit('沿用上次列对应及转换规则')
    await hit('预检问题')
  }
  await go('问题台账')
  await ready(base, 1)
  await dialog.getByLabel('转换 排查中').selectOption('修复中')
  await hit('应用转换并重新预检')
  await dialog.getByText('外部文件含 1 条关闭记录').waitFor()
  await dialog.locator('label.ix-check').last().locator('input').check()
  await fit()
  await hit('写入 7 条问题')
  await text('综合联调 · SIT · SIT-017 · 报表汇总')
  await p.getByLabel('选择问题 分币种汇总遗漏期末应收利息').check()
  await p.getByLabel('选择问题 终止账户仍出现逾期天数').check()
  await hit('批量处理')
  await dialog.getByLabel('新责任人').fill('刘远')
  await dialog.getByLabel('本次处理说明').fill('核对汇总和报文生成逻辑，提供复测版本。')
  await dialog.locator('input[type=checkbox]').check()
  await fit()
  await hit('确认更新')
  await text('刘远')
  const revised = base
    .replace('排查中,杨帆', '已修复,朱莉')
    .replace('已定位取数差异', '已调整汇总表达式，等待复测')
    .replace('实施,P2,新建', '实施,P2,处理中')
  await ready(revised, 2)
  await dialog.locator('summary.ix-row').filter({ hasText: 'SIT-017' }).click()
  await dialog.getByText('已核对编号及内容，采纳第 2 行变更').locator('input').check()
  await fit()
  await shot('issues-review')
  await dialog.locator('label.ix-check').last().locator('input').check()
  await hit('写入 2 条问题')
  await text('朱莉')
  await hit('综合联调 · SIT · SIT-017 · 报表汇总')
  await dialog.getByText('SIT-2.csv', { exact: false }).first().waitFor()
  await fit()
  await close()
  await hit('更多筛选')
  await p.getByLabel('问题来源').selectOption('external')
  await p.locator('.cs-pages').filter({ hasText: '共 7 条' }).waitFor()
  await fit()
  await p.locator('.toast').waitFor({ state: 'hidden' })
  await shot('issues')
  await p.getByLabel('筛选责任人').selectOption('朱莉')
  await p.getByLabel('搜索问题').fill('SIT-017')
  await p.locator('.cs-pages').filter({ hasText: '共 1 条' }).waitFor()
  await hit('导出台账')
  await dialog.locator('input[type=checkbox]').check()
  const [file] = await Promise.all([p.waitForEvent('download'), hit('下载内部台账')])
  assert(file.suggestedFilename().endsWith('xlsx'))
  await hit('处理')
  await dialog.getByRole('button', { name: /来源快照/ }).click()
  await dialog.getByText('SIT-2.csv', { exact: false }).first().waitFor()
  await close()
  await close()
  await p.reload()
  await go('问题台账')
  await text('朱莉')
})
