/** 客户项目单机不能关闭正式问题；演练项目仍可打开关闭选项。作者：张彦龙 */
const run = require('./scenario.cjs')

const NOTICE =
  '客户项目关闭正式问题须启用团队模式，并由另一位成员核实。单机模式可登记、复测和重新打开，但不能关闭正式问题。'

run('issue-close', async ({ p, server, hit, go, dialog, text, close, assert }) => {
  await go('问题台账')
  await p
    .locator('tbody tr')
    .filter({ hasNot: p.getByText('已关闭', { exact: true }) })
    .getByRole('button', { name: '处理', exact: true })
    .first()
    .click()
  assert.equal(await dialog.getByLabel('处理状态').locator('option').filter({ hasText: '已关闭' }).count(), 1)
  await dialog.getByLabel('处理状态').selectOption('已关闭')
  const reason = dialog.getByLabel('范围缩小理由（报告日、机构范围缩小时必填）')
  await reason.scrollIntoViewIfNeeded()
  await reason.waitFor({ state: 'visible' })
  await close()

  await p.locator('.project-switch').click()
  await hit('新建项目')
  await dialog.getByLabel('项目名称').fill('合成客户关单项目')
  await hit('创建项目')
  await text('合成客户关单项目')
  await go('问题台账')
  await hit('登记问题')
  await dialog.getByLabel('问题标题').fill('合成字段差异')
  await dialog.getByLabel('责任人').fill('测试员甲')
  await dialog.getByLabel('经办人').fill('记录员乙')
  await hit('确认登记', dialog)
  await dialog.waitFor({ state: 'hidden' })
  await p.getByRole('button', { name: '处理', exact: true }).first().click()
  await text(NOTICE, dialog)
  assert.equal(await dialog.getByLabel('处理状态').locator('option').filter({ hasText: '已关闭' }).count(), 0)
  await dialog.getByLabel('处理状态').selectOption('待复测')
  await dialog.getByLabel('处理说明').fill('已提交合成复测')
  await hit('保存处理记录', dialog)
  await dialog.waitFor({ state: 'hidden' })

  const project = await p.evaluate(() => localStorage.getItem('project'))
  const listed = await p.request.post(server.url + '/api/case-list', {
    data: { project, page: 1 },
  })
  const page = await listed.json()
  assert.equal(listed.status(), 200, page.error)
  const ticket = page.items[0]
  const closed = await p.request.post(server.url + '/api/cases', {
    data: {
      project,
      id: ticket.id,
      version: ticket.version,
      title: ticket.title,
      category: ticket.category,
      owner: ticket.owner,
      actor: ticket.actor,
      status: '已关闭',
      priority: ticket.priority,
      note: '合成复测通过',
    },
  })
  const body = await closed.json()
  assert.equal(closed.status(), 400, body.error)
  assert.match(body.error, /团队模式/)
})
