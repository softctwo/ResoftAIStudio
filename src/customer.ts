import { api, saveBlob, type Ticket } from './domain'
import { requireLogin } from './Access'
import { toCSV } from './DataGrid'
import type { Source } from './batch'
export type Snapshot = {
  rows: number
  tables: number
  fields: number
  duplicates: number
  blanks: number
  invalid: number
  warnCount: number
  keys: number
  high: number
  added: number
  removed: number
  modified: number
  unchanged: number
}
export type Edition = {
  id: string
  system: string
  version: number
  parent: string
  created: number
  actor: string
  note: string
  digest: string
  summary: Snapshot
}
export type Catalog = { items: Edition[]; books: { version: number; name: string; created: number }[] }
export type Table = { table: string; name: string; fields: number; removed: number; high: number }
export type Adoption = {
  matched: number
  added: number
  updated: number
  kept: number
  pending: number
  mode: string
  table: string
  overwrite: boolean
}
export type Details = {
  asset: Edition & { config: Config & { name: string; sha: string; collect?: string } }
  latest: boolean
  tables: Table[]
  history: { book: number; actor: string; created: number; summary: Adoption }[]
}
export type Config = {
  collect?: string
  columns: Record<string, string>
  source: Source
  system: string
  fixed: string
  fillDown: boolean
}
export type Proposal = {
  token: string
  base: number
  summary: Adoption
  changes: { address: string; status: string; old: string[]; after: string[] }[]
}
type ErrorRow = { line: number; field: string; message: string }
export type Coverage = {
  missing: number
  matched: number
  inherited: number
  preserved: number
  examples: [string, string][]
}
export type Preview = {
  coverage?: Coverage
  system: string
  parent: string
  version: number
  duplicate: boolean
  token: string
  summary: Snapshot
  samples: {
    table: string
    field: string
    name: string
    status: string
    reason: string
    level: string
    old: string
    type: string
  }[]
  errors: ErrorRow[]
  warnings: ErrorRow[]
  pendingMerge?: boolean
  remaining?: number
}
export type Definition = {
  line: number
  table: string
  field: string
  type: string
  name: string
  tableName: string
  nullable: string
  key: string
  domain: string
  note: string
}
export type Field = Definition & {
  address: string
  status: string
  level: string
  reason: string
  previous: Definition | null
  ticket: string | null
  ticketStatus: string | null
}
export type Reference = {
  scene: string
  sceneName: string
  sheet: string
  rowNo: number
  table: string
  field: string
  address: string
  system: string
  role: string
  target: string
  targetField: string
  label: string
  targetType: string
  rule: string
  uncertain: boolean
  status: string
  hint: string
  sourceType: string
  customerType: string
  high: boolean
}
export type Page<T> = { page: number; size: number; total: number; items: T[] }
export type Impact = Page<Reference> & {
  counts: Record<string, number>
  targets: number
  scenes: number
  high: number
  book: number
  unresolved: number
}
export type CustomerProps = {
  project: string
  actor: string
  dirty: boolean
  message: (txt: string) => void
  refresh: () => Promise<void>
  edit: (item: Ticket) => void
  caseRefresh: number
  focus?: { id: string; term?: string; removed?: boolean; collection?: string }
  visit: (book: number, sheet: string, row?: number) => void
}
export const customer = <T>(project: string, op: string, body: object = {}) =>
  api<T>('customer', { ...body, op, project })
