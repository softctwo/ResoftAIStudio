import { api, saveBlob } from './domain'
import { requireLogin } from './Access'

export type Scope = 'shared' | 'project'
export type Basic = {
  code: string
  title: string
  version: number
  scope: Scope
  tables: number
  fields: number
  digest: string
  origin?: string
  sample?: boolean
  readonly?: boolean
  pending?: boolean
}
export type Item = Basic & {
  id: string
  series: string
  state: '已发布' | '待复核' | '已撤回' | '已退回'
  reviewed: number
  own: boolean
  mine?: boolean
  author?: string
  created?: number
  reviewer?: string
  comment?: string
  adopted?: number
  uses?: number
}
export type Stats = {
  tables: number
  fields: number
  scenes: number
  mappings: number
  linked: number
  adjusted: number
  conflicts: number
  kept: number
  order: number
  local: number
}
export type Adoption = {
  id: string
  series: string
  code: string
  title: string
  version: number
  revision: number
  edition: string
  amount: number
  actor: string
  created: number
  modified: boolean
  counts: Stats
  reviewNote?: string
}
export type Book = {
  version: number
  warning: string
  tables: { id: string; table: string; label: string; fields: number }[]
}
export type Index = { items: Item[]; requests: Item[]; uses: Adoption[]; book: Book }
export type Table = { table: string; label: string; domain: string; fields: string[][] }
export type Advice = {
  version: number
  blank: { id: string; label: string; fields: number }[]
  hints: Record<string, { state: string; candidates: { id: string; reason: string; overlap: number }[] }>
}
export type Difference = {
  counts: Record<string, number>
  items: { table: string; field: string; action: string; before: string[] | null; after: string[] | null }[]
}
export type Detail = {
  item: Item
  versions: Item[]
  definitions: Table[]
  difference: Difference
  advice: Advice | null
  warning: string
}
export type Preview = {
  token: string
  item: Basic
  definitions: Table[]
  difference: Difference
  ignoredColumns?: string[]
}
export type Plan = {
  base: number
  modified: boolean
  counts: Stats
  pairs: { table: string; id: string }[]
  impact: { before: number; after: number; affected: number; regressions: string[] }
  details: { table: string; field: string; action: string; before: string; after: string; tags: string[] }[]
  sync: boolean
  owner: string
  bookDigest: string
}
export type ApplyCheck = { plan: Plan; token: string }
export type Usage = {
  id: string
  version: number
  actor: string
  created: number
  note: string
  reviewNote?: string
  item: Item
  plan: Plan
}
export type Outcome = { id: string; state: string; version: number; modified: boolean; existing: boolean }

export const standard = <T>(project: string, op: string, args: object = {}) =>
  api<T>('standards', { ...args, project, op })
export const scopeLabel = (item: Basic) => (item.scope === 'shared' ? '公司共享' : '仅本项目')
export async function exportStandard(project: string, op: 'example' | 'download' | 'report', id = '') {
  const res = await fetch('/api/standards', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ project, op, id }),
  })
  if (res.status === 401) requireLogin()
  if (!res.ok) throw Error((await res.json()).error || '无法下载')
  if (!res.headers.get('Content-Type')?.includes('spreadsheetml')) throw Error('未收到标准接口表')
  const name = res.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1]
  saveBlob(await res.blob(), name || 'RegPilot-Interface.xlsx')
}
export function contains(query: string, ...list: string[]) {
  const q = query.trim().toLowerCase()
  return !q || list.some((v) => v.toLowerCase().includes(q))
}
export function toggle(original: Set<string>, keys: string[], on: boolean) {
  const next = new Set(original)
  for (const key of keys)
    if (on) next.add(key)
    else next.delete(key)
  return next
}
