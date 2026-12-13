import type { CheckRule, Hit } from './quality'

export type Group = {
  code: string
  version: number
  status: string
  rule: string
  cause: string
  field: string
  unit: string
  ticket: string
  level: string
  current: number
  initial: number
  sequence: number
  owner: string
  due: string
  unknown: number
  reopened: number
}
export type Board = {
  board: { dimension: string; run: string; creator: string; created: number } | null
  latest: string
  revision: number
  next: number
  allowed: string[]
  suggested: string
  chain: boolean
  causes: string[]
  phases: string[]
  today: string
  rows: Group[]
  counts: Record<string, number>
}

export type Proposal = {
  run: string
  revision: number
  dimension: string
  counts: Record<string, number>
  digest: string
  rows: (Pick<Group, 'code' | 'unit' | 'rule' | 'unknown' | 'level' | 'field'> & {
    action: string
    count: number
    prior: number
    first: number
    added: number
    recurrence: number
  })[]
  issues: number
  units: number
}

type Order = Group & {
  analysis: string
  measure: string
  reference: string
  submitted: string
  sender?: string
  packet?: string
  fileSha?: string
  reviewer: string
  verified: string
  signed: string
}
export type Counsel = {
  mode: string
  steps: { title: string; instruction: string }[]
  similar: {
    cause: string
    name: string
    rule: string
    measure: string
    reference: string
    ticket: string
    run: string
  }[]
}
export type Dispatch = {
  item: Order
  rule: CheckRule
  advice: Counsel
  clause?: { ref: string; article: string; text: string; line: number } | null
  scope: string
  dimension: string
  proof: {
    run: string
    revision: number
    initial: number
    added: number
    rounds: number
    total: number
    live: number
    latest: number
    counts: Record<string, number>
    blocks: string[]
    examples: {
      original: number
      round: number
      current: number | null
      reason: string
      condition?: string
      moved: boolean
    }[]
    eligible: boolean
    digest: string
  }
  history: {
    actor: string
    version: number
    round: number
    event: string
    at: number
    item: Order
    note: string
  }[]
}
export type Subset = {
  total: number
  run: string
  revision: number
  page: number
  size: number
  items: (Omit<Hit, 'id' | 'prior' | 'rule'> & { hit: number })[]
}
export const unitName = (field: string, value: string) =>
  field ? (value ? (value.trim() === value ? value : '「' + value + '」') : '未填' + field) : '全辖'
export const overdue = (g: Group, today: string) => !!g.due && g.due < today && g.status !== '已核验'
export const assignable = (t: Group) => t.status === '待分派' || t.status === '整改中'
export const tone = (t: Group) =>
  'qa-tag ' +
  (t.status === '已核验' ? 'ok' : t.status === '待复测' ? 'ready' : t.status === '待分派' ? 'watch' : '')
export const versions = (groups: Group[]) => Object.fromEntries(groups.map((t) => [t.code, t.version]))
