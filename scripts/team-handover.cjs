/** 交接冒烟在团队模式下切换提交人与复核人。作者：张彦龙 */
const { execFileSync } = require('node:child_process')
const { enterWorkbench } = require('./enter-workbench.cjs')

function initTeam(dir) {
  const lines = execFileSync(
    'python3',
    ['-m', 'server.team', 'init', '--data', dir, '--name', '管理甲'],
    { encoding: 'utf8' },
  )
    .trim()
    .split('\n')
  return { teamToken: lines.at(-1) }
}

async function addReviewer(page) {
  const project = await page.evaluate(() => localStorage.getItem('project'))
  return page.evaluate(async (id) => {
    const res = await fetch('/api/team', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ op: 'add', name: '复查乙', grants: { [id]: 'reviewer' } }),
    })
    const body = await res.json()
    if (!res.ok) throw Error(body.error || '无法创建复核成员')
    return body.token
  }, project)
}

async function loginAs(page, token, projectName) {
  await page.evaluate(async () => {
    await fetch('/api/session', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ op: 'logout' }),
    })
  })
  await page.reload()
  await page.getByText('登录团队工作台', { exact: true }).waitFor()
  await page.locator('input[type=password]').fill(token)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await enterWorkbench(page, projectName)
  await page.getByText('项目总览', { exact: true }).first().waitFor()
}

module.exports = { initTeam, addReviewer, loginAs }
