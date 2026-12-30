import { describe, type Layout, type Totals } from './fixed'
import {
  blankPair,
  blankSource,
  type Batch,
  type Pair,
  type Side,
  type Source,
  type Material,
  sourceFor,
} from './batch'
import { today } from './domain'

export const kinds = {
  key: '业务键',
  text: '原文',
  trim: '去首尾空白',
  upper: '英文大写',
  number: '数值',
  calendar: '日期',
  day: '报告日',
  money: '主金额',
  currency: '币种',
  omit: '不比较',
}
export type Kind = keyof typeof kinds
export const help: Record<Kind, string> = {
  key: '联合键逐列精确匹配。重复或缺失的键不配对。',
  text: '逐字符比较，保留前导零、空格及大小写。',
  trim: '仅忽略首尾空白，保留原文差别。',
  upper: '仅转换英文字母大小写，保留空白。',
  number: '按十进制比较，不换算单位。',
  calendar: '校验公历日期，按年月日比较。',
  day: '强制两侧每条记录符合批次报告日。',
  money: '仅选一项，按两侧单位换算到元。',
  currency: '币种不同或缺失时暂停计算主金额差。',
  omit: '必须列明排除依据。',
}
export type Column = Pair & { kind: Kind; required: boolean; note: string }
export type XmlSpec = {
  record: string
  day: string
  count: string
  inherit?: string[]
  owners?: Record<string, string>
  paths?: string[]
  namespaces?: Record<string, string>
}
export type XmlControl = { line: number; col: number; value: string }
export type XmlProfile = {
  inherited?: number
  projectedBytes?: number
  rows: number
  record: string
  columns: number
  controls: { day?: XmlControl; count?: XmlControl }
}
export type WireSource = Source & {
  method: 'plain' | 'table' | 'fixed' | 'xml'
  xml?: XmlSpec
  fixed?: Layout
  sep: string
  terminated: boolean
  names: string[]
  formatPack?: string
}
export type WirePlan = Record<Side, WireSource> & {
  name: string
  date: string
  scheme: string
  units: Pair
  columns: Column[]
  filing?: import('./batch').Filing
  origin?: string
  replaces?: string
}
export type WireConfig = { version: number; docs: Pair; headers: Record<Side, string[]>; columns: Column[] }
export type Peek = {
  source: WireSource
  headers: string[]
  sha: string
  sample: { line: number; values: string[] }[]
}
export type Reads = Record<Side, Peek>
export type Preview = {
  stamp: string
  demo: boolean
  same: boolean
  count: number
  fields: number
  omitted: number
  hasDay: boolean
  keys: { side: Side; keys: { line: number; key: string[] }[] }[]
}
export const categories = { diff: '取值差异', invalid: '无效字段', hold: '暂不换算', format: '规范后一致' }
export type Category = keyof typeof categories
export type Counts = Record<Category, number>
export type WireSummary = Counts & {
  fixed?: Partial<Record<Side, Totals>>
  xml?: Partial<Record<Side, XmlProfile>>
  paired: number
  unpaired: number
  columns: (Counts & { index: number; leftBad: number; rightBad: number })[]
}
export type Cell = Pair & {
  ll: number
  rl: number
  k: string
  key: string[]
  lv: string | null
  rv: string | null
  index: number
  category: Category
  reason: string
  delta: string | null
}
export const defaults = (d?: Material): WireSource => ({
  ...(d ? sourceFor(d) : blankSource()),
  method: d?.format === 'xml' ? 'xml' : 'table',
  sep: '|+|',
  terminated: false,
  names: [],
})
export function initial(run?: Batch): WirePlan {
  if (!run)
    return {
      name: '',
      date: today(),
      scheme: '历史报送',
      left: defaults(),
      right: defaults(),
      units: blankPair('元'),
      columns: [],
      filing: '原报',
    }
  const { name, date, scheme, left, right, units, wire, filing, origin, replaces } = run.config
  return {
    name,
    date,
    scheme,
    left: left as WireSource,
    right: right as WireSource,
    units,
    columns: wire!.columns,
    filing: filing || '原报',
    origin,
    replaces,
  }
}
export const spec = (s: WireSource) =>
  s.method === 'xml'
    ? 'XML · ' +
      (s.xml?.record || '未选择记录') +
      (s.xml?.day ? ' · 核对报告日' : '') +
      (s.xml?.count ? ' · 核对笔数' : '')
    : (s.names?.length ? '首笔第 ' : '表头第 ') +
      s.header +
      ' 行 · ' +
      (s.sheet
        ? '工作表'
        : s.method === 'fixed' && s.fixed
          ? describe(s.fixed)
          : s.method === 'table'
            ? '表格分隔 ' + (s.delimiter === '\t' ? 'Tab' : s.delimiter)
            : '原文分隔 ' + (s.sep === '\t' ? 'Tab' : s.sep) + (s.terminated ? ' · 有尾符' : ''))
