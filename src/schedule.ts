import { api, saveBlob } from './domain'
import { requireLogin } from './Access'

export const ids = ['policy', 'etl', 'test', 'compare', 'compliance', 'delivery', 'release'] as const
export type Phase = (typeof ids)[number]
export const phases = ['法规与需求', 'ETL 开发', '数据测试', '数据比对', '合规校验', '项目交付', '应用部署']
export const progress = ['待开始', '推进中', '受阻', '已完成', '不适用']
export type Stage = {
  id: Phase
  start: string
  due: string
  owner: string
  status: string
  criterion: string
  note: string
}
export type Item = Stage & {
  label: string
  remain: number | null
  open: boolean
  late: boolean
  soon: boolean
}
export type Version = { version: number; reason: string; actor: string; created: number }
export type Plan = Version & { items: Stage[] }
export type Metrics = {
  late: number
  done: number
  total: number
  blocked: number
  unassigned: number
  soon: number
}
export type Issues = {
  pending: number
  high: number
  product: number
  data: number
  overdue: number
  unassigned: number
}
type Urgent = {
  id: string
  title: string
  priority: string
  owner: string
  due: string
  category: string
  status: string
  late: boolean
}
export type Activity = { page?: string; text: string; label: string; tone: 'ok' | 'live' | 'watch' }
export type Board = {
  today: string
  plan: Plan
  metrics: Metrics & { items: Item[] }
  issues: Issues
  priority: Urgent[]
  activity: Partial<Record<Phase, Activity>>
}
export type Account = {
  id: string
  name: string
  planned: number
  next: Pick<Item, 'label' | 'owner' | 'due' | 'status'> | null
  plan: Metrics
  issues: Issues
}
export const schedule = <T>(project: string, op: string, params: object = {}) =>
  api<T>('schedule', { project, op, ...params })
export const calendar = (date: string) => Date.parse(date + 'T00:00:00Z') / 86400000
export const plus = (day: string, days: number) =>
  new Date((calendar(day) + days) * 86400000).toISOString().slice(0, 10)
export const label = (s: Item) =>
  s.late
    ? '已逾期'
    : s.status === '受阻'
      ? s.status
      : s.soon
        ? s.remain === 0
          ? '今日到期'
          : '即将到期'
        : s.status
export const tone = (s: Item) =>
  s.late || s.status === '受阻'
    ? 'bad'
    : s.soon
      ? 'watch'
      : s.status === '已完成'
        ? 'ok'
        : s.status === '推进中'
          ? 'live'
          : 'hold'
export async function downloadPlan(project: string, version: number) {
  const r = await fetch('/api/schedule', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ project, version, op: 'export' }),
  })
  if (r.status === 401) requireLogin()
  if (!r.ok) throw Error((await r.json()).error || '导出失败')
  if (!r.headers.get('Content-Type')?.includes('spreadsheetml')) throw Error('未收到计划工作簿')
  saveBlob(await r.blob(), 'RegPilot-Plan-V' + version + '.xlsx')
}
