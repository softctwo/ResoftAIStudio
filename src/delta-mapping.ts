export type Link = { topic: string; target: string }
export type Binding = {
  version: number
  scene: string
  links: Link[]
  against: number
  stamp: string
  basis: string
}
export type Topic = { id: string; kind: string; left: string; right: string; count: number }
export type Target = { id: string; field: string; label: string; line: number; key: boolean }
export type Scene = {
  id: string
  table: string
  label: string
  name: string
  hits: number
  precise: number
  size: number
  omitted: number
  duplicate: number
  possible: number
}
export type Match = { target: string; reason: string; manual: boolean; scenes: number }
export type Options = {
  versions: { version: number; created: number; name: string; note: string }[]
  version?: number
  latest: number
  topics: Topic[]
  scenes: Scene[]
  scene?: string
  incompatible?: string
  targets: Target[]
  fit: Record<string, Match>
  limit: number
}

type Definition = Target & {
  formula?: string
  constraints?: string
  dataType: string
  required: boolean
  domain: string
  table: string
  tableName: string
  row: number
  source: string
  system: string
  rule: string
  constant: string
  relatedSystem: string
  related: string
  join: string[]
  dictionary: string
  codeCount: number
  codes: string[][]
  sourceName: string
  sourceType: string
  memo: string
  originalSheet: string
  originalRow: string
  fingerprint: string
}
type Decision = {
  action: string
  ack: boolean
  note: string
  quotes: { index: number; text: string }[]
  risks: string[]
  differences: string[]
}
type Reply = {
  id: string
  version: number
  title: string
  owner: string
  actor: string
  note: string
  changed: { name: string; new: string }[]
}
type Meeting = {
  id: string
  title: string
  day: string
  actor: string
  owner: string
  version: number
  revision: number
  digest: string
  decision: string
  topics: Record<string, string>
}
export type Evidence = {
  column: Topic
  mapping: Definition
  match: string
  manual: boolean
  pending: boolean
  decision?: Decision
  reply?: Reply
  differences: string[]
  changed: { field: string; old: string; new: string }[]
  checks: { team: string; step: string }[]
}
export type Trace = {
  config: Pick<Binding, 'version' | 'scene' | 'links' | 'against'>
  digest: string
  name: string
  scene: string
  sceneRow: number
  owner: string
  predicate: string
  meeting?: Meeting
  items: Evidence[]
  matched: number
  changed: number
  ready: boolean
  reason: string
  warnings: number
  reasonCount: number
  againstDigest: string
  stamp: string
  basis?: string
  token?: string
}
export const changedLabels: Record<string, string> = {
  table: '目标表',
  field: '目标字段',
  label: '中文名',
  dataType: '类型',
  domain: '值域',
  key: '主键',
  required: '必填',
  source: '来源',
  formula: '字段组成',
  constraints: '来源约束',
  system: '源系统',
  filter: '过滤条件',
  rule: '加工规则',
  constant: '常量或默认',
  dictionary: '代码表',
  codeCount: '代码数量',
  related: '关联或备选',
  relatedSystem: '关联表系统',
  join: '关联条件',
  sourceName: '源业务名',
  sourceType: '源类型',
}
export const contexts: Record<string, string> = {
  grain: '粒度',
  period: '时点',
  scope: '范围',
  exceptions: '例外',
  acceptance: '验收',
}
export const status = (i: Evidence) =>
  i.pending || i.decision?.action === '待追问'
    ? '待追问'
    : !i.decision?.ack || !i.decision?.quotes.length
      ? '待补引文'
      : i.decision.differences.length
        ? '与访谈有变化'
        : '引文与定义一致'
export function suggest(menu: Options) {
  const links: Record<string, string> = {}
  // Leave aliases, shared names and all row identifiers unselected until explicitly reviewed.
  for (const t of menu.topics) {
    const m = menu.fit[t.id]
    if (!t.count || !m?.target || m.manual || m.scenes !== 1 || Object.values(links).includes(m.target))
      continue
    links[t.id] = m.target
    if (Object.keys(links).length >= menu.limit) break
  }
  return links
}
export function tasks(t: Trace) {
  const seen = new Set<string>()
  for (const item of t.items) for (const check of item.checks) seen.add(check.team + '核查 · ' + check.step)
  return Array.from(seen)
}
