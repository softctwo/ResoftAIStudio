export type Piece = {
  cause: string
  value: string
  owner: string
  receipt: string
  note: string
  anchor: string
}
export type Allocations = Record<string, Piece[]>
export type Segment = {
  id: string
  label: string
  leg: string
  ref: string
  anchor: string
  choices: string[]
  hint: string
  ready: boolean
  offset: boolean
  stale: boolean
  issues: string[]
  target: string | null
  allocated: string | null
  remaining: string | null
}
export type Summary = {
  currency: string
  counts: { money: number; segments: number; other: number; ready: number }
  amounts: Record<'net' | 'gross' | 'open' | 'openAbs' | 'gap' | 'explained', string | null>
  causes: { name: string; net: string | null; gross: string | null; count: number; other: number }[]
}
export type Coverage = {
  items: Segment[]
  groups: Summary[]
  orphaned: string[]
  unused: string[]
  ready: number
  count: number
  remaining: number
  offset: number
  lines: number
  complete: boolean
}
export type Import = { changed: string[]; allocations: Allocations }
