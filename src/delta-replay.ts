import type { Source, Sample } from './batch'

export type SourceSpec = {
  key: string
  physical?: string
  aliases?: string[]
  table: string
  role: string
  fields: string[]
  system: string
  versions: number[]
}
export type Binding = { key: string; source: Source; columns: Record<string, string> }
export type Choice = Binding & { sample?: Sample }
type Origin = { version: number; id: string; actor: string; created: number; bindings: Binding[] }
export type Flow = {
  ref: string
  system: string
  physical: string
  alias: string
  field: string
  way: string
  op: string
  unit: string
  dest: string
  line: number
  sourceLine: number
  predicate: string
  identity: string[]
  join: string[]
  missing: string
  extra: string
  group: string
  role: string
  evidence: string
}
export type Part = {
  subtotal: string | null
  count: number
  status: string
  examples: { line: number; keys: string[]; raw: string; amount: string }[]
}
export type Roll = {
  currency: string
  count: number
  reported: string
  computed: string
  residual: string
  gross: string
  current: number
  baseline: number
  unresolved: number
}
type Meta = {
  terms?: Flow[]
  index: number
  id: string
  source: string
  system: string
  rule: string
  row: number
  target: string
}
export type Edition = {
  version: number
  table: string
  digest: string
  where: string
  sqlStamp: string
  keys: string[]
  columns: Meta[]
}
export type Plan = {
  editions: Edition[]
  sources: SourceSpec[]
  keys: string[]
  targets: string[]
  money: boolean
  currency: boolean
  pairs: number
  cells: number
  skipped: number
  canCompare: boolean
  reason: string
  units: string[]
  recent: Origin[]
}
export type Options = {
  mapping: string
  date: string
  dual: boolean
  linkedSide?: string
  keys: string[]
  unit: string
  currency: string
  basis: string
  bindings: Binding[]
}
export type Pin = Options & { stamp: string }
type Point = { table: string; field: string; line?: number; raw?: string | null; absent?: boolean }
type Output = {
  parts?: Part[]
  state: string
  line?: number
  error?: string
  raw?: string | null
  value?: string | null
  sources?: Point[]
  substitution?: string
}
export type Row = {
  movement?: {
    total: string
    unit: string
    sources: {
      ref: string
      system: string
      physical: string
      amounts: string[]
      rows: number[]
      change: string
      delta: string
    }[]
  }
  reconciliation?: {
    reported: string
    computed: string
    residual: string
    current: string
    baseline: string
    unresolved: string[]
  }
  ref: string
  key: string[]
  currency: string
  field: string
  kind: string
  rule: string
  index: number
  original: { value?: string; raw: string }[]
  values: Output[]
  state: string
}
export type Execution = Edition & {
  stats: Record<string, number>
  substitutions: Record<string, number>
  projected: number
  excluded: number
  issues: number
  issueTypes: { field: string; reason: string; count: number }[]
  inputs: { table: string; rows: number }[]
}
export type Trace = {
  reconciliation?: Roll[]
  config: Omit<Options, 'bindings'> & {
    bindings: (Binding & { sha: string; name: string; physical?: string; system?: string })[]
  }
  editions: Execution[]
  results: Row[]
  counts: Record<string, number>
  skipped: number
  keys: number
  tolerance: string
  ready: number
  stamp: string
  token?: string
}
export const label = (v?: string | null) =>
  v === undefined ? '—' : v === null ? 'SQL NULL' : v === '' ? '空串' : v.trim() === v ? v : JSON.stringify(v)
export const stats = (counts: Record<string, number>) =>
  Object.entries(counts)
    .map(([k, v]) => k + ' ' + v)
    .join('　')
export function ready(src: SourceSpec, c?: Choice) {
  if (!c?.source.id) return false
  const values = src.fields.map((k) => c.columns[k])
  return (
    values.every((v) => v && (!c.sample || c.sample.headers.includes(v))) &&
    new Set(values.map((s) => s.toLowerCase())).size === values.length
  )
}
export function fact(t: Trace) {
  const versions = t.editions.map((e) => 'V' + e.version).join('、')
  const notes = t.editions
    .filter((e) => e.issues)
    .map((e) => 'V' + e.version + ' 存在 ' + e.issues + ' 项执行异常')
  return [
    versions +
      ' 按 ' +
      t.config.date +
      ' 同一快照重放 ' +
      t.keys +
      ' 个业务键，' +
      t.ready +
      ' / ' +
      t.results.length +
      ' 处可核实。',
    stats(t.counts) + '。',
    ...(t.reconciliation || [])
      .slice(0, 3)
      .map(
        (r) =>
          (r.currency || '未分币种') +
          ' 按关联版对应' +
          t.config.linkedSide +
          '计算，报送差额 ' +
          r.reported +
          ' 元，回放差额 ' +
          r.computed +
          ' 元，余差 ' +
          r.residual +
          ' 元，有 ' +
          r.unresolved +
          ' 项单侧超差。',
      ),
    notes.length ? notes.join('，') + '。' : '',
    '还需以当期运行日志、发布记录及独立复算确认实际原因。',
  ].join('')
}
