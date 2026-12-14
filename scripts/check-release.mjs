/** Check release identity, documentation links and notices without regenerating the manuals. */
import { readFileSync, statSync, existsSync } from 'node:fs'
import { createHash } from 'node:crypto'
import { dirname, relative, resolve, isAbsolute } from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawnSync } from 'node:child_process'
import { release } from './notices.mjs'
import { checkManualSnapshot } from './manual-snapshot.mjs'

const root = fileURLToPath(new URL('../', import.meta.url))
const read = (file) => readFileSync(resolve(root, file), 'utf8')
const manifest = JSON.parse(read('package.json'))
const lock = JSON.parse(read('package-lock.json'))
const v = manifest.version
const doc = read('README.md')
const notice = read('NOTICE')
const license = read('LICENSE')
const author = '张彦龙'
const spdx = 'AGPL-3.0-only'
const errors = []
const expect = (ok, message) => {
  if (!ok) errors.push(message)
}
const normalize = (body) => body.replaceAll(/\d+\.\d+\.\d+/g, 'VERSION').replaceAll(/\s+/g, '')
function releaseNote(value) {
  const rows = value.replaceAll('\r', '').split('\n')
  const i = rows.findIndex((r) => /^## \d+\.\d+\.\d+ 版本说明$/.test(r))
  if (i < 0) return ''
  const j = rows.findIndex(
    (r, n) =>
      n > i && (r.startsWith('## ') || (r === '<details>' && rows[n + 1]?.includes('交付内容</summary>'))),
  )
  return rows
    .slice(i + 1, j < 0 ? undefined : j)
    .join('\n')
    .trim()
}
expect(manifest.author === author && manifest.license === spdx, '请核对 package.json 的版权与许可')
expect(
  lock.version === v && lock.packages[''].version === v && lock.packages[''].license === spdx,
  '依赖锁的版本或许可不一致',
)
expect(
  createHash('sha256').update(license.replaceAll('\r\n', '\n')).digest('hex') ===
    '0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0',
  '请核对 GNU AGPL v3 原文',
)
for (const item of [author, spdx]) {
  expect(doc.includes(item) && notice.includes(item), 'README 和 NOTICE 应标明 ' + item)
}
expect(
  doc.includes('RegPilot ' + v) &&
    doc
      .replaceAll('\r', '')
      .split('\n')
      .includes('## ' + v + ' 版本说明') &&
    !!releaseNote(doc),
  'README 缺少当前完整版本号或版本说明',
)
for (const title of ['交付价值', '系统架构', '核心功能实拍']) {
  expect(doc.includes('## ' + title), 'README 缺少 ' + title)
}
const base = process.env.RELEASE_BASE
if (base && !/^[\da-f]{7,64}$/i.test(base)) throw new Error('RELEASE_BASE 须为 Git 提交摘要')
if (base || existsSync(resolve(root, '.git'))) {
  for (const ref of base ? [base] : ['HEAD', 'HEAD^']) {
    const fetch = spawnSync('git', ['show', ref + ':README.md'], { cwd: root, encoding: 'utf8' })
    if (fetch.status !== 0) {
      if (base) errors.push('未能读取发布基线 README')
      continue
    }
    if (fetch.stdout.includes('## ' + v + ' 版本说明') && !base) continue
    expect(
      normalize(releaseNote(fetch.stdout)) !== normalize(releaseNote(doc)),
      '发布前请在 README 说明本版变化',
    )
    break
  }
}
const sampleList = JSON.parse(read('scripts/packaged-samples.json'))
const samples = new Set(sampleList)
expect(samples.size === sampleList.length, '离线演练包清单存在重复文件')
for (const file of samples) {
  const dest = resolve(root, file)
  expect(
    /^docs\/[A-Za-z0-9-]+\.zip$/.test(file) && existsSync(dest) && statSync(dest).isFile(),
    '请核实离线演练包路径 ' + file,
  )
}
// This README uses plain headings. Check jump links even when their sections sit below long examples.
const targets = new Set()
for (const match of doc.matchAll(/^#{1,6}\s+(.+)$/gm)) {
  const base = match[1]
    .trim()
    .toLowerCase()
    .replace(/[^\p{L}\p{M}\p{N}_ -]/gu, '')
    .replaceAll(' ', '-')
  let id = base,
    index = 1
  while (targets.has(id)) id = base + '-' + index++
  targets.add(id)
}
let count = 0,
  anchors = 0,
  images = 0
for (const page of ['README.md', 'manuals/README.md', 'desktop/README.md']) {
  const md = read(page)
  for (const m of md.matchAll(/(!?)\[[^\]\n]*\]\(([^)\n]+)\)/g)) {
    if (page === 'README.md' && m[2].startsWith('#')) {
      expect(targets.has(decodeURIComponent(m[2].slice(1))), 'README 跳转目标不存在 ' + m[2])
      anchors++
    }
    const path = m[2].split('#')[0]
    if (!path || /^https?:\/\//.test(path)) continue
    const dest = resolve(root, dirname(page), decodeURIComponent(path))
    const local = relative(root, dest)
    expect(
      !isAbsolute(local) && !local.startsWith('..') && existsSync(dest) && statSync(dest).isFile(),
      '本地引用无效 ' + page + ' ' + path,
    )
    const resource = local.replaceAll('\\', '/')
    if (resource.startsWith('docs/') && resource.endsWith('.zip')) {
      expect(samples.has(resource), '请先核实可公开范围并登记离线演练包 ' + resource)
    }
    if (page === 'README.md' && m[1] && path.startsWith('docs/readme/')) {
      expect(m[0].slice(2, m[0].indexOf('](')).trim().length > 0, 'README 截图缺少说明 ' + path)
      images++
    }
    count++
  }
}
expect(images > 0, '请用演练项目截图展示核心功能')
const manuals = JSON.parse(read('scripts/manual-snapshot.json'))
errors.push(...checkManualSnapshot(root, manuals))
for (const name of ['01-requirements', '02-design', '03-white-paper', '04-user-guide', '05-deployment']) {
  for (const type of ['md', 'docx', 'pdf']) {
    const path = 'manuals/' + name + '.' + type
    expect(existsSync(resolve(root, path)), '缺少手册快照 ' + path)
  }
}
expect(existsSync(resolve(root, 'manuals/01-acceptance.xlsx')), '缺少验收表')
if (process.argv.includes('--built')) {
  const bundled = read('dist/RegPilot-LICENSE.txt').replaceAll('\r\n', '\n')
  for (const item of [
    'RegPilot ' + v,
    release.source,
    license,
    notice,
    'react-dom ',
    'lucide-react ',
    'pdfjs-dist ',
  ]) {
    expect(bundled.includes(item.replaceAll('\r\n', '\n')), '随包许可与当前发布信息不符 ' + item.slice(0, 23))
  }
}
if (errors.length) throw new Error(errors.join('\n'))
console.log(
  'RegPilot ' +
    v +
    ' · ' +
    count +
    ' 个本地引用，' +
    anchors +
    ' 处页内跳转，' +
    images +
    ' 张功能截图。许可、版本和 ' +
    Object.keys(manuals.sha256).length +
    ' 份手册文件校验通过。',
)
