import { api, saveBlob } from './domain'
import { requireLogin } from './Access'
import type { CheckRule } from './quality'
import type { WireSource } from './wire'

export type Layer = 'source' | 'mart' | 'report' | 'wire'
export type ReturnLayer = 'report' | 'wire'
export type Fields = Record<string, string>
export type Scope = { day: string; orgs: string[]; batch: string }
export type View = {
  id: string
  label: string
  layer: Layer
  table: string
  schema: string
  columns: string[]
  scope: Fields
  fields: Fields
  unit: string
  titles: Fields
  dateFormat: string
  engine: string
  dialect: string
}
export type Profile = {
  id: string
  label: string
  vendor: string
  demo: boolean
  orgs: string[]
  limit: number
  views: View[]
  stamp: string
  example?: { day: string; batches: string[] }
}
export type BookBinding = {
  id: string
  digest: string
  columnMap: Fields
  notes?: Fields
  manual: number
  confirmed: boolean
}
export type Binding = {
  id: string
  unit: string
  fields: Fields
  rules: CheckRule[]
  books: BookBinding[]
}
export type HistorySpec =
  WireSource | { example: true } | { method: 'cells'; id: string; sheet: string; pins: string }
export type History = {
  sha: string
  source: HistorySpec
  fields: Fields
  unit: string
  headers?: string[]
  name?: string
}
export type Metric = { code: string; name: string; method: string; where: string; codes: string }
export type Draft = {
  name: string
  profile: string
  stamp: string
  scope: Scope
  bindings: Binding[]
  mode: string
  options: {
    currencies: string
    states: string
    keyBytes: number
    allowNegative: boolean
    encoding: string
    combine: string
    extra: string[]
  }
  metrics: Metric[]
  history: Partial<Record<ReturnLayer, History>>
}
export type Run = {
  id: string
  profile: string
  name: string
  day: string
  batch: string
  mode: string
  actor: string
  created: number
  groups: number
  issues: number
  blockers: number
  state: string
  step: string
  digest: string
  demo: boolean
  parent: string
}
export type QueryLog = {
  id: string
  actor: string
  created: number
  view: string
  profile: string
  scope: Scope
  operation: string
  operationLabel?: string
  scanned: number
  returned: number
  proof: string
}
export type Ruleset = {
  id: string
  title: string
  revision: number
  digest: string
  start: string
  end: string
  document: string
  demo: boolean
  nrules: number
}
export type Catalog = {
  profiles: Profile[]
  drafts: Record<string, Draft>
  error: string
  notice: string
  books: Ruleset[]
  plans: { id: string; name: string; revision: number; actor: string; created: number; profile: string }[]
  runs: Run[]
  logs: QueryLog[]
}
export const practiceNotice = '当前为演练或快照'
export function practiceOrSnapshot(project: string, profile: Profile) {
  return project !== 'huadong' && (profile.demo || profile.views.some((view) => view.engine !== 'dbx'))
}
export const semanticBinding = (bound: Binding) => ({
  unit: bound.unit,
  fields: Object.fromEntries(Object.entries(bound.fields).filter(([k, c]) => !/^x\d+$/.test(k) && c)),
})
export type Analysis = {
  workbook: string
  lineage: {
    branch: number
    line: number
    target: string
    method: string
    note: string
    caution: boolean
    sources: string[]
  }[]
  diagnostics: string[]
  ideas: Record<string, { fields: Fields; candidates: Record<string, string[]> }>
  suggestions: { view: string; column: string; role: string; reason: string; status: string }[]
  signals: { label: string; line: number; token: string }[]
  steps: string[]
  questions: string[]
  model: boolean
  excerptDigest: string
}
export type Preview = {
  token: string
  scope: Scope
  mode: string
  contract: string
  history: Record<string, History & { unmapped: string[] }>
  views: {
    id: string
    sql: string
    label: string
    layer: Layer
    unit: string
    rules: number
    books: string[]
    unmapped: string[]
  }[]
  metrics: Metric[]
}
export type QueryPreview = {
  token: string
  engine: string
  schemaDigest: string
  scope: Scope
  plan: {
    summary: string
    sql: string
    limit: number
    columns: string[]
    aggregate: boolean
    exception?: { field: string; check: 'format' | 'blank' | 'present' }
    field: string
    groups: string[]
    follow?: { step: number; action: string; previous: string; inherited: number }
    operation: string
    filters: { field: string; operator: string; operand: string }[]
    exact: [string, string][]
    control?: { operation: string; summary: string; rowDigest: string; count: number; split?: string }
  }
}
export type QueryResult = {
  id: string
  receipt: { facts: Record<string, unknown>; tag: string }
  recheckKey?: string
  scanned: number
  filtered: number
  ignored: number
  total: number
  headers: string[]
  rows: (string | null)[][]
  truncated: boolean
  digest: string
  average: boolean
  transferred?: number
  detailKey?: string
  followKey?: string
  unavailable?: string[]
  splitFields?: string[]
  canSplit?: boolean[]
}
export type BatchComparison = {
  original: string
  batch: string
  groups: string[]
  metrics: string[]
  totals: Record<string, number>
  rows: {
    state: string
    group: (string | null)[]
    before: string[] | null
    after: string[] | null
    changes: (string | null)[]
  }[]
  digest: string
  empty: boolean
}
export type RetestResult = QueryResult & { comparison: BatchComparison; blocked: string[] }
export type PairPreview = {
  token: string
  summary: string
  keys: string[]
  scopes: [Scope, Scope]
  sql: [string, string]
  counts: [number, number]
  columns: string[]
}
export type PairResult = QueryResult & {
  contribution: {
    keys: string[]
    target: string
    label: string
    before: number
    after: number
    matched: number
    change: string
    effects: { state: string; rows: number; count: number; value: string }[]
  }
}

