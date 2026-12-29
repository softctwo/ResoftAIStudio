import { requireLogin } from './Access'
import { saveBlob } from './domain'
import type { Form, DataKind, Listing, Item } from './dossier'

export type Section = {
  heading: string
  note: string
  labels?: string[]
  rows?: string[][]
  widths?: number[]
}
export type Book = {
  code: string
  no: string
  title: string
  header: string
  subtitle: string
  style: string
  sections: Section[]
}
export type Picked = { code: string; title: string; note: string; share: boolean; outward: string }
export type Profile = {
  publisher: string
  edition: string
  alias: string
  day: string
  style: string
  volumes: Picked[]
}
export type Compiled = { config: Profile; internal: Book[]; client: Book[] }
export type Option = {
  code: string
  name: string
  kinds: DataKind[]
  advice: string
  amount: number
  attention: number
}
export type Writing = { day: string; styles: Record<string, string>; documents: Option[] }
export type Recommendation = { mode: string; priority: string; items: Option[] }
export type Scratch = { version: number; updated: number; form: (Form & { folio: Profile }) | null }

export function available(o: Option, items: Item[], data: Listing) {
  if (o.code === 'issue' && !data.counts.total) return []
  return o.kinds.length ? items.filter((x) => o.kinds.includes(x.kind)) : items
}
export const volume = (code: string): Picked => ({ code, title: '', note: '', outward: '', share: false })
export function resetShares(config?: Profile) {
  return config ? { ...config, volumes: config.volumes.map((v) => ({ ...v, share: false })) } : undefined
}
export function keepVolumes(data: Listing, selected: string[], config: Profile): Profile
export function keepVolumes(data: Listing, selected: string[], config?: Profile): Profile | undefined
export function keepVolumes(data: Listing, selected: string[], config?: Profile) {
  if (!config) return config
  const included = data.items.filter((x) => selected.includes(x.key))
  return {
    ...config,
    volumes: config.volumes.filter((v) => {
      const option = data.writing.documents.find((o) => o.code === v.code)
      return option && available(option, included, data).length
    }),
  }
}
export function build(data: Listing, form: Form) {
  const selected = data.items.filter((x) => form.selected.includes(x.key))
  const volumes = data.writing.documents
    .filter((o) => available(o, selected, data).length)
    .map((o) => volume(o.code))
  const folio = form.folio || {
    publisher: '',
    edition: 'V1.0',
    style: 'blue',
    alias: '',
    day: data.writing.day,
    volumes,
  }
  return { ...form, folio, title: form.title || form.stage + ' · ' + data.writing.day }
}
export async function getOffice(
  project: string,
  actor: string,
  op: 'volumeExcel' | 'draftZip',
  data: object,
) {
  const res = await fetch('/api/dossiers', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ op, project, actor, ...data }),
  })
  if (res.status === 401) requireLogin()
  if (!res.ok) throw Error((await res.json()).error || '导出文档失败')
  const filename = res.headers
    .get('Content-Disposition')
    ?.match(/filename="([A-Za-z0-9.-]+\.(?:zip|xlsx))"/)?.[1]
  if (!res.headers.get('Content-Type')?.includes(op === 'draftZip' ? 'zip' : 'sheet'))
    throw Error('未收到有效的文档')
  saveBlob(
    await res.blob(),
    filename || (op === 'draftZip' ? 'RegPilot-Proof.zip' : 'RegPilot-Document-Plan.xlsx'),
  )
}
