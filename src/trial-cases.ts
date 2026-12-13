import type { TrialRef } from './trial'
export type CaseSummary = {
  total: number
  pending: number
  changed: number
  repeat: number
  sets: number
  latest: string
  number: number
  proof: string
}
export type Change = {
  structure: boolean
  priorDay: string
  day: string
  added: string[]
  removed: string[]
  edited: string[]
  inputs: string[]
  extra: string[]
  supplemented: boolean
}
type Review = {
  id: string
  actor: string
  owner: string
  category: string
  created: number
  decision: string
  basis: string
  note: string
  changes: Change
  number: number
  trial: string
  origin: string
  ticket: string
}
type Card = {
  ticket: string
  topic: string
  status: string
  owner: string
  category: string
  version: number
  origin: string
  first: number
  last: number
  lastTrial: string
  state: string
  amount: number
  positions: string[]
  review: Review | null
  token: string
  canRepeat: boolean
}
export type Board = { items: Card[]; summary: CaseSummary; latest: TrialRef }
export type Check = {
  card: Card
  latest: TrialRef
  candidate: TrialRef
  trace: {
    id: string
    number: number
    amount: number
    state: string
    positions: string[]
    actor: string
    created: number
  }[]
  changes: Change
  history: Review[]
  choices: string[]
  reasons: string[]
  token: string
}
export const blocked = (summary?: CaseSummary, h?: TrialRef) =>
  summary?.pending
    ? '本组仍有 ' + summary.pending + ' 项验算问题，请核对复测或变更依据。'
    : summary && h?.demo
      ? '请使用独立业务样例复测，合成演练不能作为本组的最终结论。'
      : ''
