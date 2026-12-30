import { api, saveBlob } from './domain'
import { requireLogin } from './Access'
import type { Compiled, Profile, Writing, Book } from './folio'

export type DataKind =
  | 'scope'
  | 'policy'
  | 'dictionary'
  | 'interview'
  | 'meeting'
  | 'rulebook'
  | 'delta'
  | 'ledger'
  | 'mapping'
  | 'extract'
  | 'pg'
  | 'test'
  | 'compliance'
  | 'cross'
  | 'diagnosis'
  | 'batch'
  | 'report'
  | 'release'
export type Scope = 'client' | 'internal'
export type Item = {
  key: string
  kind: DataKind
  id: string
  title: string
  revision: string
  summary: string
  blocks: string[]
  warnings: string[]
  sample: boolean
  drill?: boolean
  updated: number
  digest: string
}
type Header = { stage: string; title: string; scope: Scope; parent: string }
type Totals = { total: number; open: number; high: number; unassigned: number; digest: string }
export type Issue = {
  id: string
  title: string
  priority: string
  owner: string
  due: string
  status: string
  category: string
  version: number
}
export type Row = Header & {
  number: number
  id: string
  actor: string
  amount: number
  created: number
  sample: number
  state: string
  receipt: string
}
export type G01Status = {
  verified: boolean
  label: string
  message: string
  run: string
}
export type Listing = {
  writing: Writing
  labels: Record<DataKind, string>
  profiles: Record<string, DataKind[][]>
  items: Item[]
  counts: Totals
  open: Issue[]
  records: Row[]
  g01: G01Status
}
export type Form = Header & {
  folio?: Profile
  selected: string[]
  note: string
  outward: string
  projectConfirmed?: boolean
}
export type Suggestion = {
  mode: string
  selected: string[]
  total: number
  note: string
  actions: { label: string; amount: number; action: string }[]
  skipped: number
}
type Info = Header & {
  folio?: Compiled
  counts: Totals
  sample: boolean
  warnings: string[]
  blocks: string[]
  items: Item[]
  outward: string
  note: string
}
type Public = {
  documents?: Book[]
  ref: string
  stage: string
  sample: boolean
  coverage: { label: string; amount: number }[]
  note: string
  total: number
  open: number
  high: number
  amount: number
  warnings: boolean
}
export type Checked = { token: string; info: Info; public: Public | null; errors: string[]; open: Issue[] }
export type Receipt = {
  unit: string
  received: string
  decision: string
  actor: string
  recorded: number
  reference: string
  note: string
  ticket: string | null
  file_sha: string
}
export type Detail = {
  receipt: Receipt | null
  id: string
  created: number
  number: number
  state: string
  actor: string
  info: Info & { open: Issue[] }
  public: Public | null
  digest: string
  count: number
  differences: string[]
  mine: boolean
  events: { actor: string; state: string; note: string; created: number }[]
}
export type DeskProps = {
  project: string
  projectName: string
  actor: string
  model: boolean
  goto: (p: string) => void
  focus?: string
  register?: string
  message: (msg: string) => void
  visit: (item: Pick<Item, 'kind' | 'id'> | { kind: 'case'; id: string }) => void
}
export const request = <T>(project: string, op: string, params: object = {}) =>
  api<T>('dossiers', { project, op, ...params })
export const readiness = (i: Item) => (i.blocks.length ? '需处理' : i.warnings.length ? '需说明' : '可归档')
export const tone = (s: string) =>
  s === '可归档' || s === '已复核'
    ? 'ok'
    : s === '需处理' || s === '已退回' || s === '作废'
      ? 'bad'
      : s === '待复核' || s === '需说明'
        ? 'watch'
        : 'hold'
export const badge = (s: string) => 'qa-tag ' + tone(s)
export const label = (scope: Scope) => (scope === 'client' ? '客户摘要' : '内部移交')
export const reference = (d: Detail) => ({ id: d.id, digest: d.digest, count: d.count })
export const blank = (): Form => ({
  stage: '测试交付',
  title: '',
  scope: 'internal',
  selected: [],
  note: '',
  outward: '',
  parent: '',
  projectConfirmed: false,
})
export const includesSample = (project: string, items: Item[], selected: string[]) =>
  project === 'huadong' || items.some((item) => selected.includes(item.key) && item.sample)
export const clientSelection = (project: string, items: Item[], selected: string[]) =>
  project === 'huadong'
    ? selected
    : selected.filter((key) => !items.some((item) => item.key === key && item.drill))

export async function download(project: string, actor: string, d: Detail, scope: Scope) {
  const response = await fetch('/api/dossiers', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ op: scope, actor, confirmed: true, project, ...reference(d) }),
  })
  if (response.status === 401) requireLogin()
  if (!response.ok) throw Error((await response.json()).error || '交接包生成失败')
  if (!response.headers.get('Content-Type')?.includes('zip')) throw Error('未收到 ZIP 文件')
  const filename = response.headers.get('Content-Disposition')?.match(/filename="([A-Za-z0-9.-]+\.zip)"/)?.[1]
  saveBlob(await response.blob(), filename || 'RegPilot-Handover-' + scope + '.zip')
}
