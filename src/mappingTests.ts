import { toCSV } from './DataGrid'

export function mappingTests(mapping: string) {
  const fields = JSON.parse(mapping).rows as {
    targetField: string
    required: string
    key: string
    targetName: string
  }[]
  const rules = fields
    .filter((r) => r.required === 'Y' || r.key === 'Y')
    .slice(0, 48)
    .map((r, i) => [
      'R' + (i + 1),
      r.targetField,
      'required',
      '',
      (r.targetName || r.targetField) + '不能为空',
    ])

  return toCSV([['id', 'field', 'check', 'arg', 'message'], ...rules])
}
