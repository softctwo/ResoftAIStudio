export type Header = {
  id: string
  title: string
  digest: string
  owner: string
  due: string
  total: number
  scenes: number
  mode: string
  scopeName: string
  demo: number
  actor: string
  created: number
  stopped?: number
}
export type PoolItem = {
  id: string
  title: string
  tab: string
  scene: string
  revision: number
  actor: string
  version: number
  demo: boolean
  hold: string
  day: string
  matched: Record<string, number>
  pending: Record<string, number>
  roles: Record<string, number>
}
export type Page<T> = { items: T[]; offset: number; more: boolean }
export type Pool = Page<PoolItem> & {
  roles: string[]
  gaps: Record<string, string>
  tags: Record<string, string>
}
export type Subjects = Record<
  string,
  { role: string; field: string; label: string; reason: string; line: number }
>
type Parent = { id: string; role: string; digest: string; skipped: { code: string; reason: string }[] }
type Clarification = {
  version: number
  topic: string
  name: string
  field: string
  prior: number
  prompt: string
}
export type Plan = Pick<Header, 'title' | 'demo' | 'due' | 'owner' | 'total' | 'scenes' | 'mode'> & {
  scopeName: string
  follow?: Parent
  review?: Clarification
  token: string
  counts: Record<string, number>
  members: {
    id: string
    title: string
    table: string
    code: string
    revision: number
    selected?: Subjects
    entries: Record<string, string[]>
  }[]
}
export type Progress = {
  total: number
  scenes: number
  resolved?: number
  blank?: number
  need?: number
  held?: number
  unlinked?: number
}
export type Recorded = {
  follow?: Parent
  review?: Clarification
  today: string
  record: Header
  stopped?: { created: number; reason: string; actor: string }
  members: {
    id: string
    selected?: Subjects | null
    question?: string
    latest: string
    revision: number
    version: number
    title: string
    table: string
    code: string
    hold: string
    roles: Record<string, Progress>
  }[]
  roles: Record<string, Progress>
}
export const dueDay = (day: string) =>
  new Date(new Date(day + 'T00:00:00Z').getTime() + 7 * 86400000).toISOString().slice(0, 10)
export const fmt = (v: number) => v.toLocaleString('zh-CN')
export const date = (n: number) =>
  new Date(n * 1000).toLocaleDateString('zh-CN', { timeZone: 'Asia/Shanghai' })
export const sum = (items: number[]) => items.reduce((a, b) => a + b, 0)
export const unresolved = (v: Progress) => (v.blank || 0) + (v.need || 0)
