import { boundChecks } from './rule-order'
import { api, saveBlob } from './domain'
import { requireLogin } from './Access'
import type { Material, Sample, Source } from './batch'

export type QualityKind = 'test' | 'compliance'
export type RulePin = { id: string; digest: string; day: string }
export type RuleRecord = RulePin & {
  title: string
  revision: number
  reference: string
  example?: 'blank'
  manual: string[]
  demo: boolean
  clauses: { id: string; ref: string; article: string; line: number; text: string }[]
}
export type RuleLaunch = { book: RuleRecord; plan: Plan }
export type TwinOrigin = {
  id: string
  sha: string
  revision: number
  run: string
  side: 'left' | 'right'
  file: string
  fileSha: string
  token: string
  fields: { source: string; target: string; roles: string[] }[]
}
export type TwinDraft = {
  preview: import('./QualityWire').WirePreview
  mirror: TwinOrigin
  book?: RuleRecord
  plan: Plan
}
export type SingleFile = {
  date: string
  method: import('./wire').WireSource['method']
  encoding: string
  record: string
  contract: string
}
export type SingleReport =
  | { rows: number; controls?: never }
  | import('./wire').XmlProfile
  | import('./fixed').Totals
export type SingleOriginal = { sha: string; encoding: string } & (
  | {
      method: 'fixed'
      unit: 'chars' | 'bytes'
      fields: { name: string; start: number; end: number; raw: string; pad: import('./fixed').Pad }[]
    }
  | {
      method: 'xml'
      start: number
      col: number
      end: number
      record: string
      namespaces: Record<string, string>
      fields: { name: string; line: number; col: number; path: string }[]
    }
)
export type WirePick = { run: string; side: 'left' | 'right' }
export type WireDetails = WirePick & {
  sha: string
  family: string
  revision: number
  name: string
  date: string
  scheme: string
  method: string
  contract: string
  rows: number
  columns: number
  record: string
  dayField: string
  amount: string
  unit: string
  keys: string[]
  omitted: string[]
}
export type Request = {
  wire?: WirePick
  govern?: boolean
  matrix?: boolean
  mart?: boolean
  question?: string
  id?: string
  source?: Material
  published?: RuleLaunch
}
export type QualityProps = {
  project: string
  actor: string
  model?: boolean
  kind: QualityKind
  focus?: Request
  showWire?: (id: string) => void
  investigate?: (origin: import('./deltas').Origin) => void
  showRulebook?: (id: string) => void
  visit: (id: string) => void
  open: (id: string) => void
  changed: () => void
  revision: number
}
export type CheckRule = {
  id: string
  field: string
  check: string
  arg: string
  level: string
  skipBlank: boolean
  message: string
}
export type GroupFilter = { field: string; codes: string[]; requireAll: boolean }
export type Roster = {
  basis: string
  fields: string[]
  entries: { codes: string[]; expected: number | string | null }[]
}
export type RosterState = 'ok' | 'absent' | 'short' | 'over'
export type RosterStats = {
  totals: Record<RosterState, number>
  counts: { rows: number; state: RosterState }[]
}
export type Perimeter = {
  roster?: Roster
  mode: 'strict' | 'select'
  field: string
  format: 'date' | 'date8'
  asOf: string
  groups: GroupFilter[]
}
export type PopulationStats = {
  roster?: RosterStats
  mode: Perimeter['mode']
  day: string
  total: number
  included: number
  outside: number
  invalid: number
  blocks: string[]
  reasons: { mask: number; reason: string; rows: number }[]
  groups: {
    field: string
    missing: string[]
    requireAll: boolean
    counts: { code: string; rows: number }[]
  }[]
  examples: Record<'outside' | 'invalid', { line: number; reason: string }[]>
}
export type Plan = {
  population?: Perimeter
  name: string
  scope: string
  kind: QualityKind
  keys: string[]
  rules: CheckRule[]
}
export type Suggestion = { label: string; keys: string[]; rules: CheckRule[]; warnings: string[] }
export type Example = { doc: Material; preview: Sample; plan: Plan }
export type CompositionAudit = {
  pairs: number
  affected: number
  checked: number
  changes: number
  rows: number
  counts: Record<string, number>
  targets: Record<string, { rule: string; changes: number; held: number }>
}
export type Config = {
  sweep?: { reason?: string; scene?: string; date?: string }
  mirror?: TwinOrigin
  single?: SingleFile
  wire?: WireDetails
  book?: RuleRecord
  source: Source
  headers: string[]
  plan: Plan
  name: string
  sha: string
  demo: boolean
}
export type Checked = {
  singleReport?: SingleReport
  returnToken?: string
  config: Config
  digest: string
  populationProof?: string
  population?: PopulationStats
}
export type Choice = { id: string; name: string; table?: string; total?: number; version?: number }
export type Choices = {
  books: { name: string; version: number }[]
  assets: { id: string; version: number; system: string }[]
  library: Choice[]
}
export type Run = {
  id: string
  family: string
  parent: string
  revision: number
  actor: string
  created: number
  completed: number
  state: string
  step: string
  processed: number
  sha: string
  name: string
  kind: QualityKind
  file: string
  demo: boolean
  issues: number
  rows: number
  rules: number
}
export type Count = { id: string; checked: number; skipped: number; failed: number }
export type ConditionStats = {
  id: string
  field: string
  condition: string
  triggered: number
  inactive: number
  exempt?: number
  exclusions?: number[]
  unknown: number
  holds: number
  examples: number[]
  pending: { line: number; reason: string }[]
}
export type Summary = {
  sweep?: CompositionAudit | { reason: string }
  singleReport?: SingleReport
  conditions?: ConditionStats[]
  population?: PopulationStats
  rows: number
  issues: number
  bad: number
  clean: number
  blockers: number
  unchecked: number
  evaluated: number
  coverage: {
    prior: number
    priorRows: number
    added: number
    removed: number
    unknown: number
    priorUnknown: number
    covered: boolean
    chain: boolean
    keyChain?: boolean
    conditional?: number
    skipped: number
  }
  counts: Count[]
  changes: Record<string, number>
}
export type Card = {
  id: string
  rule: string
  count: number
  prior: number
  version: number
  status: string
  title: string
  owner: string
  category: string
}
export type Governance = { run: string; total: number; pending: number }
export type Detail = Run & {
  scopeTicket?: string
  govern?: Governance | null
  config: Config
  summary: Summary | null
  tickets: Card[]
  latest: string
  series: Pick<Run, 'id' | 'revision' | 'created' | 'issues' | 'state'>[]
}
export type Hit = {
  id: number
  rule: string
  change: string
  actual: string
  reason: string
  identity: string
  line: number | null
  prior: number | null
}
export type Page = { items: Hit[]; size: number; page: number; total: number }
export type EvidenceSelection =
  | { hit: number }
  | { condition: string; line: number }
  | { composition: number }
