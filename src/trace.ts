import { api, saveBlob, type Task } from './domain'
import { requireLogin } from './Access'

export type Doc = {
  id: string
  version: number
  title: string
  task: string
  created: number
  digest: string
  total: number
  analyses: number
}
export type Docs = { items: Doc[]; selected: string }
export const categories = ['字段与取数', '数据校验', '跨制度核对', '流程与交付', '不适用']
export type TraceProps = {
  designRules?: (id: string) => void
  project: string
  actor: string
  tasks: Task[]
  model?: boolean
  focus?: { id: string; term?: string; task?: string; baseline?: string; group?: string }
  visit: (book: number, row: number) => void
  open: (id: string) => void
  follow: (kind: string, id: string) => Promise<void>
  changed: () => void
}
export type Row = {
  pdf?: import('./notice').NoticeMark | null
  id: string
  asset: string
  ordinal: number
  number: string
  line: number
  article: string
  text: string
  title: string
  topics: string[]
  category: string
  version: number
  state: string
  recorded: string
  owner: string
  late: boolean
  due: string
  priority: string
  actor: string
  closed: boolean
  fieldCount: number
  evidenceCount: number
  blocked: boolean
  updated: number
}
export type Matrix = { items: Row[]; summary: Record<string, number>; book: number }
export type FieldLink = {
  version: number
  scene: string
  name: string
  target: string
  targetId: string
  label: string
  source: string
  system: string
  rule: string
  row: number
  why?: string
  signature?: string
  stale?: boolean
}
export type ProofLink = {
  id: string
  kind: string
  category: string
  time: number
  title: string
  detail: string
  issues: string[]
  sample: boolean
}
export type Draft = {
  title: string
  owner: string
  due: string
  priority: string
  action: string
  criteria: string
  category: string
  conclusion: string
  proof: string
  fields: FieldLink[]
  evidence: ProofLink[]
}
export type Event = {
  version: number
  actor: string
  created: number
  verb: string
  note: string
  state: string
}
export type Full = Row & {
  clause: {
    id: string
    line: number
    article: string
    topics: string[]
    constraints: string[]
    dates: { text: string; role: string; date?: string }[]
    tests: string[]
    action: string
    targets: string[]
  }
  details: Draft
  problems: string[]
  history: Event[]
  canReview: boolean
}
export type Revision = Event & { details: Draft }
export const trace = <T>(project: string, op: string, body: object = {}) =>
  api<T>('requirements', { ...body, op, project })
export const editable = (s: string) => ['待研判', '实施中', '已退回'].includes(s)
export const color = (s: string) =>
  ['已验收', '不适用'].includes(s)
    ? s === '已验收'
      ? 'green'
      : 'grey'
    : ['待重验', '已退回'].includes(s)
      ? 'red'
      : ['待研判', '待验收'].includes(s)
        ? 'orange'
        : 'blue'
export const identify = (f: FieldLink) => JSON.stringify([f.scene, f.targetId])
export async function downloadTrace(project: string, asset: string) {
  const r = await fetch('/api/requirements', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ project, asset, op: 'export', confirmed: true }),
  })
  if (!r.ok) {
    if (r.status === 401) requireLogin()
    throw Error((await r.json()).error || '导出失败')
  }
  saveBlob(
    await r.blob(),
    r.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1] || '监管要求追踪矩阵.xlsx',
  )
}
