import { api, saveBlob } from './domain'
import { requireLogin } from './Access'
export const modes = {
  overview: '项目风险',
  issues: '问题盘点',
  tests: '测试复盘',
  governance: '整改跟进',
  register: '逐表核验',
  delivery: '交付缺口',
  knowledge: '经验检索',
  tools: '实施工具',
}
export type Mode = keyof typeof modes
export const filters = {
  all: '全部未结',
  high: '高优先级',
  late: '逾期',
  unassigned: '待分派',
  data: '数据问题',
  product: '产品问题',
  retest: '待复测',
  mine: '我负责的',
}
export type Destination = { kind: string; id: string }
export type Move = Destination & {
  label: string
  title: string
  action: string
  fact: string
  n: number
  rank: number
}
export type Evidence = Destination & {
  title: string
  category: string
  summary: string
  note: string
  level: string
  version: string
}
export type Past = { id: string; title: string; scope: Mode; created: number; actor: string }
export type Answer = {
  project: string
  projectName: string
  created: number
  scope: Mode
  filters: (keyof typeof filters)[]
  title: string
  summary: string
  date: string
  actor: string
  mode: string
  actions: Move[]
  sections: { items: Evidence[]; label: string; total: number }[]
  term?: string
  distribution: { label: string; value: number }[]
  metrics: { label: string; value: number }[]
  note: string
  digest: string
  choice?: { created: number; mode: string; index: number }
  seal?: string
  id?: string
  checksum?: string
  changed?: boolean
  saved?: number
  repeated?: boolean
}
export type Ask = { prompt?: string; scope?: Mode; term?: string; filter?: string }
export const assistant = <T>(project: string, actor: string, op: string, params: object = {}) =>
  api<T>('assistant', { project, actor, op, ...params })
export async function queryAssistant(project: string, actor: string, model: boolean, request: Ask) {
  const result = await assistant<{ handled: boolean; answer?: Answer }>(project, actor, 'ask', {
    ...request,
    model,
  })
  return result.answer
}
export async function exportBrief(project: string, id: string) {
  const response = await fetch('/api/assistant', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ project, id, op: 'export' }),
  })
  if (response.status === 401) requireLogin()
  if (!response.ok) throw Error((await response.json()).error || '无法导出项目简报')
  if (!response.headers.get('Content-Type')?.includes('wordprocessingml')) throw Error('未收到简报文档')
  saveBlob(await response.blob(), 'RegPilot-Brief-' + id.slice(0, 10) + '.docx')
}
