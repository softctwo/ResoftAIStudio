import type { Inputs } from './meeting'

export const roles = ['全部岗位', '业务负责人', '数据负责人', '台账与复核人', '测试负责人']
export const focusOptions = ['基础口径', '来源与关联', '台账与例外', '测试与复算']
export type Answer = {
  status: string
  answer: string
  author: string
  day: string
  basis: string
  resolved?: boolean
}
export type Candidate = {
  name: string
  table: string
  field: string
  type: string
  key: string
  nullable: string
  why: string
  alerts: string[]
  level: number
}
export type Question = {
  fieldId?: string
  row?: number
  defect?: string
  keyId: string
  kind: string
  role: string
  label: string
  field: string
  priority: string
  level: number
  minutes: number
  tags: string[]
  sample: string
  prior: string
  candidates: Candidate[]
  count: number
  refs: number[]
  question: string
  dtype?: string
  required?: string
  key?: boolean
  domain?: string
}
export type Frontier = {
  stale: boolean
  before: number
  after: number
  sources: { system: string; table: string; before: number; after: number }[]
}
export type SyncItem = {
  before: string
  after: string
  name: string
  fieldId: string
  oldField: string
  newField: string
  prior: string
  action: string
  reasons: string[]
}
export type Alignment = Frontier & {
  total: number
  defects: number
  priorText: number
  renumbered: number
  scope: boolean
  items: SyncItem[]
  counts: Record<string, number>
}
export type NameEdit = { id: string; name: string; basis: string }
export type Identity = {
  token: string
  rows: NameEdit[]
  scopes: { id: string; label: string; before: boolean; after: boolean }[]
  impact: { rows: number; cells: number; scenes: number; before: number; after: number }
  alignment: Alignment
  reason?: string
  submittedBy?: string
  version?: number
}
export type Transition = 'names' | 'sync' | 'record'
export type TransitionResult =
  | { mode: 'names' }
  | { mode: 'sync'; sync: Alignment & { token: string } }
  | { mode: 'record' }
export type Packet = {
  defects?: number
  source: Inputs
  table: string
  name: string
  scene: string
  stamp: string
  risks: string[]
  cards: Question[]
  tag: string
  answers: Record<string, Answer>
  holds?: Record<string, string[]>
  change: {
    carry?: { before: number; after: number; batch: string; scope: string; total: number; snapshot: string }
    identity?: Identity
    alignment?: Alignment
    note?: string
    keys?: string[]
    role?: string
    sha?: string
    base?: number
    meeting?: string
  }
}
export type Entry = {
  id: string
  brief: string
  revision: number
  created: number
  actor: string
  kind: string
  title: string
  tab: string
  day: string
  version: number
  total: number
  answered: number
  resolved: number
  meeting: string
  digest: string
}
export type Agenda = {
  minutes: number
  focus: string
  mode: string
  reason: string
  items: string[]
  roles: Record<string, number>
  used: number
  left: number
}
export type Brief = {
  own?: boolean
  team?: boolean
  latest?: Frontier
  record?: Entry
  history: Entry[]
  packet: Packet
  agenda: Agenda
}
export type Collection = { items: Entry[]; more: boolean }
export type Imported = {
  key: string
  line: number
  subject: string
  status: string
  incoming: Answer
  prior?: Answer
}
export type Preview = {
  items: Imported[]
  role: string
  sha: string
  fromRevision: number
  total: number
  token: string
}
export type Handoff = {
  refs: { key: string; line: number; subject: string; text: string }[]
  counts: { statements: number; topics: number; fields: number; candidates: number; pending: number }
  token: string
}
export type Upload = { name: string; encoded: string }
export type Batch = { file: Upload; preview: Preview; keys: string[] }
export type Defaults = Pick<Answer, 'author' | 'basis' | 'day'>
export const ref = (x: Entry) => ({ id: x.id, digest: x.digest })
export const empty = (last: Defaults): Answer => ({ status: '已答复', answer: '', ...last })
export const ready = (v: Answer) =>
  v.answer.trim().length >= 2 && !!v.author.trim() && !!v.day && v.basis.trim().length >= 2
export const nameOf = (c: Question) =>
  c.kind === '字段' && c.field && c.label !== c.field ? c.label + ' · ' + c.field : c.label
export const changed = (a: Answer, b: Answer) =>
  a.status !== b.status ||
  a.author !== b.author ||
  a.basis !== b.basis ||
  a.day !== b.day ||
  a.answer !== b.answer
export const selectNext = (p: Packet, curr: string, inAgenda: string[]) => {
  const first = inAgenda.find((k) => k !== curr && !p.answers[k]?.resolved)
  return first || p.cards.find((c) => c.keyId !== curr && !p.answers[c.keyId]?.resolved)?.keyId || curr
}
