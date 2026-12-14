import type { Material } from './batch'
import type { Design } from './extract'

export type Match = '同源一致' | '同源不符' | '仅核对附件'
export type Row = {
  scene: string
  version: number
  target: string
  date: string
  demo: boolean
  state: 'blocked' | 'matched'
  items: number
  projected: number
  status: Match
  groupCount: number
}
export type RecordInfo = { id: string; actor: string; created: number }
export type Item = Row & RecordInfo & { tickets: number }
export type Finding = {
  origin: string
  field: string
  reason: string
  count: number
  first: number
  differences: number
  linked: number
  ticket?: { id: string; status: string; owner: string; reused: boolean }
}
export type Summary = Row & {
  lanes?: { system: string; role: string; missing: string }[]
  name: string
  gap: string
  sourceMode: 'files' | 'views'
  local: {
    id: string
    actor: string
    at: number
    state: string
    count: number
    issues: number
    sha: string
    coverage?: boolean
    fileSha?: string
  } | null
  file: string
  keys: string[]
  issuer: { actor: string; created: number } | null
  exportDay: string
  metadata: Design['metadata']
  changed: boolean
}
export type Receipt = {
  coverage?: { selected: number; groups: number; outside: number; matched: number }[]
  verified: number
  sources: { file: string; sha: string; rows: number }[]
  workbook: string
  program: string
  pgVersion: string
  completed: string
  excluded: number
  postgresIssues: number
  referenceIssues: number
  findings: { checkItems: number; engineDifferences: number; sourcePositions: number; relatedKeys: number }
  hashes: Record<string, string>
}
export type Review = {
  summary: Summary
  receipt: Receipt
  groups: Finding[]
}
export type Detail = Review & RecordInfo & { digest: string; note: string; attachment: Material }
export type Registered = { existing: boolean; id: string }
export type Envelope = { existing: false; file: string; sha: string } | { existing: true; id: string }
export type Preview = Review & { existing: false; token: string }
export type Submission = { receipt: string; material: string; exportDay: string }
export const resultLabel = (r: Row) => (r.state === 'blocked' ? '异常拦截' : '双引擎通过')
export const pgVersion = (r: Receipt) => Number(r.pgVersion.slice(0, 2)) + '.' + Number(r.pgVersion.slice(2))
export const outcome = (r: Row) =>
  r.state === 'blocked'
    ? r.items.toLocaleString('zh-CN') + ' 项异常'
    : r.projected.toLocaleString('zh-CN') + ' 行'
export const guidance: Record<Match, string> = {
  同源一致: '来源摘要、字段绑定、报送日及版本均匹配，已与沙箱联调结果核对。',
  仅核对附件: '缺少可对照的同源联调记录。已核对工程版本、附件摘要和文件内容，执行来源仍需人工确认。',
  同源不符: '相同来源的沙箱联调结果与本次回执有差异。请核对执行环境、引擎和交接文件，暂缓交付。',
}
