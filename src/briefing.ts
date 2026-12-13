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
  change: { keys?: string[]; role?: string; sha?: string; base?: number; meeting?: string }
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
export type Brief = { record?: Entry; history: Entry[]; packet: Packet; agenda: Agenda }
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
