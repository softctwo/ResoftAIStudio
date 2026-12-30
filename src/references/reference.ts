import { api, saveBlob } from '../domain'
import { requireLogin } from '../Access'
import { Database, BookMarked, Landmark } from 'lucide-react'
export const categories = {
  dictionary: {
    name: '系统数据字典',
    short: '系统字典',
    icon: Database,
    caption: '厂商与系统、物理字段、业务关系',
  },
  regulation: {
    name: '监管制度发文',
    short: '制度发文',
    icon: Landmark,
    caption: '监管原文、填报说明、采集规范',
  },
  product: {
    name: '中软融鑫产品手册',
    short: '产品手册',
    icon: BookMarked,
    caption: '产品、操作、部署与技术支持',
  },
}
export type Kind = keyof typeof categories
export const kinds = Object.keys(categories) as Kind[]
export const props: Record<string, string> = {
  vendor: '厂商',
  system: '系统',
  institution: '金融机构',
  agency: '监管机构',
  issuer: '发文单位',
  region: '辖区',
  regime: '报送制度',
  product: '产品线',
  module: '模块',
  release: '版本或文号',
  role: '文档类型',
}
export const facets = {
  dictionary: ['vendor', 'system', 'institution', 'role', 'release'],
  regulation: ['agency', 'regime', 'issuer', 'region', 'role', 'release'],
  product: ['product', 'module', 'role', 'release'],
}
export type Metadata = {
  title: string
  kind: Kind
  role: string
  release: string
  first: string
  last: string
  topics: string[]
  vendor?: string
  system?: string
  institution?: string
  agency?: string
  issuer?: string
  regime?: string
  region?: string
  product?: string
  module?: string
}
export type DocumentInfo = {
  id: string
  series: string
  kind: Kind
  space: 'company' | 'project'
  state: '草稿' | '已发布' | '已撤回'
  version: number
  revision: number
  actor: string
  previous: string
  reviewer: string
  created: number
  published: number
  filename: string
  bytes: number
  sha: string
  stamp: string
  title: string
  meta: Metadata
  demo: boolean
  local: boolean
  current: boolean
  validity: string
  summary: {
    nodes: number
    units: number
    characters: number
    engine: string
    notes: string[]
    terms: number
    tables: number
    fields: number
    relations: number
  }
}
export type Catalog = {
  docs: DocumentInfo[]
  agencies: string[]
  collections: Record<Kind, { name: string; roles: string[] }>
  runtime: { ready: boolean; version: string }
  asof: string
}
export type TreeNode = { title: string; depth: number; start: number; end: number }
export type Page = {
  doc: string
  n: number
  title: string
  label: string
  method: string
  sha: string
  text: string
}
export type Detail = {
  doc: DocumentInfo
  pages: Omit<Page, 'text' | 'sha' | 'doc'>[]
  tree: TreeNode[]
  history: { actor: string; event: string; created: number; note: string }[]
  versions: DocumentInfo[]
  review: boolean
  discard: boolean
  hits?: { kind: string; snippet: string; hard: boolean }[]
}
export type Anchor = { n: number; line: number; source: number; sheet: string }
export type DataTable = {
  code: string
  label: string
  body: string
  count: number
  hits: number
  anchor: Anchor
}
export type Field = {
  tbl: string
  code: string
  label: string
  datatype: string
  comment: string
  definition: string
  domain: string
  pk: string
  nullable: string
  anchor: Anchor
}
export type Relation = {
  src: string
  dst: string
  pairs: [string, string][]
  meaning: string
  shape: string
  seq: number
  anchor: Anchor
}
export type Dictionary = {
  table?: DataTable
  tables: DataTable[]
  fields: Field[]
  relations: Relation[]
  labels: Record<string, string>
  total: number
  hits: number
}
export type Evidence = {
  doc: string
  n: number
  line: number
  offset: number
  label: string
  title: string
  via: string
  kind: Kind
  space: string
  release: string
  chapter: string
  method: string
  sha: string
  fileSha: string
  quote: string
  ref: string
}
export type SearchResult = {
  paths: {
    doc: string
    steps: {
      left: string
      right: string
      shape: string
      condition: string
      n: number
      line: number
      sha: string
      sheet: string
      source: number
    }[]
  }[]
  items: Evidence[]
  phases: { tool: string; note: string }[]
  agent: { model: string; used: boolean }
  topics: string[]
  flags: string[]
  examined: number
  answer: boolean
  scope: string
}
export type Topic = {
  key: string
  label: string
  subjects: string[]
  kinds: Kind[]
  documents: number
  hits: number
}
export type Topics = { items: Topic[]; total: number; examined: number }
export type Article = {
  label: string
  docs: number
  references: { doc: string; n: number; title: string; kind: Kind; release: string; subject: string }[]
  items: Evidence[]
  total: number
  alerts: string[]
  related: Topic[]
}
export type Comparison = {
  before: string
  after: string
  counts: Record<string, number>
  items: {
    kind: string
    key: string
    before?: number
    after?: number
    action: string
    old: string
    new: string
  }[]
  structured: boolean
  total: number
}
export type Filter = {
  kind: Kind | ''
  space: string
  facets: Record<string, string>
  asof: string
  demo: boolean
  doc?: string
}
export type Request = <T>(op: string, values?: object) => Promise<T>
export type Reader = { id: string; n?: number; line?: number; sha?: string }
export type Context = {
  request: Request
  project: string
  actor: string
  model: boolean
  catalog: Catalog
  filter: Filter
  read: (item: Reader) => void
  download: (op: string, body?: object) => Promise<void>
  tip: string
  toast: (s: string) => void
  updated: () => void
  ask: (q: string) => void
  term: (label: string) => void
}
export const client =
  (project: string, actor: string): Request =>
  (op, values = {}) =>
    api('references', { ...values, project, actor, op })
