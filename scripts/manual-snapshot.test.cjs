const { test } = require('node:test')
const assert = require('node:assert/strict')
const { createHash } = require('node:crypto')
const { mkdirSync, mkdtempSync, rmSync, writeFileSync, appendFileSync } = require('node:fs')
const { join, resolve } = require('node:path')
const { tmpdir } = require('node:os')
const published = require('./manual-snapshot.json')
const checks = import('./manual-snapshot.mjs')

test('the published manual set matches the approved baseline without relying on git', async () => {
  const { checkManualSnapshot } = await checks
  const names = Object.keys(published.sha256)
  assert(names.includes('manuals/README.md'))
  assert(names.includes('manuals/01-acceptance.xlsx'))
  assert(names.some((name) => name.startsWith('manuals/screens/')))
  for (const suffix of ['.pdf', '.docx', '.md'])
    assert.equal(names.filter((name) => name.endsWith(suffix) && !name.endsWith('/README.md')).length, 5)
  assert.deepEqual(checkManualSnapshot(resolve(__dirname, '..'), published), [])
})

test('accepts checkout line endings in Markdown and reports edited and missing artifacts individually', async (t) => {
  const { checkManualSnapshot } = await checks
  const root = mkdtempSync(join(tmpdir(), 'regpilot-manual-test-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  mkdirSync(join(root, 'manuals', 'screens'), { recursive: true })
  const sha256 = {}
  const files = [
    'manuals/README.md',
    'manuals/01-acceptance.xlsx',
    'manuals/screens/figure.png',
    'manuals/summary.pdf',
    'manuals/design.docx',
  ]
  for (const file of files) {
    writeFileSync(join(root, file), file.endsWith('.md') ? 'A\r\nB' : 'A\nB')
    sha256[file] = createHash('sha256').update('A\nB').digest('hex')
  }
  const fixture = { version: '1.2.3', sha256 }
  assert.deepEqual(checkManualSnapshot(root, fixture), [])
  for (const [i, file] of files.entries()) {
    if (i === 4) rmSync(join(root, file))
    else if (i === 3) writeFileSync(join(root, file), 'A\r\nB')
    else appendFileSync(join(root, file), '!')
    assert.deepEqual(
      checkManualSnapshot(root, fixture).map((s) => s.split(' ').at(-1)),
      files.slice(0, i + 1),
    )
  }
})

test('incomplete manifests and paths outside the snapshot are rejected', async () => {
  const { checkManualSnapshot } = await checks
  for (const fixture of [
    {},
    { version: '1.2.3', sha256: {} },
    { version: '1.2.3', sha256: { 'manuals/../README.md': '0'.repeat(64) } },
  ])
    assert.equal(checkManualSnapshot(__dirname, fixture).length, 1)
})
