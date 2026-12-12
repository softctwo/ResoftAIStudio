import { api, saveBlob, type Ticket } from './domain'
import type { Source } from './batch'
import { requireLogin } from './Access'

export type Filters = {
  q: string
  status: string
  category: string
  task: string
  priority: string
  owner: string
  channel: string
  overdue: boolean
}
export type Shared = {
  project: string
  actor: string
  close: () => void
  done: (s: string) => void
}
export type Field = {
  key: string
  label: string
  required: boolean
  limit: number
  header: string
  matches: string[]
}
export type Match = { fields: Field[]; options: Record<string, Record<string, string>> }
export type Code = { key: string; raw: string; value: string; custom: boolean; count: number }
export type Columns = Record<string, string>
export type Config = { source: Source; bind: Columns; codes: Code[] }
export type Counts = { added: number; updated: number; skipped: number; accepted: number; unchanged: number }
export type History = {
  imports: {
    id: string
    label: string
    name: string
    actor: string
    created: number
    stats: Counts
    spec: Config
  }[]
  trackers: string[]
}
export type Snapshot = Config & {
  version: number
  label: string
  actor: string
  time: number
  name: string
  sha: string
  line: number
  action: string
  values: Columns
  supplied: Columns
}
export type SourceLog = { fields: Field[]; snapshots: Snapshot[] }
export type Review = {
  line: number
  external: string
  title: string
  category: string
  owner: string
  status: string
  errors: string[]
  action: string
  risks: string[]
  changes: { field: string; before: string; local: string; after: string }[]
}
export type Plan = { digest: string; rows: Review[]; codes: Code[]; stats: Record<string, number> }
export type Action =
  | { type: 'import' }
  | { type: 'export'; count: number; filters: Filters }
  | { type: 'bulk'; items: Ticket[] }
  | { type: 'history'; item: Ticket }
export const ix = <T>(project: string, op: string, data: object = {}) =>
  api<T>('issues', { ...data, op, project })
export async function issueDownload(project: string, op: 'export' | 'template', data: object = {}) {
  const res = await fetch('/api/issues', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ project, op, ...data }),
  })
  if (!res.ok) {
    if (res.status === 401) requireLogin()
    throw Error((await res.json()).error || '台账下载失败')
  }
  const name = res.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1]
  saveBlob(await res.blob(), name || 'RegPilot-issues.xlsx')
}
