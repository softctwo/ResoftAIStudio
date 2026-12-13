import { bounds } from './rule-order'

type Props = {
  kind: string
  value: string
  target: string
  fields: string[]
  name?: string
  change: (field: string) => void
}

export function BoundField({ kind, value, target, fields, name, change }: Props) {
  const sign = bounds[kind]?.[2]
  return (
    <select
      aria-label={name}
      value={value}
      title={sign ? target + ' ' + sign + ' ' + (value || '对照列') : undefined}
      onChange={(e) => change(e.target.value)}
    >
      <option value="">选择对照列</option>
      {value && !fields.includes(value) && (
        <option value={value} disabled>
          {value}（表头缺失）
        </option>
      )}
      {fields.map((h) => (
        <option key={h} value={h} disabled={h === target || h.length > 64}>
          {sign && sign + ' '}
          {h}
        </option>
      ))}
    </select>
  )
}
