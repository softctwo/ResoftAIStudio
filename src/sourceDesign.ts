import type { Item, Summary } from './interview'

export type TableChoice = {
  asset: string
  system: string
  table: string
  label: string
  version: number
  matches: number
  essential: number
  ambiguous: number
  usable: number
  exact: number
  fields: number
  anchor: number
}
export type Suggestions = {
  tables: TableChoice[]
  offset: number
  total: number
  required: number
  gaps: number
  scene: string
  version: number
}
export type Column = {
  field: string
  name: string
  type: string
  nullable: string
  key: string
  domain: string
  tableName: string
  line: number
  change: string
}
export type Option = {
  field: string
  direct: boolean
  level: number
  reason: string
  alerts: string[]
  block: string
}
export type Target = {
  id: string
  line: number
  field: string
  name: string
  type: string
  key: string
  required: string
  domain: string
  system: string
  table: string
  origin: string
  originType: string
  rule: string
  locked: string
  ranked: Option[]
  recommended: string
  safe: boolean
  total: number
}
export type Draft = {
  id: string
  created: number
  note: string
  actor: string
  book: number
  version: number
  amount: number
}
export type Match = {
  drafts: Draft[]
  primary: boolean
  token: string
  source: { id: string; version: number; system: string; digest: string }
  scene: string
  version: number
  table: string
  rows: Target[]
  columns: Column[]
  safe: number
  locked: number
}
export type Choice = { id: string; field: string; direct: boolean }
export type Pick = Choice & { review: Option }
export type Selection = Choice & {
  line: number
  target: string
  sourceName: string
  sourceType: string
  sourceLine: number
  reason: string
  alerts: string[]
  manual: boolean
}
type Result = {
  ready: boolean
  total: number
  eligible: number
  errors: number
  warnings: number
  target: string
  label: string
  reason: string
}
type Finding = { sheet: string; rowNo: number; message: string; suggestion: string; severity: string }
export type Impact = Summary & {
  manual: number
  direct: number
  beforeInfo: Result
  afterInfo: Result
  next: Finding[]
}
export type Preview = { stamp: string; impact: Impact; selections: Selection[]; changes: Item[] }
export type Suggestion = { mode: string; note: string; count: number; option?: Option | null }
export type Payload = { asset: string; scene: string; table: string; version: number; token: string }
export const payload = (m: Match): Payload => ({
  asset: m.source.id,
  version: m.version,
  scene: m.scene,
  table: m.table,
  token: m.token,
})
export const optionsFor = (p: Record<string, Pick>): Choice[] =>
  Object.values(p).map(({ id, field, direct }) => ({ id, field, direct }))
export const groupNames = ['全部', '可批选', '待核实', '无候选', '已保留', '已勾选']
export const category = (r: Target) =>
  r.locked ? '已保留' : r.safe ? '可批选' : r.total ? '待核实' : '无候选'
export const recommended = (r: Target) => r.ranked.find((e) => e.field === r.recommended)
export const required = (t: Target) => t.required === 'Y' || t.key === 'Y'
