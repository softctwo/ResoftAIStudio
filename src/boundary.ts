export const channels = ['补访纪要', '需求变更单', '业务书面确认', '上游取数协议'] as const
export type Evidence = {
  channel: (typeof channels)[number]
  stamp: string
  reference: string
  reason: string
  confirmed: boolean
}
export type Example = {
  kind: '漏纳入' | '多纳入'
  day: string
  was: boolean
  now: boolean
  values: { field: string; value: string | null; other: boolean; decisive: boolean }[]
}
type Reference = {
  line: number
  label: string
  text: string
  state: string
  note: string
  expression?: string
  examples: Example[]
  classes?: number
  baselinePossible?: boolean
}
export type Inspection = {
  stamp: string
  raw: string
  full: boolean
  day: string
  table: string
  explicit: number
  records: Reference[]
  blocks: string[]
  alerts: string[]
  hints: string[]
  evidence: Partial<Evidence>
  required: boolean
  resolved: boolean
  cases: number
}
export const blocked = (r?: Inspection) =>
  !r || r.resolved ? '' : r.blocks[0] || '请返回业务口径，修正取数范围或补充变更依据。'
export const summary = (r: Inspection) =>
  r.blocks.length
    ? '条件待修正'
    : r.required
      ? r.resolved
        ? '已补充依据'
        : '取数范围待核实'
      : r.cases
        ? '原版范围有变'
        : r.explicit
          ? '纪要条件等价'
          : '请核实业务范围'
