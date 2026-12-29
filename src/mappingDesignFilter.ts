/** Mapping 字段设计列表筛选。作者：张彦龙 */
import type { CanonicalField } from './mappingBook'

export function mappingDesignOptions(
  canonical: CanonicalField[],
  search: string,
  filter: string,
  eligible?: number[],
) {
  const term = search.trim().toLowerCase()
  return canonical.filter(
    (field) =>
      field.t.concat(field.v).join(' ').toLowerCase().includes(term) &&
      (filter === '全部字段' ||
        (filter === '待完善' ? !eligible?.includes(field.row.rowNo) : eligible?.includes(field.row.rowNo))),
  )
}
