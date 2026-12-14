import { api, saveBlob } from './domain'
import { requireLogin } from './Access'
import type { BatchHead, ResultRow, Material, Pair } from './batch'
export function client(project: string, actor: string) {
  return <T>(op: string, body: object = {}) => api<T>('deltas', { ...body, op, project, actor })
}
export type Call = ReturnType<typeof client>
export type Act = (f: () => Promise<void>) => void
export type QualityPin = { id: string; peer: string; token: string }
export type Origin = {
  keys?: string[]
  quality?: QualityPin
  run?: string
  k?: string
  view?: string
  ticket?: string
  id?: string
}
export type Props = {
  project: string
  actor: string
  focus?: Origin
  model: boolean
  active: boolean
  changed: (b: boolean) => void
  refresh: () => Promise<void>
  message: (s: string) => void
  extract: (id: string) => void
  batch: (id?: string) => void
  ledger: (v: import('./ledgers').Link) => void
  reuse: (kind: 'knowledge' | 'product' | 'review', id: string) => void
  issue: (id: string) => void
}
export type Run = BatchHead & { groupDiff: number; removed: number }
export type Scope = { quality?: QualityPin; run: string; view: string; keys: string[] }
type HitPosition = { hit: number | null; state: string; values: string[] }
export type QualityFinding = { id: string; left: HitPosition; right: HitPosition; same: boolean }
export type QualityTrace = Pick<
  import('./QualityTwinResult').Review,
  'rules' | 'left' | 'right' | 'book' | 'scope'
