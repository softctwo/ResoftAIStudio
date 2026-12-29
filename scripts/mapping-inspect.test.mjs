/** Mapping 字段配置面板拆分后的编辑补丁回归。作者：张彦龙 */
import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { test } from 'node:test'
import { mappingAdoptSource, mappingColumnPatch, mappingRuleChoice } from '../src/mappingInspectEdits.ts'

const operations = ['直取', '去空格', '字典转换', '组合取值']

test('changing a mapping rule clears dependent default, dictionary and related field', () => {
  assert.deepEqual(mappingColumnPatch(5, '字典转换'), { 5: '字典转换', 6: '', 7: '', 9: '' })
  assert.deepEqual(mappingColumnPatch(4, 'LOAN_NO'), { 4: 'LOAN_NO' })
})

test('adopting a suggested source keeps the current rule or falls back to direct copy', () => {
  assert.deepEqual(mappingAdoptSource(['合成源', 'LOAN_SRC', 'LOAN_NO'], '去空格'), {
    2: '合成源',
    3: 'LOAN_SRC',
    4: 'LOAN_NO',
    5: '去空格',
  })
  assert.equal(mappingAdoptSource(['合成源', 'LOAN_SRC', 'LOAN_NO'], '')[5], '直取')
  assert.equal(mappingRuleChoice('字典转换', operations), '字典转换')
  assert.equal(mappingRuleChoice('自定义说明', operations), '')
})

test('mapping entry renders the extracted field inspector with the original labels', () => {
  const mapping = readFileSync(new URL('../src/Mapping.tsx', import.meta.url), 'utf8')
  const design = readFileSync(new URL('../src/MappingDesign.tsx', import.meta.url), 'utf8')
  const panel = readFileSync(new URL('../src/MappingInspect.tsx', import.meta.url), 'utf8')
  assert.match(mapping, /from '\.\/MappingDesign'/)
  assert.match(mapping, /<MappingDesign/)
  assert.match(design, /from '\.\/MappingInspect'/)
  assert.match(design, /<MappingInspect/)
  assert.doesNotMatch(mapping, /function inspectorPanel/)
  assert.match(panel, /from '\.\/mappingInspectEdits'/)
  assert.equal(existsSync(new URL('../src/mappingInspect.ts', import.meta.url)), false)
  for (const label of ['字段配置', '加工逻辑', '取数建议', '本地模型复核', '访谈纪要'])
    assert.match(panel, new RegExp(label))
})
