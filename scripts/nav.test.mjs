/** 工作台导航拆分后的页面顺序回归。作者：张彦龙 */
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

const nav = readFileSync(new URL('../src/nav.ts', import.meta.url), 'utf8')
const domain = readFileSync(new URL('../src/domain.ts', import.meta.url), 'utf8')
const main = readFileSync(new URL('../src/main.tsx', import.meta.url), 'utf8')

function quoted(block) {
  return [...block.matchAll(/'([^']+)'/g)].map((match) => match[1])
}

test('sidebar pages keep the original workbench order', () => {
  const pages = quoted(nav.slice(nav.indexOf('export const pages'), nav.indexOf('export const navIcons')))
  const groupBlock = domain.slice(domain.indexOf('export const groups'), domain.indexOf('export const statuses'))
  const groups = [...groupBlock.matchAll(/^\s{2}(?:'([^']+)'|([^\s:]+)):/gm)].map((match) => match[1] || match[2])
  assert.deepEqual(pages, [
    '工作台',
    '任务中心',
    '项目资产',
    '问题台账',
    '交付经验库',
    '产品需求池',
  ])
  assert.match(nav, /\.\.\.Object\.keys\(groups\)/)
  assert.deepEqual(groups, ['法规与需求', 'ETL 开发', '数据测试', '数据比对', '合规校验', '项目交付', '应用部署'])
  assert.match(main, /from '\.\/nav'/)
  assert.doesNotMatch(main, /const pages = \[/)
})

test('extra navigation labels and icon slots stay aligned with the sidebar', () => {
  const extra = quoted(nav.slice(nav.indexOf('export const extraNav')))
  const icons = nav
    .slice(nav.indexOf('export const navIcons'), nav.indexOf('export const extraNav'))
    .split('\n')
    .map((line) => line.trim().replace(/,$/, ''))
    .filter((line) => /^[A-Z][A-Za-z0-9]+$/.test(line))
  assert.deepEqual(extra, [
    '交付批次',
    '需求访谈',
    '质量规则',
    '差异调查',
    '补录台账',
    '团队与审计',
    '模型与语音',
  ])
  assert.equal(icons.length, 20)
  assert.equal(new Set([...quoted(nav), ...extra]).size, quoted(nav).length)
  for (const [label, index] of [
    ['extraNav[0]', 13],
    ['extraNav[1]', 15],
    ['extraNav[2]', 16],
    ['extraNav[3]', 17],
    ['extraNav[4]', 18],
    ['extraNav[5]', 14],
    ['extraNav[6]', 19],
  ])
    assert.match(main, new RegExp(`nav\\(${label.replace('[', '\\[').replace(']', '\\]')}, ${index}\\)`))
})