const synonyms: Record<string, string[]> = {
  key: [
    '业务编号',
    '业务主键',
    '合同编号',
    '合同号',
    '借据号',
    '记录号',
    '贷款账号',
    '账号',
    'id',
    'recordid',
    'contractid',
    'contract',
    'accountid',
    'loanid',
    'acctno',
    'loanno',
    'accountno',
  ],
  org: [
    '机构号',
    '机构代码',
    '机构编码',
    '机构编号',
    '机构码',
    'org',
    'orgid',
    'orgno',
    'branch',
    'branchid',
    'orgcode',
  ],
  day: [
    '报告日',
    '数据日',
    '报送日',
    'asof',
    'bizdate',
    '报表日期',
    '报送日期',
    '数据日期',
    '业务日期',
    '统计日期',
    'asofdate',
    'reportdate',
    'reportingdate',
    'datadate',
    'statdate',
    'rptdate',
    'sjrq',
  ],
  currency: [
    '币种',
    '币种代码',
    '币种编码',
    '货币代码',
    '货币种类',
    'currency',
    'ccy',
    'currencycode',
    'currencytype',
    'ccycd',
    'ccycode',
    'bz',
  ],
  money: ['余额', '金额', '贷款余额', '本金余额', '报送余额', '期末余额', 'balance', 'amount', 'amt', 'bal'],
}
const norm = (s: string) => s.toLowerCase().replace(/[_\s-]/g, '')
const group = (h: string) => Object.keys(synonyms).find((k) => synonyms[k].includes(norm(h)))
export const mandatory = (k: Kind) => ['key', 'money', 'currency', 'day'].includes(k)
export function column(left: string, right: string, kind: Kind = 'text'): Column {
  return { left, right, kind, required: mandatory(kind), note: '' }
}
function unique(names: string[], match: (s: string) => boolean) {
  const candidates = names.filter(match)
  return candidates.length === 1 ? candidates[0] : ''
}
export function inferPairs({ left, right }: Reads): Column[] {
  const used = new Set<string>()
  const matches = new Map<string, string>()
  for (const f of left.headers)
    if (right.headers.includes(f)) {
      matches.set(f, f)
      used.add(f)
    }
  for (const by of [norm, group]) {
    for (const f of left.headers) {
      if (matches.has(f)) continue
      const k = by(f)
      if (!k || !unique(left.headers, (s) => by(s) === k)) continue
      const to = unique(right.headers, (s) => by(s) === k)
      if (to && !used.has(to)) {
        matches.set(f, to)
        used.add(to)
      }
    }
  }
  const roles = new Set<string>()
  const result = left.headers.map((f) => {
    const to = matches.get(f) || ''
    const g = group(f) || group(to)
    let kind: Kind = 'text'
    if (to && g && g !== 'org' && !roles.has(g)) {
      kind = g as Kind
      roles.add(g)
    }
    return column(f, to, kind)
  })
  return result.concat(right.headers.filter((x) => !used.has(x)).map((x) => column('', x)))
}
// Each input column has one owner. Reassignment swaps the displaced name and keeps orphan columns visible.
export function exchange(cols: Column[], i: number, s: Side, value: string) {
  const before = cols[i][s]
  if (before === value) return cols
  const other = cols.findIndex((r) => r[s] === value && value !== '')
  const updated = cols.map((r, n) =>
    i === n ? { ...r, [s]: value } : n === other ? { ...r, [s]: before } : r,
  )
  if (!value && before) updated.push(column(s === 'left' ? before : '', s === 'right' ? before : ''))
  return updated.filter((r) => r.left || r.right)
}
export const missing = (c: Column) => (c.kind === 'omit' ? !c.note.trim() : !c.left || !c.right)
export const totalMarks = (s: Counts) => s.diff + s.hold + s.invalid

export function pastePairs(raw: string, reads: Reads, cols: Column[]): Column[] {
  // Paste only explicit pairs. Retain the roles already confirmed against the same current field.
  const rows = raw
    .trim()
    .split(/\r?\n/)
    .map((r) => r.split('\t').map((v) => v.trim()))
  if (rows.length > 512) throw Error('每侧最多 512 列')
  const used = { left: new Set<string>(), right: new Set<string>() }
  let result = cols.slice()
  for (const [n, r] of rows.entries()) {
    if (r.length !== 2 || !r[0] || !r[1])
      throw Error('第 ' + (n + 1) + ' 行需为两列完整的字段名，直接从 Excel 复制，不含表头')
    const [left, right] = r
    if (!reads.left.headers.includes(left) || !reads.right.headers.includes(right))
      throw Error('第 ' + (n + 1) + ' 行字段不存在，请核对两侧物理名称')
    if (used.left.has(left) || used.right.has(right))
      throw Error('第 ' + (n + 1) + ' 行存在重复字段，请按一对一粘贴')
    used.left.add(left)
    used.right.add(right)
    result = exchange(
      result,
      result.findIndex((c) => c.left === left),
      'right',
      right,
    )
  }
  return result
}