export const packet = ({ receipt, headers, rows }: QueryResult) => ({ receipt, headers, rows })
export const exportQuestions = (project: string, path: QueryResult[]) =>
  downloadMart(
    { op: 'queryBook', project, chain: path.map(packet) },
    '数据库问数-' + (path.at(-1)?.id.slice(0, 10) ?? '内部核对') + '.xlsx',
  )
type Finding = {
  stage: string
  check: string
  level: string
  reason: string
  field: string
  expected: string
  actual: string
  delta: string
  ref: string
  advice: string
}
export type LookupPlan = {
  token: string
  profile: string
  key: string
  scope: Scope
  options: Draft['options']
  limit: number
  roles: string[]
  notice: string
  bindings: {
    id: string
    layer: Layer
    label: string
    table: string
    unit: string
    sql: string
    scope: Fields
    fields: Fields
  }[]
}
export type LookupAnswer = {
  total: number
  outcome: string
  advice: string
  workbook: string
  checks: number
  digest: string
  issues: (Finding & { key: string })[]
  labels: string[]
  stages: Fields
  evidence: {
    id: string
    layer: Layer
    label: string
    unit: string
    digest: string
    rows: { ref: string; changed: number[]; values: (string | null)[]; yuan: string | null }[]
  }[]
}
export type Trace = {
  group: string
  key: string
  first: string
  advice: string
  change: string
  hits: number
  additional: number
  stages: string[]
  rows: { ref: string; layer: string; value: string; fields: Fields }[]
  issues: Finding[]
}
export type Result = {
  run: Run
  draft: Draft
  items: Trace[]
  total: number
  page: number
  books: number
  events: string[]
  fingerprint: string
  overflow?: {
    saved: number
    extra: number
    traces?: number
    limit: number
    orgs: string[]
    splits: string[][]
  } | null
  changes: Record<string, number>
  ruleCount: number
  metricCount: number
  stages: {
    id: string
    title: string
    rows: number
    checked: number
    skipped: number
    issues: number
    blockers: number
    state: string
  }[]
  inputs: {
    id: string
    layer: string
    label: string
    digest: string
    rows: number
    totalGroups: number
    totals: { org: string; currency: string; rows: number; amount: string }[]
  }[]
  tickets: Record<string, { id: string; status: string; owner: string; last: string }>
  metrics: (Metric & {
    org: string
    currency: string
    rows: number
    expected: string
    actual: string
    delta: string
    history: string
    historyDelta: string
    basis: string
    explain: boolean
  })[]
  counts: {
    view: string
    group: string
    field: string
    code: string
    logical: string
    citation: string
    level: string
    message: string
    checked: number
    failed: number
    skipped: number
    check: string
    arg: string
  }[]
  absent: { group: string; key: string; first: string; hits: number }[]
}
export type Breakdown = {
  layer: 'source' | 'wire' | 'pastWire'
  title: string
  reason: string
  selected: number
  total: string
  increase: string
  decrease: string
  delta: string
  changes: number
  remainder: string
  tied: boolean
  items: {
    key: string
    group: string
    mart: string
    other: string
    delta: string
    refs: string
    linked: boolean
  }[]
}
export type Request = <T>(op: string, body?: object) => Promise<T>
export type Do = (label: string, fn: () => Promise<void>) => void
export type Schema = Record<string, { name: string; type: string; nullable: boolean }[]>
export const martApi =
  (project: string, actor: string): Request =>
  <T>(op: string, body: object = {}) =>
    api<T>('mart', { ...body, project, op, actor })
