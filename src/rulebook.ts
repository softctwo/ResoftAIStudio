import { reference } from './rule-order'
import { conditional, triggers } from './trigger-fields'
import { api, saveBlob } from './domain'
import { requireLogin } from './Access'
import type { CheckRule, Plan, Request, Count } from './quality'

export type RuleProps = {
  project: string
  actor: string
  active: boolean
  model?: boolean
  focus?: { asset?: string; id?: string }
  changed: (flag: boolean) => void
  message: (s: string) => void
  test: (r: Request) => void
  openIssue: (id: string) => void
  sourceTask: (id: string) => void
}
export function client(project: string, actor: string) {
  return async <T>(op: string, body: object = {}) => api<T>('rulebooks', { op, project, actor, ...body })
}
export type Call = ReturnType<typeof client>
export type Header = {
  id: string
  series: string
  revision: number
  title: string
  document: string
  object: string
  asset: string
  start: string
  end: string
  demo: boolean
  nrules: number
  ncases: number
  state: string
  created: number
  author: string
  mine: boolean
  note: string
  reviewer: string
  reviewed: number
  comment: string
  digest: string
}
export type Archive = { items: Header[]; total: number; published: number; reviews: number }
export type Workspace = Archive & {
  team: boolean
  documents: { id: string; task: string; title: string; version: number; total: number }[]
  assets: { id: string; system: string; version: number }[]
  book: {
    version: number
    tables: { id: string; table: string; label: string; fields: number }[]
    warning: string
  }
  day: string
  sample: string
}
export type Source =
  | { kind: 'asset'; asset: string }
  | { kind: 'paste'; title: string; text: string }
  | { kind: 'demo'; example?: 'blank' }
export type Target =
  | { kind: 'manual'; name: string; columns: string[][] }
  | { kind: 'mapping'; id: string; version: number }
  | { kind: 'dictionary'; asset: string; table: string }
  | { kind: 'demo'; example?: 'blank' }
