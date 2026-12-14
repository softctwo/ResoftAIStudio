/** The application must not let a one-branch trial replace an original merged batch. */
const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
function seed(dir) {
  execFileSync(
    process.platform === 'win32' ? 'python' : 'python3',
    [
      '-X',
      'utf8',
      '-c',
      String.raw`
from server import test_batches,test_trial_response,workbench
from unittest.mock import patch
import sys
def create(t):
    t.s=workbench.Workbench(sys.argv[1],seed_examples=False)
    t.addCleanup(t.s.workers.shutdown)
    t.p=t.s.new_project("代理贷款 · 合并复测")["id"]

case=test_trial_response.Responses()
try:
    with patch.object(test_batches.BatchTests,"setUp",create):
        case.approved_loan()
finally:
    case.doCleanups()
`,
      dir,
    ],
    { env: { ...process.env, RESOFT_OLLAMA_PORT: '0', RESOFT_TOKEN: '' } },
  )
}
run(
  'trial-assembly',
  async ({ p, go, dialog, button, hit, text, assert, fit, shot, check }) => {
    const take = (name) => hit(name, dialog)
    const desk = p.locator('.dt-desk').first()
    const choose = (name) => hit(name, desk)
    await p.setViewportSize({ width: 1540, height: 1060 })
    await p.locator('.project-switch').click()
    await p.getByText('代理贷款 · 合并复测', { exact: true }).last().click()
    await p.locator('.project-switch').filter({ hasText: '代理贷款 · 合并复测' }).waitFor()
    await go('差异调查')
    await desk
      .getByRole('button', { name: /^调查记录/ })
      .first()
      .click()
    await desk.locator('.dt-register tbody tr button').first().click()
    await choose('预检补访转版')
    await text('按原组合重新联调 2 个场景 · 合计 12 行', dialog)
    await dialog.getByLabel('改版说明').fill('仅代理贷款按本金口径，自营分支保持原取法。')
    await check()
    await fit()
    await button('归档 V3 并联调', dialog).click()
    await dialog.waitFor({ state: 'detached' })
    await desk.locator('.trt-group').waitFor()
    const merge = button('核实整组并合并送测', desk)
    for (let i = 0; i < 12 && !(await merge.isVisible()); i++) {
      const response = p.waitForResponse(
        (r) => r.url().endsWith('/api/deltas') && r.request().postDataJSON().op === 'detail',
      )
      await choose('刷新复测状态')
      await response
    }
    await merge.waitFor()
    assert.equal(await button('预检原基准复测', desk).count(), 0)
    await merge.click()
    await take('核对主键与覆盖')
    await take('复核送测范围')
    await dialog.getByLabel('送测依据').fill('自营与代理各六笔，原有 12 条记录均覆盖，无重复业务键。')
    await fit()
    await take('生成合并送测材料')
    await take('返回调查并核实产出')
    await choose('预检原基准复测')
    await text('2 场合并核对通过，改版分支与试算一致，其余分支保持原输出', dialog)
    await text('12 行', dialog)
    await dialog.getByLabel('复测说明').fill('按原场景、原快照与历史全量核对。')
    await check()
    await fit()
    await p.locator('.toast').waitFor({ state: 'hidden' })
    await shot('trt-merge')
    await take('提交原基准复测')
    await desk.locator('.trt-main > .trt-event').waitFor()
    await choose('刷新复测状态')
    await fit()
  },
  seed,
)
