import { api, saveBlob } from './domain'
import { requireLogin } from './Access'

export type Scene = {
  id: string
  table: string
  target: string
  label: string
  theme: string
  name: string
  owner: string
  fields: number
  links: number
  gaps: number
  missing: number
  types: number
  rules: number
}
export type Round = {
  id: string
  base: number
  title: string
  owner: string
  due: string
  actor: string
  created: number
  amount: number
  ended: number
  replies: number
  scenes: string[]
}
type Dictionary = { id: string; system: string; version: number }
export type Summary = {
  rows: number
  cells: number
  sources: number
  scenes: number
  before: number
  after: number
  regressions: string[]
}
export type Entry = {
  id: string
  title: string
  version: number
  created: number
  actor: string
  note: string
  form: string | null
  asset: string | null
  summary: Summary
}
export type Todo = {
  form: string
  sheet: string
  row: number
  subject: string
  reason: string
  created: number
}
export type Index = {
  version: number
  name: string
  scenes: Scene[]
  assets: Dictionary[]
  rounds: Round[]
  changes: Entry[]
  todos: Todo[]
  todoForms: string[]
}
export type SplitBatch = { scenes: string[]; rows: number; links: number }
export type SplitPlan = {
  over: boolean
  blocked: string
  rows: number
  links: number
  batches: SplitBatch[]
}
export type Event = { actor: string; created: number; note: string; ended: number; kind?: 'status' | 'export' }
export type Item = {
  id: string
  sheet: string
  label: string
  row: number
  subject: string
  status: string
  reason: string
  hint?: string
  held?: string[]
  changes: { field: string; before: string; current: string | null; after: string }[]
}
export type Formula = {
  sheet: string
  cell: string
  formula: string
  cached: boolean
  value: string
}
export type Draft = {
  id: string
  title: string
  version: number
  token: string
  confirmed: Item[]
  todos: { sheet: string; row: number; subject: string; reason: string }[]
  summary: Summary | null
  formulas?: Formula[]
  precheck: {
    version: number
    ready: number
    fields: number
    fixCount: number
    issueCount: number
    scenes: number
  }
}
type Source = Dictionary & { skipped: Record<string, number>; digest: string }
export type Snapshot = { items: Item[]; from: number; source?: Source | null; formulas?: Formula[] }
export type Preview = {
  items: Item[]
  token: string
  cells: number
  eligible: number
  source?: Source | null
  version: number
  title: string
  formulas?: Formula[]
}
export type Impact = { stamp: string; summary: Summary }
export type Review = { preview: Preview; params: object } | { entry: Entry; accepted: Snapshot }
export const askInterview = <T>(project: string, op: string, params: object = {}) =>
  api<T>('interviews', { project, op, ...params })
export async function downloadForm(
  project: string,
  form: Round,
  followup = false,
  mask = true,
  actor = '',
  scope = '',
) {
  const res = await fetch('/api/interviews', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      op: 'download',
      project,
      id: form.id,
      followup,
      mask,
      actor,
      confirmed: !mask,
      scope: mask ? '脱敏导出' : scope,
    }),
  })
  if (res.status === 401) requireLogin()
  if (!res.ok) throw Error((await res.json()).error || (followup ? '无法导出追问清单' : '无法导出访谈表'))
  if (!res.headers.get('Content-Type')?.includes('spreadsheetml')) throw Error('未收到访谈工作簿')
  saveBlob(
    await res.blob(),
    'RegPilot-' +
      (followup ? 'Followup' : 'Interview') +
      (mask ? '-Masked' : '') +
      '-V' +
      form.base +
      '-' +
      form.id.slice(0, 8) +
      '.xlsx',
  )
}
export function inText(search: string, ...values: string[]) {
  const q = search.toLowerCase().trim()
  return !q || values.some((v) => v.toLowerCase().includes(q))
}
export function resel(keys: Set<string>, ids: string[], on: boolean) {
  const copy = new Set(keys)
  for (const id of ids)
    if (on) copy.add(id)
    else copy.delete(id)
  return copy
}