export type Input = { source: Source; target: Target; start?: number; end?: number }
export type Field = { field: string; name: string; type: string; key: boolean }
export type Clause = {
  id: string
  article: string
  line: number
  text: string
  dismissed: boolean
  pdf?: { number: number } | null
  hints: { rules: CheckRule[]; related: string[]; alerts: string[]; reasons: string[] }
}
export type Analysis = {
  stamp: string
  source: Input
  document: {
    kind: string
    title: string
    asset: string
    version: number
    task: string
    digest: string
    total: number
  }
  target: { label: string; version: number; kind: string; fields: Field[]; digest: string }
  items: Clause[]
}
export type Decision = { ref: string; mode: string; ack: boolean; reason: string; rules: CheckRule[] }
export type Fixture = { name: string; values: Record<string, string>; want: string }
export type Draft = {
  title: string
  scope: string
  population?: Plan['population']
  start: string
  end: string
  keys: string[]
  items: Decision[]
  tests: Record<string, Fixture[]>
  demo: boolean
}
export type EffectRule = Omit<CheckRule, 'message'>
export type ImpactExamples = {
  tested: number
  fewer: number
  more: number
  scope: number
  grouped: boolean
  samples: {
    label: string
    kind: string
    before: string
    after: string
    values: Record<string, string>
    others: Record<string, string>[]
    reusable: boolean
  }[]
}
export type RuleEffects = {
  items: {
    ref: string
    mode: string
    candidate: EffectRule | null
    proposed: EffectRule | null
    status: string
    result?: ImpactExamples
  }[]
  modified: number
  removed: number
  added: number
  tested: number
  fewer: number
  more: number
  scope: number
}
export type Proof = {
  effects?: RuleEffects
  plan: Plan
  trace: {
    id: string
    ref: string
    article: string
    page?: number
    line: number
    text: string
    basis: string
    changed: boolean
  }[]
  tests: {
    total: number
    passed: number
    failed: number
    items: {
      id: string
      failed: number
      cases: (Fixture & { custom: boolean; actual: string; reason: string; passed: boolean; size?: number })[]
    }[]
  }
  alerts: string[]
  pending: string[]
  manual: string[]
  counts: Record<string, number>
  proof: string
}
export type RuleConflict = { target: string; rules: string[]; cause: string; scope: string }
export type Work = { series: string; analysis: Analysis; plan: Draft; proof?: Proof | null; revision: number }
export type Test = {
  id: string
  revision: number
  state: string
  created: number
  day: string
  file: string
  sha: string
  rows: number
  issues: number
  demo: boolean
  counts: Count[]
  conditions: Record<
    string,
    { triggered: number; inactive: number; exempt?: number; unknown: number; holds: number }
  >
  tickets: Record<
    string,
    { id: string; amount: number; state: string; owner: string; category: string; version: number }
  >
}
export type Detail = {
  record: Header
  analysis: Analysis
  plan: Draft
  proof?: Proof | null
  history: Header[]
  events: { state: string; actor: string; created: number; note: string }[]
  stale: string
  updated: boolean
  runs: Test[]
}
export type Reading = {
  clauses: { role: string; text: string }[]
  fields: string[]
  facts: string[]
  options: string[]
}
export type Propose = {
  method?: 'text' | 'manual' | 'model'
  subjects?: string[]
  others?: { field: string; check: string }[]
  columns?: number
  options?: string[]
  reason?: string
  field: string
  check: string
  match: boolean
  model: string
}
export type Act = (fn: () => Promise<void>) => void
export const payload = (w: Work) => ({
  series: w.series,
  revision: w.revision,
  stamp: w.analysis.stamp,
  input: w.analysis.source,
  plan: w.plan,
})
export const label = (f: Field) => f.field + (!f.name || f.name === f.field ? '' : ' · ' + f.name)
export const interval = (r: Pick<Header, 'start' | 'end'>) =>
  r.start ? r.start + ' 至 ' + (r.end || '长期') : '适用期未填'
export const here = (c: Clause) =>
  [c.id, c.article, c.pdf?.number && '第 ' + c.pdf.number + ' 页', '第 ' + c.line + ' 行']
    .filter(Boolean)
    .join(' · ')
export const tally = (w: Pick<Work, 'analysis' | 'plan'>) => {
  const { plan: p, analysis: a } = w
  return {
    approved: p.items.filter((i) => i.ack).length,
    total: p.items.length,
    manual: p.items.filter((i) => i.mode === '人工核验').length,
    missing: p.items.filter((i) => i.mode === '待核实').length,
    candidates: a.items.filter((i) => i.hints.rules.length).length,
    rules: p.items.flatMap((i) => (i.mode === '执行' ? i.rules : [])),
  }
}
export function same(d: Decision, c: Clause) {
  return (
    d.rules.length === c.hints.rules.length &&
    c.hints.rules.every((r, i) => Object.entries(r).every(([k, v]) => v === d.rules[i][k as keyof CheckRule]))
  )
}
export const needs = (d: Decision, c: Clause) => d.mode !== '执行' || c.hints.alerts.length > 0 || !same(d, c)
export function dependencies(r: CheckRule) {
  const list = conditional(r.check)
    ? triggers(r)
    : ['sum', 'unique_with'].includes(r.check)
      ? r.arg.split('|')
      : reference(r.check)
        ? [r.arg]
        : []
  return [...new Set([r.field, ...list])]
}
export async function download(project: string, op: string, id: string) {
  const res = await fetch('/api/rulebooks', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ project, op, id, confirmed: true }),
  })
  if (!res.ok) {
    if (res.status === 401) requireLogin()
    throw Error((await res.json()).error || '下载失败')
  }
  const name = res.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1]
  saveBlob(await res.blob(), name || 'rules.' + (op === 'word' ? 'docx' : 'xlsx'))
}
