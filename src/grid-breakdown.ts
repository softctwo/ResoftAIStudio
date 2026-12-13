import { saveBlob } from './domain'
import type { Side, ResultRow, BatchesProps, Batch } from './batch'
export type OriginProps = Pick<BatchesProps, 'actor' | 'project' | 'investigate'> & {
  run: Batch
  row: ResultRow
}
export type Column = { id: string; left: string; right: string; org: boolean; currency: boolean }
export type Source = {
  id: string
  name: string
  revision: number
  family: string
  wire: boolean
  sha: string
  value: Record<Side, string>
  units: Record<Side, string>
  dates: Record<Side, string>
  columns: Column[]
  materials: Record<Side, string>
}
export type Options = { items: Source[]; example: boolean }
export type Limit = { id: string; values: string[] }
export type Line = {
  k: string
  key: string[]
  flag: boolean
  reason: string
  lines: (number | null)[]
  states: string[]
  counts: number[]
  amounts: (string | null)[]
  delta: string | null
  issues: string[]
}
export type Result = {
  token: string
  cell: {
    key: string[]
    date: string
    scheme: string
    demo: boolean
    sha: string
    left: { sheet: string; addr: string; amount: string }
    right: { sheet: string; addr: string; amount: string }
  }
  detail: Omit<Source, 'materials'> & { materials: Record<Side, { name: string; sha: string; id: string }> }
  scope: { note: string; filters: Limit[]; org: string; currency: string }
  sides: { rows: number; included: number; excluded: number; unknown: number }[]
  keys: number
  blocked: number
  blockers: Record<string, number>
  warnings: string[]
  left: string | null
  right: string | null
  net: string | null
  gross: string | null
  report: string
  initialGap: string | null
  priorGap: string | null
  balanced: boolean
  buckets: { label: string; count: number; net: string | null; gross: string | null; items: Line[] }[]
  limit: number
}
export const colLabel = (c: Column) => (c.left === c.right ? c.left : c.left + ' / ' + c.right)
export const description = (result: Pick<Result, 'cell' | 'detail' | 'scope'>) => {
  const { columns } = result.detail
  const { org, currency, filters } = result.scope
  const field = (id: string) => {
    const c = columns.find((c) => c.id === id)
    return c ? colLabel(c) : '整份声明'
  }
  return [
    field(org) + ' = ' + result.cell.key[0],
    field(currency) + ' = ' + result.cell.key[4],
    ...filters.map((x) => field(x.id) + ' ∈ ' + x.values.join('、')),
  ].join('　·　')
}
export async function download(project: string, parameters: object, token: string) {
  const res = await fetch('/api/batches', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...parameters, token, project, op: 'gridContributions', confirmed: true }),
  })
  if (!res.ok) throw Error((await res.json()).error || '生成指标底稿失败')
  if (!res.headers.get('Content-Type')?.includes('application/zip')) throw Error('服务未返回明细底稿包')
  saveBlob(await res.blob(), '指标复算-' + token.slice(0, 12) + '.zip')
}
