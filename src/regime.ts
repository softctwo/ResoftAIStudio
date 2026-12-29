import { api, saveBlob } from './domain'
import { requireLogin } from './Access'

export type Catalog = {
  id: string
  code: string
  title: string
  version: string
  sources: string[]
  notes: string[]
  tables: number
  fields: number
  status?: string
  label?: string
  versionDate?: string
}
export type TableRow = {
  catalog: string
  code: string
  table: string
  label: string
  domain: string
  fields: number
  schedule: {
    national: { load: string; freq: string; sla: string }
    local: { load: string; freq: string; sla: string }
    note: string
  }
}
export type Index = {
  items: Catalog[]
  tables: TableRow[]
  trustedTables: { table: string; label: string; domain: string; fields: number }[]
  orgTypes: { code: string; name: string; meaning: string }[]
  rules: { intra: number; cross: number }
  crossSample: string
  sample?: boolean
  label?: string
  notice?: string
  adoption?: {
    status: string
    label: string
    catalog: string
    source: string
    version: string
    versionDate: string
    title: string
  }
}
export type Finding = { table?: string; rule?: string; line?: number; field?: string; level: string; message: string }

export const regime = <T>(project: string, op: string, args: object = {}) =>
  api<T>('regime', { ...args, project, op })

export async function downloadRegime(
  project: string,
  kind: string,
  catalog = 'ybt-2.0',
  tables?: string[],
) {
  const res = await fetch('/api/regime', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ project, op: 'download', kind, catalog, tables }),
  })
  if (res.status === 401) requireLogin()
  if (!res.ok) throw Error((await res.json()).error || '无法下载')
  const name = res.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1]
  saveBlob(await res.blob(), name || 'RegPilot-regime.xlsx')
}
