export type Prior = {
  id: string
  kind: 'brief' | 'meeting'
  version: number
  revision: number
  date: string
  table: string
  state: string
  total?: number
  resolved?: number
}
export type Scene = {
  id: string
  line: number
  target: string
  table: string
  name: string
  theme: string
  scene: string
  owner: string
  total: number
  prior: Prior | null
  records: number
  state: string
  error: string
  defects: number
  gaps: number
  unknown: number
  shared: number
  contrasts: number
  manual: number
  urgent: number
}
export const consultAll = '加工待补且有参照'
export const consultState = (label: string) => '参照 · ' + label
export type Topic = {
  consult?: {
    pending: number
    examples: number
    variants: number
    states: Record<string, number>
    byScene: Record<string, string>
  }
  id: string
  name: string
  field: string
  scenes: string[]
  gaps: string[]
  count: number
  role: string
  first: boolean
  distinct: boolean
  flags: string[]
  question: string
}
export type Data = {
  version: number
  stamp: string
  scenes: Scene[]
  topics: Topic[]
  stats: {
    consult: { blank: number; pending: number; topics: number; states: Record<string, number> }
    scenes: number
    tables: number
    fields: number
    topics: number
    shared: number
    joint: number
    contrasts: number
    available: number
    skipped: number
    defects: number
    gaps: number
    unknown: number
    manual: number
    urgent: number
    invalid: number
    different: Record<string, number>
  }
  lead?: { flag: string; mode: string; question: string; count: number }
  limits: { fields: number; scenes: number }
  issues: { sheet: string; rowNo: number; message: string; suggestion: string }[]
}
export type Entry = {
  exampleId?: string
  consult?: { state: string; variants: number; examples: string[]; question: string }
  scene: string
  id: string
  line: number
  mapping: number
  field: string
  name: string
  dtype: string
  key: string
  required: string
  domain: string
  source: string[]
  rule: string
  defaulted: boolean
  domainRef: string
  link: string[]
  flags: string[]
  defect: string
  config: number
}
export type Peers = { section: string; items: Entry[]; total: number; offset: number }
export type Plan = {
  owner: string
  day: string
  entries: { id: string; title: string; questions: number; defects: number; hints: number }[]
  total: number
  defects: number
  token: string
  roles: Record<string, number>
}
export type Saved = { items: { scene: string; id: string; title: string; total: number }[]; total: number }
export const fmt = (n: number) => n.toLocaleString('zh-CN')
export const topicFlags = [
  '目标定义不同',
  '来源不同',
  '加工配置不同',
  '物理名相同但含义待核',
  '先核定物理名',
  '业务键',
  '台账与调整',
  '金额与精度',
  '来源未明确',
  '源系统待核',
  '源类型待核',
  '加工逻辑待核',
  '目标定义待补',
  '条件必填',
  '时点',
  '值域',
]
export function focusRow(s: Scene) {
  return s.name || s.table || s.target
}
