import { requireLogin } from './Access'
import { saveBlob } from './domain'
import type { Doc, Row, FieldLink, ProofLink } from './trace'

export type Scope = Pick<Doc, 'id' | 'title' | 'version' | 'digest' | 'task' | 'created'>
export type Clause = Pick<
  Row,
  | 'id'
  | 'number'
  | 'ordinal'
  | 'article'
  | 'text'
  | 'line'
  | 'pdf'
  | 'state'
  | 'owner'
  | 'version'
  | 'title'
  | 'updated'
  | 'category'
> & { fields: FieldLink[]; evidence: ProofLink[] }
export type Signal = { label: string; before: string[]; after: string[]; hint: string }
export type Group = { before: string[]; after: string[]; kind: string }
export type Decision = {
  item: string
  version: number
  action: string
  refs: Group
  note: string
  created: number
  actor: string
  ticket?: { id: string; status: string; title: string; owner: string; version: number }
}
export type Chunks = [string, boolean][]
export type Change = Group & {
  suggested: number
  candidates: (FieldLink & { term: string })[]
  key: string
  signals: Signal[]
  important: boolean
  method: string
  score: number
  options: { id: string; score: number }[]
  fields: number
  evidence: number
  spans?: [Chunks, Chunks]
  status: string
  decision: Decision | null
  stale: boolean
}
export type Comparison = {
  baseline: Scope
  current: Scope
  version: number
  token: string
  items: Change[]
  rows: Record<string, Clause>
  history: Decision[]
  stats: { total: number; changed: number; important: number; todo: number; fields: number; linked: number }
}
export type Advice = {
  mode: string
  actions: { label: string; count: number; hint: string }[]
  token: string
}
export const actions = [
  '登记问题',
  '无需调整',
  '重新确认',
  '撤回说明',
  '合并配对',
  '拆开配对',
  '导出底稿',
] as const
export type Action = (typeof actions)[number]
export function label(ids: string[], rows: Comparison['rows']) {
  return ids.map((k) => rows[k].number).join('、') || '—'
}
export function sample(r: Change, rows: Comparison['rows']) {
  const text = rows[(r.after.length ? r.after : r.before)[0]].text
  return text.slice(0, 68)
}
export function eligible(action: Action, selection: Change[]) {
  if (action === '导出底稿') return true
  if (!selection.length || selection.length > 30) return false
  switch (action) {
    case '重新确认':
      return selection.every((r) => r.stale)
    case '撤回说明':
      return selection.every((r) => r.decision && !r.decision.ticket)
    case '合并配对':
      return (
        selection.length >= 2 &&
        selection.every((r) => !r.decision) &&
        (['before', 'after'] as const).every((k) => {
          const n = selection.reduce((a, r) => a + r[k].length, 0)
          return n >= 1 && n <= 10
        })
      )
    case '拆开配对':
      return (
        selection.length === 1 &&
        !selection[0].decision &&
        selection[0].before.length + selection[0].after.length > 1
      )
    default:
      return selection.every((r) => !r.decision)
  }
}
export async function downloadChanges(project: string, board: Comparison) {
  const res = await fetch('/api/requirements', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      project,
      asset: board.current.id,
      baseline: board.baseline.id,
      op: 'deltaExport',
      token: board.token,
      confirmed: true,
    }),
  })
  if (!res.ok) {
    if (res.status === 401) requireLogin()
    throw Error((await res.json()).error || '导出失败')
  }
  saveBlob(
    await res.blob(),
    res.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1] || '发文修订比对.xlsx',
  )
}
