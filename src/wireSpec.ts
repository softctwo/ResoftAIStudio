import { api, saveBlob } from './domain'
import { requireLogin } from './Access'

export type WirePackInfo = {
  id: string
  title: string
  regime: string
  kind: string
  source: string
  sourceDate: string
  packVersion: string
  disclaimer: string
  layout: string
}
export type WirePack = WirePackInfo & {
  format: string
  formatVersion: number
  sampleCsv: string
  structure: {
    layout: string
    encoding: string
    delimiter: string
    header: boolean
    recordTag?: string
    fields: { name: string; type: string; required: boolean; length: number }[]
    control?: { headerMark: string; trailerMark: string; countField: string }
  }
  digest: { alg: string; required: boolean }
  signature: { alg: string; required: boolean }
  encryption: { alg: string; required: boolean }
  naming: { pattern: string }
  channel: { protocol: string }
}
export type WireKey = { id: string; kind: string; alg: string; public: string }
export type WireIssue = { level: string; code: string; message: string }
export type WireCheck = {
  ok: boolean
  records: number
  issues: WireIssue[]
  packId: string
  source: string
  sourceDate: string
  disclaimer: string
  note: string
}
export type WireGenerated = {
  file: string
  archive: string
  records: number
  preview: string
  manifest: {
    digest: string
    signature: string
    encrypted: boolean
    source: string
    sourceDate: string
    disclaimer: string
  }
  material: { id: string; name: string } | null
  materialNote?: string
}
export const wireSpec = <T>(project: string, op: string, data: object = {}) =>
  api<T>('wire-spec', { ...data, project, op })
export async function downloadWire(project: string, archive: string) {
  const res = await fetch('/api/wire-spec', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ project, op: 'download', archive, confirmed: true }),
  })
  if (!res.ok) {
    if (res.status === 401) requireLogin()
    throw Error((await res.json()).error || '下载失败')
  }
  const name = res.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1]
  saveBlob(await res.blob(), name || archive)
}
export async function encodeWireFile(file: File) {
  if (file.size > 4 * 1024 * 1024) throw Error('请使用 4 MB 以内的报文或压缩包')
  const buffer = await file.arrayBuffer()
  const bytes = new Uint8Array(buffer)
  let binary = ''
  for (const value of bytes) binary += String.fromCharCode(value)
  return btoa(binary)
}
