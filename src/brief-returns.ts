import type { Answer } from './briefing'
export type Incoming = { name: string; encoded: string }
export type Config = {
  index: number
  sha: string
  size: number
  ready?: number
  pauses?: {
    code: string
    reason: string
    title: string
    base: number
    revision: number
    lines: { line: number; label: string }[]
  }[]
  separate?: boolean
  error?: string
  duplicate?: number
  dispatch?: string
  versions?: { code: string; base: number; revision: number }[]
  role?: string
  title?: string
  answers?: number
  total?: number
  revision?: number
  base?: number
}
export type Item = {
  id: string
  brief: string
  current: string
  slot: string
  title: string
  revision: number
  key: string
  subject: string
  status: string
  conflict: boolean
  sources: { file: number; line: number; label?: string }[]
}
export type Claim = Item & { prior?: Answer; incoming: Answer }
export type Group = { key: string; items: Claim[] }
export type Stat = {
  deferred?: number
  total: number
  valid: number
  failed: number
  copies: number
  replies: number
  questions: number
  merged: number
  fresh: number
  same: number
  conflicts: number
  changes: number
  options: number
}
export type Preview = { files: Config[]; stats: Stat; items: Claim[]; token: string }
export type Summary = {
  id: string
  created: number
  actor: string
  files: number
  failed: number
  applied: number
  changes: number
  disputed: number
  records: number
  digest: string
}
export type Receipt = {
  record: Summary
  detail: {
    deferNote?: string
    files: Config[]
    stats: Stat
    items: (Item & { accepted: boolean; reason: string })[]
    applied: { id: string; title: string; revision: number; count: number; digest: string }[]
    resolved: number
  }
}
export type History = { items: Summary[]; offset: number; more: boolean }
export function grouped(review?: Preview) {
  const map = new Map<string, Group>()
  for (const item of review?.items || []) {
    let group = map.get(item.slot)
    if (!group) {
      group = { key: item.slot, items: [] }
      map.set(item.slot, group)
    }
    group.items.push(item)
  }
  return Array.from(map.values())
}
export const sources = (r: Item) =>
  r.sources
    .map((v) => '文件 ' + v.file + ' 第 ' + v.line + ' 行' + (v.label ? ' · ' + v.label : ''))
    .join('、')
export const disputed = (r: Item) => r.status === '多方冲突' || r.status === '与存档不同'