export const layers: Record<Layer, string> = {
  source: '源系统',
  mart: '集市明细',
  report: '报表指标',
  wire: '报送明细',
}
export const modes: Fields = { history: '存量报送', first: '首次报送', mart: '仅集市' }
export const stages: Fields = {
  source: '源系统质量',
  mart: '集市质量',
  etl: '源到集市',
  metric: '指标复算',
  report: '报表质量',
  wire: '报文质量',
  detail: '集市到报文',
  pastReport: '历史报表',
  pastWire: '历史报文',
}
export const roleNames: Fields = {
  day: '报告日',
  org: '机构',
  batch: '批次',
  key: '业务键',
  second: '附加键',
  currency: '币种',
  value: '金额',
  state: '风险分类',
  product: '产品',
}
export const titles = (draft: Draft): Fields => ({
  ...roleNames,
  ...Object.fromEntries(draft.options.extra.map((x, i) => ['x' + (i + 1), x])),
})
export const units = ['分', '元', '千元', '万元', '亿元']
export const hasOutput = (v: View): v is View & { layer: ReturnLayer } =>
  v.layer === 'report' || v.layer === 'wire'
export const ready = (s: Scope) => !!s.day && !!s.orgs.length && !!s.batch
export const running = (r: Run) => ['queued', 'running', 'stopping'].includes(r.state)
export const scopeLabel = (s: Scope) => [s.day, s.orgs.join(' / '), s.batch].join(' · ')
export const num = (n: number) => n.toLocaleString('zh-CN')
export const decimal = (value: string) =>
  /^-?\d+(\.\d+)?$/.test(value) ? value.replace(/\d+/, (s) => s.replace(/\B(?=(\d{3})+(?!\d))/g, ',')) : value
// Translate only known identifiers in the measure and grouping list.
// Predicates are shown separately. Literal codes can look like column names.
export function queryTitle(plan: QueryPreview['plan'], view: View) {
  const label = (key: string) => {
    const value = view.titles[key]
    return value && Object.values(view.titles).filter((v) => v === value).length === 1 ? value : key
  }
  const operation = plan.summary.split(' → ').at(-1) ?? plan.summary
  const title =
    plan.field && operation.startsWith(plan.field + ' ')
      ? label(plan.field) + operation.slice(plan.field.length)
      : operation
  const groups = plan.groups?.length ? '按' + plan.groups.map(label).join('、') + '分组 → ' : ''
  return groups + (['sum', 'avg'].includes(plan.operation) ? '笔数和' : '') + title
}
export const queryCell = (header: string, value: string | null, amount?: string) =>
  value && (header.split(' ')[0] === amount || /笔数$|值数$/.test(header)) ? decimal(value) : display(value)
export const display = (v: string | null) => (v === null ? 'NULL' : v === '' ? '（空）' : v)
export function bound(p: Profile, d: Draft) {
  return d.bindings.map((b) => ({ ...p.views.find((v) => v.id === b.id)!, binding: b }))
}
export function layerRoles(d: Draft, layer: Layer) {
  if (layer === 'report') return ['key', 'currency', 'value']
  const keys = new Set(d.bindings.flatMap((b) => Object.keys(b.fields)))
  return [
    'key',
    ...['second'].filter((k) => keys.has(k)),
    'currency',
    'value',
    ...['state', 'product'].filter((k) => keys.has(k)),
    ...d.options.extra.map((_, i) => 'x' + (i + 1)),
  ]
}
export function exportResult(project: string, id: string, structured: boolean) {
  return downloadMart(
    { op: 'export', project, id, structured },
    '集市与报送联测-' + id.slice(0, 10) + (structured ? '.json' : '.xlsx'),
  )
}
export function registration(project: string) {
  return downloadMart({ op: 'registration', project }, '报送系统接入清单.xlsx')
}
async function downloadMart(data: Record<string, unknown>, filename: string) {
  const body = JSON.stringify(data)
  if (data.op === 'queryBook' && new Blob([body]).size > 6_000_000)
    throw Error('问数路径超过单次请求上限，请缩小结果范围或减少明细展示行数后重新查询。')
  const res = await fetch('/api/mart', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body,
  })
  if (!res.ok) {
    if (res.status === 401) requireLogin()
    throw Error((await res.json()).error || '导出失败')
  }
  saveBlob(await res.blob(), filename)
}