> & { pin: QualityPin; consistent: number; total: number }
export type Meta = {
  quality?: QualityTrace
  matrix?: boolean
  wire?: boolean
  id: string
  family: string
  revision: number
  demo: boolean
  sha: string
  view: string
  name: string
  scheme: string
  grain: string
  date: string
  fields: Pair[]
  attributes: Pair[]
  groups: Pair[]
  value: Pair
  units: Pair
  tolerance: string
  sameSource: boolean
  docs: Record<'left' | 'right', Pick<Material, 'name' | 'id' | 'sha'>>
}
export type Item = ResultRow & {
  qualityFields?: string[]
  quality?: QualityFinding[]
  amountBlocked?: boolean
  ref: string
  currency: string
  checks: string[]
  changes: { reason?: string; field: string; other: string; left: string; right: string }[]
  links: string[]
}
export type Link = { id: string; reason: string; count: number }
export type Facts = {
  trialSource?: boolean
  stamp: string
  items: Item[]
  run: Meta
  links: Link[]
  cues: { reason: string; count: number; tip: string }[]
}
export type Values = {
  base: string
  ledger: string
  scope: string
  before: string
  receipt: string
  note: string
}
export type Answers = Record<string, Partial<Values>>
export type Reference = {
  kind: string
  reference: string
  note: string
  material: string
  name?: string
  sha?: string
}
export type Form = {
  trialReply?: { id: string; sha: string }
  trialRef?: import('./TrialContributions').TrialPin
  replayRef?: import('./delta-replay').Pin
  mappingRef?: import('./delta-mapping').Binding
  fieldProof?: import('./delta-fields').Binding
  lookups?: import('./delta-lookup').Rows
  allocations?: import('./delta-parts').Allocations
  title: string
  owner: string
  due: string
  finding: string
  action: string
  retest: string
  control: string
  adjustment: string
  approval: string
  riskNote: string
  causes: string[]
  risk: string
  route: string
  answers: Answers
  references: Reference[]
}
export type Numbers = Values & {
  ref: string
  expected: string | null
  current: string | null
  past: string | null
  manual: string | null
  residual: string | null
  comparable: boolean
  balanced: boolean
  signals: string[]
}
export type Group = {
  counts: Record<string, number>
  totals: Record<'net' | 'gross' | 'current' | 'manual' | 'past' | 'covered', string | null>
}
export type Tip = { name: string; reasons: string[] }
export type Guide = { name: string; team: string; guide: string; requires: string[] }
export type Advice = {
  mode: string
  tips: (Tip & { team: string; step: string; evidence: string[] })[]
  warnings: string[]
  prior: {
    id: string
    title: string
    revision: number
    causes: string[]
    field: boolean
    commonFields: number
    definitions: number
    changed: number
    reasons: string[]
    action: string
    retest: string
    control: string
  }[]
}
export type Proof = {
  replyTrace?: import('./TrialResponse').Reply
  trialTrace?: import('./TrialContributions').TrialTrace
  replayTrace?: import('./delta-replay').Trace
  mapTrace?: import('./delta-mapping').Trace
  fieldTrace?: import('./delta-fields').Trace
  matches?: import('./delta-lookup').Used[]
  coverage?: import('./delta-parts').Coverage
  digest: string
  form: Form
  math: Group & { nonAdditive?: boolean; items: Numbers[]; groups: (Group & { currency: string })[] }
  missing: string[]
  alerts: string[]
  high: boolean
  needs: string[]
  suggestions: Tip[]
}
export type Header = {
  id: string
  run: string
  family: string
  current: number
  created: number
  updated: number
  control: number
  high: number
  title: string
  owner: string
  due: string
  state: string
  size: number
  batch: string
  batchRevision: number
  digest: string
  causes: string[]
  actor: string
  author: string
  mine: boolean
  demo: number
}
export type Archive = { items: Header[]; total: number; active: number; high: number; reviews: number }
export type Workspace = Archive & {
  runs: Run[]
  states: string[]
  materials: Pick<Material, 'name' | 'id' | 'sha'>[]
  team: boolean
  causes: Guide[]
  types: string[]
  risks: string[]
  routes: string[]
}
export type Snapshot = { facts: Facts; proof: Proof }
export type Study = Snapshot & { form: Form; record?: Header; fresh: boolean }
export type Later = {
  quality?: { left?: string; right?: string; token: string; holds: string[] }
  id: string
  revision: number
  sha: string
  replacement: boolean
  state: string
  clear: boolean
  counts: Record<string, number>
  items: {
    ref: string
    state: string
    reason: string
    lc: number
    rc: number
    delta: string | null
    lv: string | null
    rv: string | null
    expected: string | null
    qualityChecks?: { id: string; left: string; right: string }[]
    fieldChecks?: {
      field: string
      expected: string
      left: string | null
      right: string | null
      ok: boolean
    }[]
  }[]
}
export type Event = {
  revision: number
  created: number
  actor: string
  state: string
  op: string
  note: string
  receipt: string
  digest: string
}
export type Detail = Snapshot & {
  trialCorrection?: Later | null
  trialRetests?: import('./TrialRetest').TestReceipt[]
  trialEligible: boolean
  trialApproval?: import('./TrialResponse').Consent
  trialEdition?: import('./TrialResponse').Edition | null
  liveMapping?: {
    version: number
    against: number
    fields: { column: string; prior: string; current: string }[]
    warning: string
  }
  record: Header
  revision: number
  history: Event[]
  independent: boolean
  tickets: (Link & { status: string; owner: string; category: string; version: number })[]
  warning: string
  later: Later | null
  verification?: { route: string; later: Later | null }
  corrections: { id: string; name: string; revision: number; left: string; right: string; created: number }[]
}
export type Import = {
  answers: Answers
  changed: { ref: string; label: string; old: string; value: string; line: number }[]
}
export type Edit = (changes: Partial<Form>) => void
export const identity = (r?: Header) => (r ? { id: r.id, version: r.current, digest: r.digest } : {})
export const source = (x: Study) => ({
  ...identity(x.record),
  run: x.facts.run.id,
  view: x.facts.run.view,
  keys: x.facts.items.map((t) => t.k),
  stamp: x.facts.stamp,
  quality: x.facts.run.quality?.pin,
})
export const abbreviated = (v: string) => v.slice(0, 8).toUpperCase()
export const labels: Record<keyof Values, string> = {
  base: '独立复算底数',
  ledger: '账外应计净额',
  scope: '口径增减',
  before: '历史调前值',
  receipt: '复算凭证',
  note: '逐笔说明',
}
export const fields = Object.entries(labels) as [keyof Values, string][]
export const pending = (s: string) => ['待复核', '待专项核查'].includes(s)
export const canEdit = (r: Header) => r.mine && ['草稿', '已撤回', '已退回'].includes(r.state)
export const working = (v: Header) => !!v.control
export async function file(project: string, op: string, body: object) {
  const r = await fetch('/api/deltas', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...body, project, op }),
  })
  if (!r.ok) {
    if (r.status === 401) requireLogin()
    throw Error((await r.json()).error || '导出失败')
  }
  const name = r.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1]
  saveBlob(await r.blob(), name || 'inquiry.' + (op === 'word' ? 'docx' : 'xlsx'))
}
