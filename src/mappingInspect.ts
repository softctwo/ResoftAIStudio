/** Mapping 字段配置面板的编辑补丁。作者：张彦龙 */

export function mappingColumnPatch(col: number, value: string) {
  return col === 5 ? { 5: value, 6: '', 7: '', 9: '' } : { [col]: value }
}

export function mappingAdoptSource(source: string[], rule: string) {
  return { 2: source[0], 3: source[1], 4: source[2], 5: rule || '直取' }
}

export function mappingRuleChoice(rule: string, operations: readonly string[]) {
  return operations.includes(rule) ? rule : ''
}
