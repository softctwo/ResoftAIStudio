/** Mapping 保存与验证对话框的启用和勾选规则。作者：张彦龙 */
import type { Sheet } from './mappingBook'

export function mappingRunDisabled(selectedRules: number[], count: string, date: string) {
  return !selectedRules.length || !Number.isInteger(+count) || +count < 1 || +count > 500 || !date
}

export function mappingToggleRule(selected: number[], rowNo: number, checked: boolean) {
  return checked ? [...selected, rowNo] : selected.filter((n) => n !== rowNo)
}

export function mappingCreateDisabled(
  creating: string,
  scenario: string,
  physical: string,
  subject: string,
  tables?: Sheet,
) {
  return (
    !scenario.trim() ||
    (creating === '新增目标表' &&
      (!physical.trim() ||
        !subject.trim() ||
        (tables?.rows.slice(1) || []).some((row) => row[1].toLowerCase() === physical.trim().toLowerCase())))
  )
}
