import { api, saveBlob } from './domain'
import { requireLogin } from './Access'
import type { Material, Source } from './batch'

export const label = {
  extract: '源表联调',
  test: '数据测试',
  compliance: '合规校验',
  cross: '跨表勾稽',
  batch: '报送比对',
} as const
export type Kind = keyof typeof label
export const states: Record<string, string> = {
  pending: '待执行',
  running: '执行中',
  stopping: '正在停止',
  attention: '需复核',
  completed: '已执行',
  ready: '已完成',
  stopped: '已停止',
  skipped: '已跳过',
  blocked: '联调拦截',
  failed: '未完成',
  interrupted: '已中断',
}
export const inProgress = (s: string) => s === 'running' || s === 'stopping'
export type Doc = Pick<Material, 'id' | 'name' | 'format' | 'sha' | 'size' | 'created'> & { upstream: string }
export type Metrics = {
  rows: number
  risks: number
  gap: boolean
  caution: boolean
  measure: string
  output?: Pick<Doc, 'id' | 'name' | 'sha'>
}
export type Slot = { role: string; source: Source; locked: boolean; producer?: string; replacement?: string }
export type Task = {
  id: string
  family: string
  revision: number
  created: number
  kind: Kind
  name: string
  scope: string
  date: string
  demo: boolean
  previous: Metrics
  inputs: Slot[]
}
export type Step = Task & {
  state: string
  started: number
  completed: number
  child: string
  detail: string
  outcome: Partial<Metrics>
}
export type Head = {
  id: string
  name: string
  created: number
  completed: number
  state: string
  actor: string
  total: number
  demo: boolean
}
export type Catalog = { items: Task[]; materials: Doc[]; limit: number; history: Head[] }
export type Preview = { steps: Task[]; materials: Record<string, Doc>; digest: string; demo: boolean }
export type Group = Head & Omit<Preview, 'steps'> & { steps: Step[]; stopped_by: string }
export type Changes = Record<string, string>
export type Target = { doc: Doc; tasks: Task[]; sheets: string[]; producer?: Task }
export type Open = (kind: Kind, id: string) => void
export const fingerprint = (s: string) => s.slice(0, 10)
export const sourceLabel = (spec: Source) =>
  (spec.sheet ? spec.sheet + ' · ' : '') + '表头第 ' + spec.header + ' 行'
export const post = <T>(project: string, op: string, args: object = {}) =>
  api<T>('reruns', { project, op, ...args })

export function bindings(tasks: Task[], docs: Record<string, Doc>) {
  const items = new Map<string, Target>()
  const locks = new Map<string, Doc>()
  for (const s of tasks)
    for (const a of s.inputs) {
      const key = a.source.id
      if (a.locked) {
        locks.set(key, docs[key])
        continue
      }
      const doc = docs[key]
      const target: Target = items.get(key) ?? {
        doc,
        tasks: [],
        sheets: [],
        producer: tasks.find((x) => x.kind === 'extract' && x.family === doc.upstream),
      }
      if (!target.tasks.includes(s)) target.tasks.push(s)
      const desc = sourceLabel(a.source)
      if (!target.sheets.includes(desc)) target.sheets.push(desc)
      items.set(key, target)
    }
  const list = Array.from(items.values())
  return {
    direct: list.filter((x) => !x.producer),
    automatic: list.filter((x) => x.producer),
    locked: Array.from(locks.values()),
  }
}
export async function exportGroup(project: string, id: string) {
  const r = await fetch('/api/reruns', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ project, op: 'export', id }),
  })
  if (r.status === 401) requireLogin()
  if (!r.ok) throw Error((await r.json()).error || '复测记录导出失败')
  if (!r.headers.get('Content-Type')?.includes('spreadsheetml')) throw Error('未收到复测工作簿')
  saveBlob(await r.blob(), 'RegPilot-Rerun-' + id.slice(0, 10) + '.xlsx')
}
