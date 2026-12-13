import { request, type DeskProps, type Item } from './dossier'
import { saveBlob } from './domain'
import { requireLogin } from './Access'
export type Counts = Record<string, number>
export type Plan = {
  code: string
  regime: string
  title: string
  owner: string
  unit: string
  due: string
  note: string
  stages: string[]
}
export type Cell = { state: string; problem?: string; amount: number }
export type Ref = Pick<Item, 'kind' | 'title' | 'key' | 'id' | 'revision'> & {
  stage: string
  date: string
  seal: string
}
export type Option = Ref &
  Pick<Item, 'blocks' | 'warnings' | 'summary' | 'sample'> & { score: number; reasons: string[] }
export type Row = Plan & {
  id: string
  cells: Record<string, Cell>
  done: number
  revision: number
  late: boolean
  updated: number
  actor: string
  seal: string
  ready: boolean
  state: string
  recorded: string
  since: number
}
export type Version = {
  version: number
  n: number
  created: number
  actor: string
  note: string
  summary: Counts
  digest: string
}
export type Register = {
  date: string
  version: number
  today: string
  labels: Record<string, string>
  digest: string
  rows: Row[]
  stages: Record<string, Counts>
  summary: Counts
  versions: Version[]
  periods: { version: number; period: string; n: number }[]
}
export type Links = Record<string, { actor: string; note: string; refs: Ref[] }>
export type Detail = {
  row: Row
  links: Links
  history: {
    actor: string
    links: Links
    note: string
    state: string
    action: string
    revision: number
    version: number
    created: number
    current: boolean
    digest: string
  }[]
}
type Change = { kind: string; row: Plan; before: Plan | null; fields: string[] }
export type Preview = { rows: Plan[]; summary: Counts; changes: Change[]; digest: string }
export type Proposal = { id: string; revision: number; stage: string; ref: Ref; reasons: string[] }
export type Advice = {
  summary: { key: string; missing: number; late: number }[]
  mode: string
  proposals: Proposal[]
  others: Counts
}
export type Action = 'Submit' | 'Sign' | 'Reopen' | 'Return'
export const actions: Record<Action, string> = {
  Submit: '提交核验',
  Sign: '核验通过',
  Reopen: '重开核验',
  Return: '退回补正',
}
export type Desk = DeskProps & {
  data: Register
  close: () => void
  refresh: (msg: string) => void
  handover: () => void
}
export const scopeAPI = <T>(d: Desk, op: string, body: object = {}) =>
  request<T>(d.project, 'scope' + op, { actor: d.actor, date: d.data.date, version: d.data.version, ...body })
export const selection = (rows: Row[]) => rows.map(({ id, revision }) => ({ id, revision }))
export const tint = (s: string) =>
  ['已关联', '已核验'].includes(s)
    ? 'good'
    : ['受阻', '待重核', '已退回'].includes(s)
      ? 'bad'
      : ['缺证据', '待补齐'].includes(s)
        ? 'blank'
        : ['需说明', '已说明'].includes(s)
          ? 'warn'
          : 'wait'
export const progress = (a: number, b: number) => (b ? Math.floor((100 * (a || 0)) / b) : 0)
export const changeSummary = (s: Counts) =>
  Object.entries(s)
    .map(([k, n]) => k + ' ' + n)
    .join(' · ') || '无变化'
export const spec = (r: Plan): Plan => ({
  code: r.code,
  regime: r.regime,
  title: r.title,
  unit: r.unit,
  owner: r.owner,
  due: r.due,
  note: r.note,
  stages: r.stages,
})
export const empty = (data: Register): Plan => ({
  regime: '',
  code: '',
  title: '',
  unit: '',
  owner: '',
  due: data.date,
  stages: Object.keys(data.labels),
  note: '',
})
export function revise(values: Row[], selected: string[], value: boolean) {
  const ids = new Set(selected)
  for (const r of values) value ? ids.add(r.id) : ids.delete(r.id)
  return [...ids]
}
export async function scopeDownload(project: string, r: Register, template: boolean, actor: string) {
  const response = await fetch('/api/dossiers', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      actor,
      project,
      date: r.date,
      version: r.version,
      digest: r.digest,
      op: template ? 'scopeTemplate' : 'scopeExcel',
    }),
  })
  if (response.status === 401) requireLogin()
  if (!response.ok) throw Error((await response.json()).error || '生成范围清单失败')
  if (!response.headers.get('Content-Type')?.includes('spreadsheetml')) throw Error('没有收到 Excel 文件')
  saveBlob(
    await response.blob(),
    template ? '报表范围模板.xlsx' : '报表实施范围-' + r.date + '-V' + r.version + '.xlsx',
  )
}
