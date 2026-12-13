import type { Entries } from './GridHistory'
import { saveBlob } from './domain'
import type { Column, Limit, Result } from './grid-breakdown'

export type Cell = {
  code: string
  k: string
  titles: string[]
  addresses: (string | null)[]
  left: string | null
  right: string | null
  hold: string
}
export type Code = {
  value: string
  counts: number[]
  amounts: (string | null)[]
  blocked: number[]
  proposed: string
  hint: string
}
export type Inspection = Pick<Result, 'cell' | 'detail' | 'sides'> & {
  column: Column
  history: Entries
  codes: Code[]
  targets: Cell[]
  stamp: string
  plan: Result['scope']
}
export type Group = Cell & {
  status: string
  values: string[]
  counts: number[]
  amounts: (string | null)[]
  blocked: number[]
  net: string | null
  initialGap: string | null
  priorGap: string | null
}
export type Outcome = {
  selected: number
  outcomes: Group[]
  stats: Record<string, number>
  excluded: Record<string, string>
  token: string
}
export type Choice = { code: string; reason: string; skip: boolean }
export type Query = {
  id: string
  k: string
  actor: string
  detail: string
  note: string
  org: string
  currency: string
  filters: Limit[]
}
export const blank = (): Choice => ({ code: '', reason: '', skip: false })
export const complete = (c: Choice) => (c.skip ? c.reason.trim().length >= 4 : !!c.code)
export const title = (c: Cell) => (c.titles[0] === c.titles[1] ? c.titles[0] : c.titles.join(' → '))
export const codeTarget = (c: Cell) => c.code + '　' + title(c)
export async function downloadAxis(project: string, params: object, token: string, archive = false) {
  const response = await fetch('/api/batches', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...params, token, project, op: archive ? 'gridAxisArchiveFile' : 'gridAxisFile' }),
  })
  if (!response.ok) throw Error((await response.json()).error || '生成分项复算底稿失败')
  if (!response.headers.get('Content-Type')?.includes('spreadsheetml')) throw Error('没有收到指标复算工作簿')
  saveBlob(
    await response.blob(),
    (archive ? '归档分项复算-' : '本列分项复算-') + token.slice(0, 12) + '.xlsx',
  )
}
