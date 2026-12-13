const assert = require('node:assert/strict')
const { test } = require('node:test')
const { selected } = require('./package-shared.cjs')

test('macOS and Windows copy application sources and reviewed samples only', () => {
  for (const rel of [
    'server/app.py',
    'server/source_design.py',
    'server/__init__.py',
    'desktop/hub.cjs',
    'desktop/hub.css',
    'dist/assets/main-Ea_b45.js',
    'dist/references.html',
    'desktop/reference-preload.cjs',
    'desktop/reference-window.cjs',
    'dist/pdfjs/wasm/LICENSE_QCMS',
    'dist/pdfjs/cmaps/UniGB-UCS2-H.bcmap',
    'dist/pdfjs/standard_fonts/LiberationSans-Regular.ttf',
    'server/samples/policy.txt',
  ])
    assert(selected(rel), rel)
  for (const rel of [
    'server/test_deploy.py',
    'server/samples/custom.csv',
    'server/samples/backup.md',
    'server/../test.py',
    'server/.env',
    'dist/app.json',
    'dist/other.html',
    'dist/assets/originals.zip',
    'dist/assets/deep/temp.js',
    'desktop/package-shared.cjs',
    'desktop/endpoints.test.cjs',
    'desktop/release/sandbox.db',
    'server/local/db.py',
    'dist/credentials.txt',
    'server/samples/nested/test.csv',
    'team-addresses.json',
    'dist/pdfjs/secret',
    'server\\samples\\private.csv',
    'server/.data/deploy.json',
    'release/records.rpvault',
  ])
    assert(!selected(rel), rel)
})
