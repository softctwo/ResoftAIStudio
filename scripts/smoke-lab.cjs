/** A synthetic product case and a full exercise without touching the active project. */
const run = require('./scenario.cjs')
const { execFileSync } = require('node:child_process')
run('lab', async ({ p, dir, dialog, go, fit, shot, text, hit, assert, close }) => {
  const seed = String.raw`
from pathlib import Path
import sys
from server import workbench,knowledge,reuse_patterns
root=Path(sys.argv[1])
assert root.name.startswith("regpilot-lab-")
s=workbench.Workbench(root)
try:
    content=reuse_patterns.content("人工调整","产品需求",["compound","mandatory"])
    knowledge.handle(s,dict(project="huadong",op="publish",confirmed=True)|content)
finally:s.workers.shutdown()
`
  execFileSync(process.platform === 'win32' ? 'python' : 'python3', ['-X', 'utf8', '-c', seed, dir], {
    env: { ...process.env, RESOFT_OLLAMA_PORT: '0' },
  })
  await go('公司知识库')
  await hit('回归用例库')
  await text('68 / 68', dialog)
  await dialog.getByRole('button', { name: /报表行列换位/ }).click()
  await text('C7', dialog)
  await text('D7', dialog)
  await hit('下一步', dialog)
  await text('公式被拦截', dialog)
  await fit()
  await shot('reuse-lab')
  const [file] = await Promise.all([p.waitForEvent('download'), hit('导出用例包', dialog)])
  assert.match(file.suggestedFilename(), /^RegPilot-Lab-[0-9a-f]{12}\.zip$/)
  assert.equal(await file.failure(), null)
  await close()
  await hit('复跑合成用例')
  await text('调整影响（元）', dialog)
  await dialog.getByRole('button', { name: /换人复核并核实复测/ }).click()
  await text('待验证', dialog)
  await fit()
  await close()
  await go('产品需求池')
  await hit('复跑合成用例')
  await text('调整影响（元）', dialog)
  await close()
})