export async function binary(project: string, actor: string, op: string, body: object = {}) {
  const r = await fetch('/api/references', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...body, op, project, actor }),
  })
  if (r.status === 401) requireLogin()
  if (!r.ok || r.headers.get('content-type')?.includes('json'))
    throw Error((await r.json()).error || '无法读取原件')
  return {
    blob: await r.blob(),
    name: r.headers.get('content-disposition')?.match(/filename="([^"]+)"/)?.[1] || 'RegPilot-Reference',
  }
}
export function delivery(project: string, actor: string) {
  return async (op: string, body: object = {}) => {
    const r = await binary(project, actor, op, body)
    saveBlob(r.blob, r.name)
  }
}
export function bytes(buffer: ArrayBuffer) {
  const a = new Uint8Array(buffer)
  let raw = ''
  for (let i = 0; i < a.length; i += 16384) raw += String.fromCharCode(...a.subarray(i, i + 16384))
  return btoa(raw)
}
export function identity(m: Metadata) {
  return (
    m.kind === 'dictionary'
      ? [m.vendor, m.system, m.institution]
      : m.kind === 'regulation'
        ? [m.issuer || m.agency, m.regime, m.region]
        : [m.product, m.module]
  )
    .filter(Boolean)
    .join(' · ')
}
export const period = (m: Metadata) =>
  m.first || m.last ? (m.first || '起始未注明') + ' 至 ' + (m.last || '结束未注明') : '适用日期未登记'
export const at = (d: DocumentInfo, key: string) => String(d.meta[key as keyof Metadata] || '')
export const num = (v: number) => v.toLocaleString('zh-CN')
export const local = (d: DocumentInfo) =>
  d.demo ? '合成演练' : d.space === 'company' ? '公司共享' : '本项目'
export const refLabel = (v: Evidence) =>
  '《' + v.title + '》' + v.release + ' · ' + v.label + ' · 单元内第 ' + v.line + ' 行 · SHA-256 ' + v.fileSha
export function link(v: Evidence): Reader {
  return { id: v.doc, n: v.n, line: v.line, sha: v.sha }
}
