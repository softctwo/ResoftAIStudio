/** Mapping 保存与验证对话框拆分后的启用和勾选回归。作者：张彦龙 */
import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { test } from 'node:test'
import { mappingCreateDisabled, mappingRunDisabled, mappingToggleRule } from '../src/mappingDialogRules.ts'

test('save and verify dialogs keep the original run, toggle and create guards', () => {
  assert.equal(mappingRunDisabled([2], '24', '2026-11-30'), false)
  assert.equal(mappingRunDisabled([], '24', '2026-11-30'), true)
  assert.equal(mappingRunDisabled([2], '0', '2026-11-30'), true)
  assert.equal(mappingRunDisabled([2], '501', '2026-11-30'), true)
  assert.equal(mappingRunDisabled([2], '24', ''), true)
  assert.deepEqual(mappingToggleRule([2], 3, true), [2, 3])
  assert.deepEqual(mappingToggleRule([2, 3], 2, false), [3])
  const tables = { name: '目标表目录', rows: [['目标表编号', '物理表名'], ['T1', 'LOAN_ACCT']] }
  assert.equal(mappingCreateDisabled('新增目标表', '场景甲', 'LOAN_ACCT', '贷款', tables), true)
  assert.equal(mappingCreateDisabled('新增目标表', '场景甲', 'LOAN_NEW', '贷款', tables), false)
  assert.equal(mappingCreateDisabled('新增取数场景', '场景甲', '', '', tables), false)
  assert.equal(mappingCreateDisabled('新增取数场景', '  ', '', '', tables), true)
})

test('mapping entry mounts the extracted save and verify dialogs with the original labels', () => {
  const mapping = readFileSync(new URL('../src/Mapping.tsx', import.meta.url), 'utf8')
  const dialogs = readFileSync(new URL('../src/MappingDialogs.tsx', import.meta.url), 'utf8')
  assert.match(mapping, /from '\.\/MappingDialogs'/)
  assert.match(mapping, /<MappingDialogs/)
  assert.doesNotMatch(mapping, /确认保存/)
  assert.doesNotMatch(mapping, /每表造数行数/)
  assert.match(dialogs, /from '\.\/mappingDialogRules'/)
  assert.equal(existsSync(new URL('../src/mappingDialogs.ts', import.meta.url)), false)
  for (const label of ['确认保存', '变更说明', '每表造数行数', '继续监管数据测试', '确认新增'])
    assert.match(dialogs, new RegExp(label))
})