export const yn = (value: string) => (value === 'Y' ? '是' : value === 'N' ? '否' : '未说明')
export const columnNames = [
  [
    'table',
    '物理表名',
    '表英文名称',
    '表英文名',
    '表名',
    '数据表',
    '源表',
    'table_name',
    'table',
    'tablename',
    '源表名',
  ],
  [
    'field',
    '物理字段',
    '字段英文名称',
    '字段英文名',
    '字段名',
    '字段名称',
    '源字段',
    '列名',
    'field',
    'field_name',
    'column_name',
    'column',
  ],
  [
    'type',
    '数据类型',
    '字段类型',
    '类型',
    '源类型',
    'datatype',
    'field_type',
    'column_type',
    'type',
    '数据类型及长度',
  ],
  [
    'name',
    '字段中文名',
    '字段中文名称',
    '中文名',
    '中文名称',
    '列中文名',
    '字段说明',
    'column_comment',
    'label',
    'name',
    'cn_name',
  ],
  ['nullable', '允许空值', '是否可空', '可空', '是否为空', 'nullable', 'is_nullable', '能否为空', '可否为空'],
  [
    'key',
    '主键',
    '是否主键',
    '主键标识',
    '主键标志',
    '是否为主键',
    'pk',
    'is_pk',
    'is_key',
    'key',
    'primary_key',
  ],
  ['tableName', '表中文名', '表中文名称', '表说明', 'table_label', 'table_comment', 'table_cn_name'],
  ['schema', '库名', '所属库', '模式名', 'schema', 'schema_name', 'table_schema'],
  ['length', '字符长度', '长度', '字段长度', 'length', 'char_length', 'character_maximum_length'],
  ['precision', '精度', '数字精度', '数值精度', 'precision', 'numeric_precision', 'data_precision'],
  ['scale', '小数位', '小数位数', '小数精度', 'scale', 'numeric_scale', 'data_scale'],
  ['domain', '值域', '数据域', '枚举值', 'domain', '取值范围', '码值说明'],
  [
    'note',
    '业务定义',
    '字段定义',
    '口径说明',
    '字段描述',
    '字段含义',
    '备注',
    'description',
    'comment',
    'note',
  ],
  ['system', '源系统', '系统名称', '所属系统', '系统名', 'system', 'source_system'],
] as const
export function infer(headers: string[]) {
  const norm = (s: string) => s.toLowerCase().replace(/[-_\s]/g, '')
  const cols: Record<string, string> = {}
  const used = new Set<string>()
  for (const [key, ...alternatives] of columnNames) {
    for (const label of alternatives) {
      const matches = headers.filter((h) => norm(h) === norm(label) && !used.has(h))
      if (matches.length === 1) {
        cols[key] = matches[0]
        used.add(matches[0])
        break
      }
    }
  }
  return cols
}

export async function example(project: string, second = false) {
  const sample = await api<{ sheets: { name: string; rows: string[][] }[] }>('mapping/sample', { project })
  const source = sample.sheets.find((s) => s.name === '源字段目录')!.rows.slice(1)
  const rows = [
    ['物理表名', '表中文名', '物理字段', '字段中文名', '数据类型', '允许空值', '主键', '业务定义'],
  ]
  for (const [, table, field, name, t, desc] of source) {
    const changed = second && table === 'T_LEDGER'
    const next = changed && field === 'gl_item'
    const key = ['CUST_ID', 'acct_no', 'biz_date'].includes(field)
    rows.push([
      table,
      desc || '客户联系方式',
      next ? 'biz_code' : field,
      next ? '业务编码' : name,
      changed && field === 'acct_no' ? 'VARCHAR(12)' : t,
      changed && field === 'ccy' ? 'Y' : 'N',
      key ? 'Y' : 'N',
      field === 'acct_no' ? '保留前导零' : field === 'balance_fen' ? '账面余额，单位为分' : '',
    ])
  }
  return new File(['\ufeff' + toCSV(rows)], '合成客户字典-V' + (second ? 2 : 1) + '.csv', {
    type: 'text/csv',
  })
}
export function template() {
  saveBlob(
    new Blob(['\ufeff' + toCSV([columnNames.map((v) => v[1])])], { type: 'text/csv;charset=utf-8' }),
    '客户数据字典模板.csv',
  )
}
export async function exportMetadata(
  project: string,
  id: string,
  book: number,
  op: 'export' | 'collectPackage' | 'collectReport' = 'export',
) {
  const r = await fetch('/api/customer', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ project, id, op, confirmed: true, book }),
  })
  if (!r.ok) {
    if (r.status === 401) requireLogin()
    throw Error((await r.json()).error || '导出失败')
  }
  saveBlob(
    await r.blob(),
    r.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1] || '客户元数据.zip',
  )
}
