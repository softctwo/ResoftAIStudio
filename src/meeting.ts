import { api, saveBlob } from './domain'
import { requireLogin } from './Access'

export type Source = { asset?: string; table?: string; system?: string; columns?: string[][] }
export type Tab = { table: string; label: string; domain: string; sceneName: string; fields: string[][] }
export type Inputs = {
  version: number
  day: string
  owner: string
  title: string
  participants: string
  text: string
  source: Source
  related?: Source[]
  scene: string
  table?: Tab
}
export type Topic = { id: string; label: string; question: string }
export type Outcome = '采用' | '保留原值' | '待追问'
export type Choice = {
  id: string
  action: Outcome
  refs: number[]
  field: string
  backup?: string
  rule: string
  value: string
  codes: string
  note: string
  ack: boolean
}
export type JoinEvidence = {
  origin: { table: string; system: string; id: string; version: number }
  size: number
  line: number
  refs: number[]
  left: string
  right: string
  errors: string[]
  risk: string[]
}
export type Plan = {
  boundary?: import('./boundary').Evidence
  joins?: { table: string; ack: boolean }[]
  topics: Record<string, string>
  predicate: string
  allRows: boolean
  picks: Choice[]
}
export type Field = {
  name: string
  field: string
  id: string
  type: string
  key: string
  required: string
  domain: string
  prior: string[]
  position: number
  suggestion: {
    lines: number[]
    flags: string[]
    alerts: string[]
    questions: string[]
    choices: string[]
    rule: string
    origin: string
    backup?: string
    risk: string
    constant: string
    quotes: { prompt?: number; line: number; fields: string[]; rule: string; flags: string[] }[]
  }
}
export type Analysis = {
  stamp: string
  source: Inputs
  target: { table: string; label: string; scene: string; predicate: string }
  scene: string
  joins?: JoinEvidence[]
  columns: {
    table?: string
    physical?: string
    field: string
    name: string
    type: string
    nullable: string
    key: string
  }[]
  origin: { system?: string; table?: string; version?: number; id?: string }
  lines: string[]
  fields: Field[]
  topics: Record<string, { line: number; value: string }>
  risk: string[]
  predicate: string
  unmatched: number[]
}
export type Session = { series: string; revision: number; analysis: Analysis; plan: Plan }
export type Impact = {
  trialCases?: import('./trial-cases').CaseSummary
  boundary?: import('./boundary').Inspection
  trial?: import('./trial').TrialRef
  joins?: (JoinEvidence & { fields: string[]; anchors: string[] })[]
  summary: {
    fields: number
    adopted: number
    kept: number
    pending: number
    newSources: number
    warnings: number
    cells: number
    ready: boolean
    before: number
    after: number
  }
  proof: string
  version: number
  risk: string[]
  sql: string
  before: string
  predicate: string
  scene: string
  issues: { rowNo: number; severity: string; sheet: string; message: string; suggestion: string }[]
  decisions: {
    field: string
    name: string
    action: Outcome
    line: number
    note: string
    risks: string[]
    refs: number[]
    before: string[]
    after: string[]
  }[]
}
export type Revision = {
  id: string
  series: string
  revision: number
  created: number
  actor: string
  own: boolean
  state: string
  note: string
  title: string
  owner: string
  day: string
  scene: string
  tab: string
  base: number
  version: number | null
  fields: number
  pending: number
  digest: string
}
export type RecordDetail = {
  sourceBrief?: {
    id: string
    revision: number
    digest: string
    batch?: string
    note?: string
    binding?: {
      system: string
      table: string
      version: number
      digest: string
      matched: number
      total: number
      before: number
      after: number
    }
  }
  latestBridge?: {
    before: number
    after: number
    actor: string
    kept: number
    prior: number
    revision: number
    scope: string
    note: string
    checks: string[]
    shifts: number
  }

  trial?: import('./trial').TrialRef
  record: Revision
  history: Revision[]
  analysis: Analysis
  plan: Plan
  impact?: Impact
}
export type Archive = { items: Revision[]; total: number; reviews: number; pending: number }
export type Index = Archive & {
  version: number
  day: string
  team: boolean
  scenes: { id: string; name: string; target: string; count: number; predicate: string }[]
  assets: { id: string; system: string; version: number }[]
  topics: Topic[]
  operations: string[]
  hint: string
}
export type Action = (job: () => Promise<void>) => void
export type Call = <T>(op: string, args?: object) => Promise<T>
export const service =
  (project: string, actor: string): Call =>
  (op, args = {}) =>
    api('meetings', { ...args, actor, project, op })
export const newTable = (): Tab => ({ table: '', label: '', domain: '', sceneName: '', fields: [] })
export const blank = (s: Index): Inputs => ({
  day: s.day,
  version: s.version,
  title: '',
  owner: '',
  participants: '',
  scene: s.scenes[0]?.id || '',
  table: s.scenes.length ? undefined : newTable(),
  source: {},
  text: '',
})
export const freeRule = (rule: string) => ['常量', '置空', '当期日期'].includes(rule)
export const isReady = (d: Choice) =>
  d.action === '待追问'
    ? !!d.note.trim()
    : d.ack &&
      !!d.refs.length &&
      (d.rule !== '优先级' || !!d.backup || d.action === '保留原值') &&
      (d.action === '保留原值' || (!!d.rule && (freeRule(d.rule) || !!d.field)))