export type Snapshot = {
  origin?: '联调输出' | '合并送测'
  decision?: {
    scope: string
    label: string
    failed: boolean | null
    target: string
    terms: Record<string, string>
  }
  original?: SingleOriginal
  wire?: WireDetails
  line: number
  identity: string
  values: Record<string, string>
}
export type Inspection = {
  held?: boolean
  condition?: string
  current: Snapshot | null
  previous: Snapshot | null
}
export const checks: Record<string, [string, string, string]> = {
  required: ['必填', '', '空字符串和只有空格的值均不通过'],
  unique: ['唯一', '', '每个值只出现一次，包括空值'],
  unique_with: ['组合唯一', '机构号|报送日', '检查字段与参数字段共同组成唯一键'],
  money: ['金额格式', '', '最多 16 位整数、2 位小数'],
  nonnegative: ['非负金额', '', '金额格式且大于或等于零'],
  decimal: ['数值精度', '18|2', '总位数与小数位，最多 38 位，不做舍入'],
  date: ['标准日期', '', '日期须为 YYYY-MM-DD'],
  date8: ['八位日期', '', '日期须为 YYYYMMDD'],
  enum: ['码值范围', 'CNY|USD', '允许的码值之间用竖线分隔'],
  is: ['固定值', 'CNY', '字段与固定值须完全匹配'],
  equal: ['字段相等', '字段名', '与参数列的文本值比较'],
  ...boundChecks,
  not_after: ['日期先后', '到期日', '检查日期不得晚于参数列，均须为 YYYY-MM-DD'],
  blank: ['禁填', '', '只允许空串。空格、0 与 NULL 字样都算有值'],
  blank_when: [
    '条件禁填',
    '状态=01|02&类型=A!核销=Y',
    '适用且未满足全部例外条件时，只允许空串。空格、0 与 NULL 字样都算有值',
  ],
  required_if: ['条件必填', '状态=逾期', '按原码精确匹配。触发列为空或有首尾空格时必须复核'],
  required_when: [
    '组合条件必填',
    '状态=01|02&类型=A!核销=Y',
    '同列任选其一，各列同时满足。符合全部例外条件时跳过',
  ],
  length: ['最大长度', '32', '按字符计数'],
  range: ['数值范围', '0|100', '包含上下限'],
  sum: ['金额合计', '本金|利息', '核对合计金额与各分项之和'],
}
export const canSkip = (check: string) =>
  !['blank', 'blank_when', 'required', 'unique', 'unique_with', 'required_if', 'required_when'].includes(
    check,
  )
export const working = (r: Pick<Run, 'state'>) => ['running', 'queued', 'stopping'].includes(r.state)
export const qa = <T>(project: string, op: string, data: object = {}) =>
  api<T>('quality', { ...data, op, project })
export async function downloadQa(
  project: string,
  op:
    | 'traceFile'
    | 'traceMovesFile'
    | 'rules'
    | 'download'
    | 'template'
    | 'rosterSample'
    | 'scopePack'
    | 'twinFile'
    | 'twinSampleFile',
  id?: string,
  matrix = false,
  evidence?:
    | (EvidenceSelection & { stamp: string; target?: string; comparison?: string })
    | { revision: number; token: string }
    | {
        peer: string
        token: string
        part: string
        rule: string
        result: string
        q: string
        stamp?: string
        limit?: number
      },
) {
  const res = await fetch(matrix ? '/api/cross' : '/api/quality', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      ...evidence,
      project,
      op: matrix && op === 'rules' ? 'plan' : op,
      id,
      confirmed: true,
    }),
  })
  if (!res.ok) {
    if (res.status === 401) requireLogin()
    throw Error((await res.json()).error || '下载失败')
  }
  const name = res.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1]
  saveBlob(await res.blob(), name || (op === 'download' ? 'quality.zip' : 'quality-rules.xlsx'))
}
