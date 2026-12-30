import { blankSource, type Source, type Side, type Pair, type Batch } from './batch'
export type Layout = {
  kind: 'area' | 'pins'
  area?: string
  rowCode?: string
  rowName?: string
  colCode?: number | string
  colName?: number | string
  pins?: string
}
export type Markers = Record<string, { cell: string; value: string; multiple: boolean }>
type Snapshot = {
  outside: string[]
  count: number
  empty: number
  invalid: number
  markers: Markers
  sha: string
  titles: string
  scope: string
}
type Summary = {
  matched: number
  moved: number
  leftOnly: number
  rightOnly: number
  renamed: number
  untitled: number
  needsNote: boolean
}
type Definitions = {
  report: string
  org: string
  currency: string
  layouts: Record<Side, Layout>
}
export type Grid = Definitions & {
  stamp: string
  note: string
  sources: Record<Side, Snapshot>
  summary: Summary
}
export type GridPlan = Definitions & {
  name: string
  date: string
  scheme: string
  units: Pair
  tolerance: string
  filing?: import('./batch').Filing
  origin?: string
  replaces?: string
} & Record<Side, Source>
export type Inspection = {
  id: string
  sheet: string
  sha: string
  height: number
  width: number
  merges: number
  start: number
  col: number
  markers: Markers
  options: { layout: Layout; anchor: string }[]
  rows: string[][]
}
type Point = { addr: string; label: string; raw: string; valid: boolean }
export type Preflight = Pick<Grid, 'stamp' | 'summary' | 'sources'> & {
  sample: ({ row: string; col: string; status: string } & Record<Side, Point | null>)[]
  demo: boolean
}
export const gridPlan = (parent?: Batch, copy?: Batch): GridPlan => {
  const cfg = (parent || copy)?.config
  const grid = cfg?.grid
  return {
    name: cfg?.name || '',
    date: parent?.date || '',
    scheme: cfg?.scheme || '历史报送',
    org: grid?.org || '',
    report: grid?.report || '',
    currency: grid?.currency || '',
    units: { left: cfg?.units.left || '', right: cfg?.units.right || '' },
    tolerance: cfg?.groupTolerance || '0',
    filing: cfg?.filing || '原报',
    origin: cfg?.origin,
    replaces: cfg?.replaces,
    layouts: grid?.layouts || { left: { kind: 'area' }, right: { kind: 'area' } },
    left: blankSource(),
    right: parent?.config.right || blankSource(),
  }
}
export const letters = (num: number) => {
  let s = ''
  while (num > 0) {
    num--
    s = String.fromCharCode(65 + (num % 26)) + s
    num = Math.floor(num / 26)
  }
  return s
}
export const position = (name: string) => {
  const m = /^([A-Z]{1,3})([1-9][0-9]{0,4})$/.exec(name.trim().toUpperCase().replace(/\$/g, ''))
  return m
    ? { r: Number(m[2]), c: [...m[1]].reduce((n, ch) => 26 * n + ch.charCodeAt(0) - 64, 0) }
    : undefined
}
export const coord = (r: number, c: number) => letters(c) + r
export const description = (layout: Layout) => {
  if (layout.kind === 'pins')
    return '逐格定位 · ' + (layout.pins?.trim().split('\n').filter(Boolean).length || 0) + ' 个指标'
  if (!layout.area) return '请选择或填写金额区'
  return (
    layout.area + ' · 行码 ' + (layout.rowCode || '—') + ' 列 · 列码第 ' + (layout.colCode || '—') + ' 行'
  )
}
export const names: Record<string, string> = {
  report: '报表号',
  org: '机构号',
  date: '报送日期',
  currency: '币种',
  unit: '单位',
}
export const units = ['元', '分', '千元', '万元', '亿元']
