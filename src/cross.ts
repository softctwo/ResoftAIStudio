import { api } from './domain'
import type { Detail } from './quality'
import type { Source } from './batch'

export type CrossSource = {
  id: string
  name: string
  org: string
  currency: string
  date: string
  extra?: string
}
export type Metric = {
  id: string
  source: string
  name: string
  op: string
  field: string
  unit: string
  where: string
  values: string
}
export type Relation = {
  id: string
  message: string
  level: string
  ref: string
  left: string
  right: string
  operator: string
  tolerance: string
  unit?: string
  terms?: [number, string][][]
  field?: string
}
export type CrossPlan = {
  name: string
  date: string
  scope: string
  extra: string
  keys?: string[]
  sources: CrossSource[]
  metrics: Metric[]
  rules: Relation[]
}
export const CROSS_MAX_SOURCES = 24
export const CROSS_MAX_METRICS = 96
export const CROSS_MAX_RULES = 96
export type CrossPackInfo = {
  id: string
  title: string
  regime: string
  kind: string
  source: string
  sourceDate: string
  packVersion: string
  disclaimer: string
}
export type CrossEdition = {
  catalog: string
  version: string
  versionDate: string
  source: string
  title: string
  status: string
}
export type CrossRegime = {
  state: '已绑定' | '待复核' | '已复核' | '未绑定' | '示例'
  message: string
  edition: CrossEdition | null
  current: CrossEdition | null
}
export type CrossPackCompiled = {
  pack: CrossPackInfo
  plans: CrossPlan[]
  uncovered: { id: string; name: string; reason: string }[]
  limits: { sources: number; metrics: number; rules: number }
}
export type CrossConfig = {
  name: string
  demo: boolean
  sha: string
  plan: CrossPlan
  inputs: Record<string, { name: string; source: Source; headers: string[]; sha: string }>
  edition?: CrossEdition
}
type CrossSummary = {
  rows: number
  groups: number
  checks: number
  issues: number
  bad: number
  blockers: number
  unchecked: number
  counts: { checked: number; failed: number; peak: string | null }[]
  reasons: Record<string, number>
  changes: Record<string, number>
  coverage: { priorRows: number; missing: number; covered: boolean }
  profiles: Record<string, { rows: number; excluded: number }>
  metrics: Record<string, { matched?: number; invalid?: number; skipped?: number }>
}
export type CrossRun = Omit<Detail, 'config' | 'summary' | 'kind'> & {
  kind: 'cross'
  config: CrossConfig
  summary: CrossSummary | null
  regime?: CrossRegime
}
type Values = { lv: string | null; rv: string | null; delta: string | null; reason: string; problem: string }
export type Result = Values & {
  g: string
  keys: string[]
  rule: string
  flag: number
  change: string
  prior: Values | null
}
export type Page<T> = { items: T[]; page: number; size: number; total: number }
export type RecordPage = Page<{ line: number; cells: string[]; matched: Record<string, string | null> }> & {
  result: Values
  name: string
  headers: string[]
  revision: number
  source: Source
  totals: Record<string, { count: number; invalid: number; issue: string; value: string | null }>
}
export type Tips = {
  options: { reason: string; count: number; title: string; note: string }[]
  mode: string
  notice: string
}
export const cross = <T>(project: string, op: string, data: object = {}) =>
  api<T>('cross', { ...data, project, op })
