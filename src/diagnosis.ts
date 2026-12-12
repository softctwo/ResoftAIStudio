import { api, saveBlob } from './domain'
import { requireLogin } from './Access'

export type Ref = { id: string; version: number }
export type Signal = Ref & {
  title: string
  category: string
  status: string
  owner: string
  due: string
  priority: string
  external?: string
  task: string
  theme: string
  area?: string
  hints: string[]
  reopened: number
  updated: number
  covered?: boolean
  reviewed?: boolean
}
export type Observation = Signal & {
  evidence: string
  note: string
  retest: string
  reportedCause: string
  reopenCount: number
}
export type Head = Ref & {
  created: number
  actor: string
  stage: string
  stale: boolean
  count: number
  title: string
  theme: string
  layer: string
  owner: string
  due: string
}
export type Group = {
  theme: string
  all: number
  open?: number
  high?: number
  new?: number
  reopened?: number
}
export type Board = {
  records: Head[]
  groups: Group[]
  stats: Record<string, number>
  total: number
  items: Signal[]
  themes: string[]
  layers: string[]
}
export type Tip = { theme: string; check: string; action: string; test: string }
export type Suggestion = Head & { solution: string; prevention: string; proof: string }
export type Guide = Tip & {
  private: Suggestion[]
  library: (Ref & { title: string; solution: string; acceptance: string })[]
}
export type Proposed = {
  items: Observation[]
  options: (Tip & { count: number })[]
  mode: string
  notice: string
}
export type Draft = {
  title: string
  theme: string
  layer: string
  owner: string
  due: string
  impact: string
  reason: string
  solution: string
  prevention: string
  proof: string
}
export type Revision = {
  version: number
  stage: string
  actor: string
  created: number
  comment: string
  data: Draft
  facts: Signal[]
}
export type RecordDetail = Head & {
  data: Draft
  items: Observation[]
  history: Revision[]
  shared: {
    item: string
    version: number
    edition: number
    kind: string
    title: string
    status: string
    created: number
  }[]
  selfReview: boolean
  mine: boolean
  linked: { ticket: string; item: string; title: string; status: string }[]
}
export const dx = <T>(project: string, op: string, args: object = {}) =>
  api<T>('diagnosis', { project, op, ...args })
export const reference = ({ id, version }: Ref) => ({ id, version })
export const shortId = (r: Ref) => r.id.slice(0, 8).toUpperCase() + ' · V' + r.version
export const stateLabel = (r: Head) => (r.stale ? '待更新' : r.stage)
export const contentNames = {
  impact: '影响范围',
  reason: '根因与定位依据',
  solution: '纠正措施',
  proof: '验证记录与结论',
  prevention: '防复发检查',
}
export const contentKeys = Object.keys(contentNames) as (keyof typeof contentNames)[]
export async function downloadDx(project: string, item: Ref) {
  const res = await fetch('/api/diagnosis', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ project, op: 'export', ...reference(item), confirmed: true }),
  })
  if (!res.ok) {
    if (res.status === 401) requireLogin()
    throw Error((await res.json()).error || '复盘底稿下载失败')
  }
  const name = res.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1]
  saveBlob(await res.blob(), name || 'RegPilot-diagnosis.xlsx')
}
