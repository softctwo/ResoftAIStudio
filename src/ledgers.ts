import { api, saveBlob } from './domain'
import { requireLogin } from './Access'
import type { Material, Source, BatchPreset } from './batch'
import type { Workspace as RuleWorkspace } from './rulebook'

export type Link = { id?: string; inquiry?: { id: string; revision: number }; filter?: string }
export type Props = {
  project: string
  actor: string
  active: boolean
  model: boolean
  focus?: Link
  changed: (v: boolean) => void
  message: (s: string) => void
  investigate: (id: string) => void
  batch: (preset: BatchPreset, id?: string) => void
  quality: (file: Material) => void
}
export const client =
  (project: string, actor: string) =>
  <T>(op: string, body: object = {}) =>
    api<T>('ledgers', { ...body, project, op, actor })
export type Call = ReturnType<typeof client>
export type Act = (f: () => Promise<void>) => void
export type Column = {
  field: string
  label: string
  kind: string
  key: boolean
  required: boolean
  scale: number
  length: number
  unit: string
  options: string[]
}
export type Origin = {
  kind: 'mapping' | 'dictionary'
  label: string
  digest: string
  version: number
  id?: string
  asset?: string
  table?: string
}
export type Form = {
  code: string
  name: string
  owner: string
  date: string
  expires: string
  scope: string
  purpose: string
  exit: string
  demo?: boolean
  source: Source | null
  columns: Column[]
  origin: Origin | null
  inquiry: { id: string; revision: number; title: string } | null
}
export type Row = { id: string; values: string[]; receipt: string; note: string; stop: string }
export type Entry = {
  id: string
  code: string
  date: string
  name: string
  current: number
  live: number
  updated: number
  actor: string
  state: string
  owner: string
  expires: string
  deadline: string | null
  inquiry: string
  size: number
  added: number
  blocked: number
  demo: number
  merged: number
  digest: string
  mine: boolean
  published: number | null
  held: number
  valid: boolean
  material: string | null
}
export type Register = {
  total: number
  items: Entry[]
  active: number
  pending: number
  expired: number
  page: number
}
export type Workspace = Register &
  Pick<RuleWorkspace, 'book' | 'assets' | 'day' | 'team'> & { states: string[]; kinds: string[] }
export type Query = { q?: string; state?: string; page?: number; inquiry?: string }
export type Initial = { form: Form; rows: Row[]; alerts?: string[] }
export type Finding = {
  id: string
  line: number
  key: string[]
  state: string
  issues: string[]
  system: number[]
  differences: { field: string; value: string; system: string }[]
}
export type Ref = Pick<Material, 'id' | 'sha' | 'name' | 'size'>
export type Count = Record<string, number>
export type Proof = {
  token: string
  items: Finding[]
  stats: { rows: number; invalid: number; duplicates: number; examples: string[] } | null
  source: Ref | null
  rows: number
  add: number
  blocked: number
  output: number
  counts: Count
  alerts: string[]
  missing: string[]
}
export type Change = { field: string; value: string; old: string }
export type Changes = {
  counts: Count
  items: { id: string; line: number; kind: string; changes: Change[] }[]
  version?: number
  fields?: Change[]
  previous?: Ref | null
}
export type Packet = Initial & { proof: Proof; changes: Changes }
export type Draft = Initial & { record?: Entry; stored: Row[]; proof?: Proof; changes?: Changes }
export type Edit = (v: Partial<Initial>) => void
export type History = {
  revision: number
  state: string
  created: number
  actor: string
  op: string
  note: string
  receipt: string
  digest: string
}
export type Detail = Packet & {
  record: Entry
  revision: number
  independent: boolean
  event: History
  history: History[]
  material?: Ref
}
export type Advice = {
  sample: number
  items: {
    keys: number[]
    fields: string[]
    scope: number
    empty: number
    duplicates: number
    distinct: number
  }[]
  mode: string
  alerts: string[]
}
export const identity = (r?: Entry) => (r ? { id: r.id, version: r.current, digest: r.digest } : {})
export const source = (d: Draft) => ({ ...identity(d.record), form: d.form, rows: d.rows })
export const bad = ['填写有误', '台账重复', '系统重复', '入账冲突']
export const empty = (width: number): Row => ({
  id: Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, '0')).join(''),
  values: Array(width).fill(''),
  receipt: '',
  note: '',
  stop: '',
})
export const column = (): Column => ({
  field: '',
  kind: '文本',
  label: '',
  key: false,
  required: true,
  scale: 2,
  length: 256,
  unit: '',
  options: [],
})
export const enumerate = (counts: Count) =>
  Object.entries(counts)
    .map(([label, n]) => label + ' ' + n.toLocaleString())
    .join(' · ')
export async function workbook(project: string, op: string, body: object) {
  const res = await fetch('/api/ledgers', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...body, project, op }),
  })
  if (!res.ok) {
    if (res.status === 401) requireLogin()
    throw Error((await res.json()).error || '下载失败')
  }
  saveBlob(
    await res.blob(),
    res.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1] || 'ledger.xlsx',
  )
}
