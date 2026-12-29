/** Mapping 字段设计面板拆分后的筛选回归。作者：张彦龙 */
import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { test } from 'node:test'
import { mappingDesignOptions } from '../src/mappingDesignFilter.ts'

const fields = [
  {
    m: { n: 1, v: [] },
    f: undefined,
    t: ['LOAN_NO', '贷款编号'],
    v: ['直取', 'LOAN_SRC'],
    row: { rowNo: 2, targetField: 'LOAN_NO', targetName: '贷款编号' },
  },
  {
    m: { n: 2, v: [] },
    f: undefined,
    t: ['BAL', '余额'],
    v: ['待配置', ''],
    row: { rowNo: 3, targetField: 'BAL', targetName: '余额' },
  },
]

test('field design search and status filters keep the original matching rules', () => {
  assert.deepEqual(
    mappingDesignOptions(fields, '贷款', '全部字段', [2]).map((field) => field.row.rowNo),
    [2],
  )
  assert.deepEqual(
    mappingDesignOptions(fields, '', '可执行', [2]).map((field) => field.row.rowNo),
    [2],
  )
  assert.deepEqual(
    mappingDesignOptions(fields, '', '待完善', [2]).map((field) => field.row.rowNo),
    [3],
  )
  assert.deepEqual(
    mappingDesignOptions(fields, '', '待完善').map((field) => field.row.rowNo),
    [2, 3],
  )
  assert.deepEqual(mappingDesignOptions(fields, '', '可执行'), [])
  assert.deepEqual(
    mappingDesignOptions(fields, 'LOAN_SRC', '全部字段', [2]).map((field) => field.row.rowNo),
    [2],
  )
})

test('mapping entry keeps the extracted field design panel and its search filter bindings', () => {
  const mapping = readFileSync(new URL('../src/Mapping.tsx', import.meta.url), 'utf8')
  const panel = readFileSync(new URL('../src/MappingDesign.tsx', import.meta.url), 'utf8')
  assert.match(mapping, /from '\.\/MappingDesign'/)
  assert.match(mapping, /<MappingDesign/)
  assert.match(mapping, /search=\{search\}/)
  assert.match(mapping, /setSearch=\{setSearch\}/)
  assert.match(mapping, /filter=\{filter\}/)
  assert.match(mapping, /setFilter=\{setFilter\}/)
  assert.doesNotMatch(mapping, /search=\{filter\}/)
  assert.doesNotMatch(mapping, /filter=\{search\}/)
  assert.doesNotMatch(mapping, /className="mp-results"/)
  assert.match(panel, /from '\.\/mappingDesignFilter'/)
  assert.match(panel, /from '\.\/MappingInspect'/)
  assert.equal(existsSync(new URL('../src/mappingDesign.ts', import.meta.url)), false)
  for (const label of ['查找字段、源表或逻辑', '新增字段', '目标字段', '加工逻辑', '没有匹配的字段'])
    assert.match(panel, new RegExp(label))
})
