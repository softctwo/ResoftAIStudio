/** 工作台主区页面拆分后的挂载回归。作者：张彦龙 */
import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { test } from 'node:test'

test('workbench entry mounts the extracted workspace pages', () => {
  const main = readFileSync(new URL('../src/main.tsx', import.meta.url), 'utf8')
  const pages = readFileSync(new URL('../src/WorkPages.tsx', import.meta.url), 'utf8')
  assert.match(main, /from '\.\/WorkPages'/)
  assert.match(main, /<WorkPages/)
  assert.doesNotMatch(main, /<HomeDesk/)
  assert.doesNotMatch(main, /page === '任务中心'/)
  assert.doesNotMatch(main, /page === '全部智能体'/)
  assert.equal(existsSync(new URL('../src/workPages.ts', import.meta.url)), false)
  assert.match(pages, /from '\.\/HomeDesk'/)
  assert.match(pages, /<HomeDesk/)
  for (const label of ['任务中心', '全部智能体', '补录台账', 'ETL 开发', '问题台账', '项目交付'])
    assert.match(pages, new RegExp(label))
})

test('extracted workspace pages keep keep-alive mounts and original page labels', () => {
  const pages = readFileSync(new URL('../src/WorkPages.tsx', import.meta.url), 'utf8')
  assert.match(pages, /hidden=\{page !== '补录台账'\}/)
  assert.match(pages, /hidden=\{page !== '差异调查'\}/)
  assert.match(pages, /hidden=\{page !== '质量规则'\}/)
  assert.match(pages, /hidden=\{page !== '需求访谈'\}/)
  assert.match(pages, /hidden=\{page !== 'ETL 开发'\}/)
  assert.match(pages, /ledger=\{ledgerLink\}/)
  assert.match(pages, /<ModelDesk message=\{message\} \/>/)
})
