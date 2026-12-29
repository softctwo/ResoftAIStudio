/** 按固定顺序执行已通过的界面主路径冒烟。任一脚本失败则本集合失败。作者：张彦龙 */
const { spawnSync } = require('node:child_process')
const { resolve } = require('node:path')

const root = resolve(__dirname, '..')
const scripts = [
  'scripts/smoke-intake.cjs',
  'scripts/smoke-interview.cjs',
  'scripts/smoke-briefing.cjs',
  'scripts/smoke-mapping-matrix.cjs',
  'scripts/smoke-extract.cjs',
  'scripts/smoke-quality.cjs',
  'scripts/smoke-wire.cjs',
  'scripts/smoke-mart.cjs',
  'scripts/smoke-folio.cjs',
  'scripts/smoke-folio-chain.cjs',
  'scripts/smoke-dossier.cjs',
  'scripts/smoke-release.cjs',
  'scripts/smoke-issue-close.cjs',
  'scripts/smoke-acceptance.cjs',
  'scripts/smoke-postgres.cjs',
]

const failed = []
for (const script of scripts) {
  console.log('RUN ' + script)
  const result = spawnSync(process.execPath, [script], {
    cwd: root,
    stdio: 'inherit',
    env: process.env,
  })
  if (result.status !== 0) {
    failed.push(script + ' (exit ' + (result.status ?? result.signal ?? 'unknown') + ')')
    console.error('FAIL ' + script)
  } else {
    console.log('OK ' + script)
  }
}

if (failed.length) {
  console.error('界面冒烟集合失败：\n' + failed.join('\n'))
  process.exit(1)
}
console.log('界面冒烟集合全部通过，共 ' + scripts.length + ' 项')
