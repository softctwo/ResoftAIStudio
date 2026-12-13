/** No real client workspace or external service. Build an approved four-cause case in the scenario's own temp sandbox. */
const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
run('reuse', async ({ p, dir, dialog, text, go, button, hit, assert, shot, fit, close }) => {
  const desk = p.locator('main .dt-desk').first()
  const choose = (s) => hit(s, desk)
  const take = (s) => hit(s, dialog)
  const seed = String.raw`
from server.test_delta_reuse import verified
from server import workbench,knowledge
from server.test_delta_parts import Flow
from pathlib import Path
import sys
root=Path(sys.argv[1])
assert root.name.startswith("regpilot-reuse-")
t=Flow()
t.s=workbench.Workbench(root)
t.p="huadong"
t.maker=t.reviewer=None
try:
    r=verified(t)
    q=t.s.new_project("合成项目乙")["id"]
    stub=t.op("reuseDraft",**r,cause="手工台账缺口",kind="产品需求")
    knowledge.handle(t.s,dict(project=q,op="publish",confirmed=True)|stub["content"])
finally:t.s.workers.shutdown()
`
  execFileSync(process.platform === 'win32' ? 'python' : 'python3', ['-X', 'utf8', '-c', seed, dir], {
    env: { ...process.env, RESOFT_OLLAMA_PORT: '0' },
  })
  await go('差异调查')
  await choose('刷新调查')
  await desk
    .getByRole('button', { name: /调查记录/ })
    .first()
    .click()
  await choose('查看')
  await choose('提炼项目经验')
  await text('加工偏差重放与独立复算 · 核查与回归', dialog)
  await dialog.getByLabel('已核对合成示例').check()
  await dialog.getByLabel('多因并存').uncheck()
  await text('加工偏差重放与独立复算 · 核查与回归', dialog)
  assert(await button('发布解决方案', dialog).isDisabled())
  await fit()
  await shot('reuse-guide')
  await dialog.getByLabel('已核对合成示例').check()
  await take('发布解决方案')
  await text('查看已关联条目', dialog)
  await dialog.locator('.du-topic').filter({ hasText: '手工台账缺口' }).click()
  await take('产品需求')
  await dialog.locator('.du-target').filter({ hasText: '比对条目' }).first().click()
  assert.equal(await dialog.locator('.du-copy').count(), 2)
  await dialog.getByLabel('更正基准').uncheck()
  await dialog.locator('.du-target').filter({ hasText: '比对条目' }).first().click()
  await dialog.locator('.du-copy .du-changed').first().waitFor()
  assert.equal(await dialog.locator('.du-copy .du-changed').count(), 2)
  await fit()
  await shot('reuse-link')
  await dialog.getByLabel('更正基准').check()
  await dialog.locator('.du-target').filter({ hasText: '比对条目' }).first().click()
  assert.equal(await dialog.locator('.du-copy .du-changed').count(), 0)
  await dialog.getByLabel('已确认适用范围').check()
  await take('确认关联')
  await take('查看已关联条目')
  const key = p.getByRole('button', { name: /本项目调查 · 手工台账缺口/ }).first()
  await key.waitFor()
  await key.click()
  await choose('提炼项目经验')
  await take('查看已关联条目')
  await p
    .getByRole('button', { name: /本项目调查 · 系统加工逻辑/ })
    .first()
    .click()
  await choose('提炼项目经验')
  await dialog.locator('.du-topic').filter({ hasText: '人工调整' }).click()
  await text('保留调前值并核对授权 · 核查与回归', dialog)
  await dialog.getByLabel('先提交复核').check()
  await dialog.getByLabel('已核对合成示例').check()
  await take('提交共享复核')
  await text('待另一位成员核对脱敏内容，当前尚未发布。')
  await close()
})
