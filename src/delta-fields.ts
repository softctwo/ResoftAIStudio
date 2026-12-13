import { blankSource, infer, sameCol, type Sample, type Source } from './batch'
import type { Facts } from './deltas'

export const labels = {
  base: '独立应报',
  source: '源系统',
  built: '加工产出',
  before: '历史调前',
  ledger: '手工台账',
}
export type Stage = keyof typeof labels
export const stages = Object.keys(labels) as Stage[]
export type Column = {
  left: string
  right: string
  index: number
  label: string
  kind: string
  required: boolean
  currency: boolean
  count: number
}
export type Menu = {
  choices: Column[]
  roles: { id: Stage; name: string; kind: string }[]
  skipped: number
  limit: number
  maxCells: number
  empty: string
}
export type Input = {
  source: Source
  keys: string[]
  day: string
  currency: string
  columns: string[]
  basis: string
}
export type Config = { asof: string; fields: string[]; inputs: Partial<Record<Stage, Input>> }
export type Binding = Config & { stamp: string }
export type Cell = {
  raw?: string
  value?: string | null
  absent?: boolean
  error?: string
  line?: number
  lines?: number[]
  invalid?: boolean
}
export type Detail = {
  ref: string
  field: string
  ll: number
  rl: number
  left: Cell
  right: Cell
  cells: Partial<Record<Stage, Cell>>
  state: string
  errors: string[]
  signals: string[]
  steps: string[]
  current?: boolean
  historical?: boolean
}
export type SourceRecord = {
  stage: Stage
  role: string
  kind: string
  material: string
  name: string
  sha: string
  stats: { read: number; otherDay: number; otherCurrency: number; blank: number; valid: number }
  config: Input
  filled: number
}
export type Trace = {
  coverage: { changes: number; uncoveredKeys: number; other: boolean; full: boolean }
  config: Config
  columns: Column[]
  records: Detail[]
  sources: SourceRecord[]
  counts: Record<string, number>
  signals: Record<string, number>
  steps: Record<string, number>
  blocked: number
  issues: string[]
  shared: boolean
  keys: number
  stamp: string
}
export type Scan = Trace & { token: string }
export const names = ['本次偏离', '基准偏离', '两侧偏离', '无法核实']
export function blank(f: Facts, s: string[]): Input {
  return {
    source: blankSource(),
    keys: f.run.fields.map(() => ''),
    day: '',
    currency: '',
    columns: s.map(() => ''),
    basis: '',
  }
}
export function defaults(f: Facts, cols: Column[], role: Stage, s: Sample, ccy: boolean): Input {
  const { headers: h } = s
  const detected = infer(s, s, 'detail')
  const find = (...options: string[]) => options.reduce((v, k) => v || sameCol(k, h), '')
  const title = labels[role]
  const currency = ccy ? find('币种', '交易币种', 'currency', 'ccy', 'bz') : ''
  return {
    source: s.source,
    keys: f.run.fields.map(({ left, right }, i) =>
      find('键' + (i + 1) + ' · ' + left.slice(0, 100), left, right),
    ),
    day: find('报告日') || detected.dates.left,
    currency,
    columns: cols.map(({ left, right }, i) =>
      find(
        '取值' + (i + 1) + ' · ' + left.slice(0, 100),
        title + '_' + left,
        title + left,
        role + '_' + left,
        role + '_' + right,
        left,
        right,
      ),
    ),
    basis: '',
  }
}
export function ready(input?: Input, ccy = false) {
  if (!input?.source.id || !input.day || (ccy && !input.currency) || input.basis.trim().length < 4)
    return false
  const { keys, columns, day, currency } = input
  return (
    [...keys, ...columns].every(Boolean) &&
    new Set(keys).size === keys.length &&
    new Set(columns).size === columns.length &&
    !columns.some((c) => [...keys, day, currency].includes(c)) &&
    currency !== day
  )
}
export function display(raw?: string | null) {
  if (raw == null) return '—'
  if (raw === '') return '空串'
  return raw.trim() !== raw || /[\n\r\t]/.test(raw) ? JSON.stringify(raw) : raw
}
export function describe(trace: Trace) {
  const counts = Object.entries(trace.counts)
    .map(([s, n]) => s + ' ' + n + ' 处')
    .join('、')
  const steps = Object.entries(trace.steps)
    .map(([s, n]) => s + ' ' + n + ' 处')
    .join('、')
  const signals = Object.entries(trace.signals)
    .map(([s, n]) => s + ' ' + n + ' 处')
    .join('、')
  return [
    '按 ' +
      trace.config.asof +
      ' 的独立应报依据核实 ' +
      trace.keys +
      ' 个业务键、' +
      trace.records.length +
      ' 处字段差异。',
    counts + '。',
    !trace.coverage.full ? '本次仅覆盖部分调查事项。其他差异需另行核实。' : '',
    steps ? '取值在以下环节发生改变，' + steps + '。' : '',
    signals ? '待核线索包括' + signals + '。' : '',
    '请结合原始凭证、加工版本与业务授权核实原因。',
  ]
    .filter(Boolean)
    .join('')
}