export const eligible = (f: Field, d: Choice, main?: string) =>
  !d.ack &&
  d.action === '采用' &&
  d.refs.length > 0 &&
  d.refs.length <= 4 &&
  !f.suggestion.flags.length &&
  !f.suggestion.alerts.length &&
  !f.prior.slice(0, 10).some(Boolean) &&
  d.field === f.suggestion.origin &&
  d.rule === f.suggestion.rule &&
  !d.value &&
  !d.backup &&
  (!d.field.includes('.') || d.field.split('.').slice(0, -1).join('.') === main) &&
  !d.codes &&
  !d.note &&
  d.refs.some((n) =>
    f.suggestion.quotes.some(
      (q) => q.line === n && q.rule === d.rule && (freeRule(d.rule) || q.fields.includes(d.field)),
    ),
  )
export const payload = (s: Session) => ({
  series: s.series,
  revision: s.revision,
  stamp: s.analysis.stamp,
  input: s.analysis.source,
  plan: s.plan,
})
export const points = (refs: number[]) => refs.map((n) => 'P' + n).join('、')
export const scope = (a: Analysis) =>
  [
    a.origin.system,
    a.origin.table,
    a.joins?.length ? a.joins.length + ' 张关联表' : '',
    a.origin.version ? '字典 V' + a.origin.version : a.origin.table ? '访谈提供' : '未定来源',
  ]
    .filter(Boolean)
    .join(' / ')
export const pickEvidence = (s: Session, k: number) => {
  const f = s.analysis.fields[k]
  const p = s.plan.picks[k]
  return p.action === '待追问'
    ? ''
    : p.action === '保留原值'
      ? f.prior.slice(1, 4).filter(Boolean).join(' · ')
      : [p.field, p.rule, p.backup, p.value].filter(Boolean).join(' · ')
}
export async function toFile(file: File, limit = 16) {
  if (file.size > limit * 1024 * 1024) throw Error('文件大小限制 ' + limit + ' MiB')
  const encoded = await new Promise<string>((ok, no) => {
    const reader = new FileReader()
    reader.onerror = () => no(Error('文件读取失败'))
    reader.onload = () => ok(String(reader.result).split(',')[1])
    reader.readAsDataURL(file)
  })
  return { name: file.name, encoded }
}
export async function exportRecord(
  project: string,
  op: 'template' | 'word' | 'excel' | 'questions',
  r?: Revision,
) {
  const res = await fetch('/api/meetings', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ op, project, id: r?.id }),
  })
  if (res.status === 401) requireLogin()
  if (!res.ok) throw Error((await res.json()).error || '无法导出访谈记录')
  const word = op === 'word'
  if (!res.headers.get('Content-Type')?.includes(word ? 'wordprocessingml' : 'spreadsheetml'))
    throw Error('未收到可读的 Office 文件')
  saveBlob(
    await res.blob(),
    r
      ? (op === 'questions' ? 'RegPilot-Questions-' : 'RegPilot-Interview-') +
          r.series.slice(0, 8) +
          '-R' +
          r.revision +
          (word ? '.docx' : '.xlsx')
      : '目标接口模板.xlsx',
  )
}

// Only keep prior decisions if their target, upstream schema, original
// passages and risk assessment have all survived a strictly additive edit.
export function continuePlan(prev: Session, next: Session) {
  const a = prev.analysis,
    b = next.analysis
  if (
    a.scene !== b.scene ||
    a.source.version !== b.source.version ||
    a.source.day !== b.source.day ||
    a.source.owner !== b.source.owner ||
    a.origin.id !== b.origin.id ||
    a.origin.table !== b.origin.table ||
    a.origin.system !== b.origin.system ||
    JSON.stringify(a.joins) !== JSON.stringify(b.joins) ||
    a.lines.some((l, i) => b.lines[i] !== l) ||
    JSON.stringify(a.columns.map((c) => [c.name, c.field, c.type, c.key, c.nullable])) !==
      JSON.stringify(b.columns.map((c) => [c.name, c.field, c.type, c.key, c.nullable]))
  )
    return next
  const plan = next.plan
  const prior = prev.plan
  for (const key of Object.keys(plan.topics)) {
    if (a.topics[key]?.value === b.topics[key]?.value && a.topics[key]?.line === b.topics[key]?.line)
      plan.topics[key] = prior.topics[key]
  }
  if (a.predicate === b.predicate) {
    plan.predicate = prior.predicate
    plan.allRows = prior.allRows
  }
  if (
    prior.predicate !== plan.predicate ||
    prior.allRows !== plan.allRows ||
    Object.keys(plan.topics).some((k) => plan.topics[k] !== prior.topics[k])
  )
    return next
  plan.picks = plan.picks.map((d, i) => {
    const old = a.fields[i],
      f = b.fields[i]
    const comparable = (v: Field) => [
      v.id,
      v.name,
      v.type,
      v.key,
      v.required,
      v.domain,
      v.prior,
      v.suggestion.lines,
      v.suggestion.flags,
      v.suggestion.alerts,
      v.suggestion.origin,
      v.suggestion.rule,
      v.suggestion.backup,
    ]
    return old && JSON.stringify(comparable(old)) === JSON.stringify(comparable(f))
      ? a.joins?.length
        ? { ...prior.picks[i], ack: false }
        : prior.picks[i]
      : d
  })
  return next
}
