/** 工作台首页拆分后的附件分流回归。作者：张彦龙 */
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { homeAttachIntent } from '../src/homeAttach.ts'

test('home attachments keep the original pdf, mapping, batch and limit routes', () => {
  assert.deepEqual(homeAttachIntent([{ name: '合成发文.pdf', size: 1200 }], 0, undefined, ''), { kind: 'pdf' })
  assert.equal(
    homeAttachIntent([{ name: '合成发文.pdf', size: 1200 }], 1, undefined, '').kind,
    'pdf-error',
  )
  assert.equal(homeAttachIntent([{ name: '合成发文.pdf', size: 1200 }], 0, 'etl', '').kind, 'pdf-error')
  assert.deepEqual(homeAttachIntent([{ name: '字段映射.xlsx', size: 800 }], 0, undefined, ''), {
    kind: 'mapping',
  })
  assert.deepEqual(homeAttachIntent([{ name: 'loan.csv', size: 800 }], 0, 'etl', ''), { kind: 'mapping' })
  assert.deepEqual(homeAttachIntent([{ name: 'big.xlsx', size: 2097153 }], 0, undefined, ''), { kind: 'batch' })
  assert.deepEqual(
    homeAttachIntent(
      [
        { name: 'left.csv', size: 100 },
        { name: 'right.csv', size: 100 },
      ],
      0,
      undefined,
      '交付批次复测',
    ),
    { kind: 'batch' },
  )
  assert.equal(
    homeAttachIntent(
      [
        { name: 'a.txt', size: 10 },
        { name: 'b.txt', size: 10 },
        { name: 'c.txt', size: 10 },
      ],
      2,
      undefined,
      '',
    ).kind,
    'limit',
  )
  assert.deepEqual(homeAttachIntent([{ name: 'note.txt', size: 20 }], 0, undefined, ''), { kind: 'read' })
})

test('workbench entry renders the extracted home desk with the original labels', () => {
  const main = readFileSync(new URL('../src/main.tsx', import.meta.url), 'utf8')
  const pages = readFileSync(new URL('../src/WorkPages.tsx', import.meta.url), 'utf8')
  const home = readFileSync(new URL('../src/HomeDesk.tsx', import.meta.url), 'utf8')
  assert.match(main, /from '\.\/WorkPages'/)
  assert.match(pages, /from '\.\/HomeDesk'/)
  assert.match(pages, /<HomeDesk/)
  assert.doesNotMatch(main, /AI 实施助手/)
  for (const label of ['AI 实施助手', '项目研判', '交付缺口', '经验检索', '实施工具', '智能调度'])
    assert.match(home, new RegExp(label))
})
