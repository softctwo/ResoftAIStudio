import { requireLogin } from './Access'
import { saveBlob } from './domain'
import { toFile } from './meeting'
import type { Board, Group } from './govern'

export type PacketPlan = {
  groups: { unit: string; owner: string; total: number; issues: number; rules: string[] }[]
  total: number
  dimension: string
  digest: string
  locators: boolean
}
export type Packet = {
  id: string
  unit: string
  owner: string
  actor: string
  created: number
  revision: number
  status: string
  received: number
  total: number
  waiting: number
  locators: boolean
  canCancel: boolean
  revoked: number
  reason: string
  by: string
}
export type Inbox = { rows: Packet[]; page: number; total: number; size: number }
export type Incoming = {
  code: string
  version: number
  packet: string
  owner: string
  unit: string
  rule: string
  field: string
  file: number
  line: number
  note: string
  status: string
  answer: Partial<{ sender: string; cause: string; analysis: string; measure: string; reference: string }>
}
export type Submission = { digest: string; rows: Incoming[]; counts: Record<string, number>; files: number }
export type ExchangeProps = {
  state: Board
  project: string
  actor: string
  groups: Group[]
  selected: boolean
  refresh: (message: string) => void
  close: () => void
}

export async function createPacket(data: object) {
  const res = await fetch('/api/quality', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...data, op: 'govPack', confirmed: true }),
  })
  if (!res.ok) {
    if (res.status === 401) requireLogin()
    throw Error((await res.json()).error || '导出未完成，请刷新后重试')
  }
  const name = res.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1]
  saveBlob(
    await res.blob(),
    name || 'governance.' + (res.headers.get('Content-Type')?.includes('application/zip') ? 'zip' : 'xlsx'),
  )
}

export async function readPackets(files: File[]) {
  if (!files.length || files.length > 32 || files.some((f) => !f.name.toLowerCase().endsWith('.xlsx')))
    throw Error('请选择 1 至 32 份原始 XLSX 反馈工作簿，压缩包请先解压')
  if (
    files.some((f) => !f.size || f.size > 1024 * 1024) ||
    files.reduce((n, f) => n + f.size, 0) > 4 * 1024 * 1024
  )
    throw Error('工作簿单份最多 1 MiB，合计不超过 4 MiB')
  return Promise.all(files.map(async (f) => (await toFile(f, 1)).encoded))
}
