import { api, type Ticket, today } from './domain'

export type Side = 'left' | 'right'
export const sides: Side[] = ['left', 'right']
/** 与服务端默认材料上限一致；启动后由 /api/state 覆盖为当前进程生效值。 */
export let TEXT_MAX_MB = 4096
export let TEXT_MAX_ROWS = 20_000_000
export let TEXT_MAX_COLS = 2048
export let TABLE_MAX_FIELDS = 2048
export let SCENE_MAX_FIELDS = 2048
export let XLSX_MAX_COLS = 2048
export function applyVolumeLimits(volume?: {
  materialBytes?: number
  materialRows?: number
  materialCols?: number
  tableFields?: number
  sceneFields?: number
  xlsxCols?: number
}) {
  const bytes = volume?.materialBytes
  const rows = volume?.materialRows
  if (typeof bytes === 'number' && Number.isInteger(bytes) && bytes > 0)
    TEXT_MAX_MB = Math.max(1, Math.floor(bytes / (1024 * 1024)))
  if (typeof rows === 'number' && Number.isInteger(rows) && rows > 0) TEXT_MAX_ROWS = rows
  if (typeof volume?.materialCols === 'number' && Number.isInteger(volume.materialCols) && volume.materialCols > 0)
    TEXT_MAX_COLS = volume.materialCols
  if (typeof volume?.tableFields === 'number' && Number.isInteger(volume.tableFields) && volume.tableFields > 0)
    TABLE_MAX_FIELDS = volume.tableFields
  if (typeof volume?.sceneFields === 'number' && Number.isInteger(volume.sceneFields) && volume.sceneFields > 0)
    SCENE_MAX_FIELDS = volume.sceneFields
  if (typeof volume?.xlsxCols === 'number' && Number.isInteger(volume.xlsxCols) && volume.xlsxCols > 0)
    XLSX_MAX_COLS = volume.xlsxCols
}
export type Pair = Record<Side, string>
export type Source = {
  id: string
  sheet: string
  delimiter: string
  header: number
  wire?: { run: string; sha: string; side: Side }
}
export type BatchPreset = { left: Material; right?: Material; date: string; name: string; extractId: string }
export type Material = {
  mergeId?: string
  etlDate?: string
  etlKeys?: string[]
  mergeTarget?: string
  mergeDemo?: boolean
  extractId?: string
  id: string
  name: string
  sha: string
  format: 'csv' | 'xlsx' | 'xml'
  encoding: string
  delimiter: string
  size: number
  created: number
  warnings: string[]
  sheets: { name: string; header: number; rows: number }[]
  uses?: number
}
export type Sample = { headers: string[]; rows: { line: number; values: string[] }[]; source: Source }
export type Rule = {
  id: string
  field: string
  check: string
  arg: string
  message: string
  reference: string
  severity: string
}
export type Config = Record<Side, Source> & {
  wire?: import('./wire').WireConfig
  grid?: import('./reportGrid').Grid
  name: string
  date: string
  mode: 'detail' | 'total'
  scheme: string
  value: Pair
  units: Pair
  dates: Pair
  keys: Pair[]
  groups: Pair[]
  fields: Pair[]
  rules: Rule[]
  tolerance: string
  groupTolerance: string
  filing?: '原报' | '补报' | '重报'
  filingSeq?: number
  origin?: string
  replaces?: string
}
export type Filing = '原报' | '补报' | '重报'
export const filings: Filing[] = ['原报', '补报', '重报']
export type Count = Record<string, number>
export type BatchHead = {
  wire?: boolean
  matrix?: boolean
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
  name: string
  scheme: string
  mode: string
  date: string
  reviewed: string
  diff: number | null
  total: number | null
  demo: number
  filing?: Filing
  filingSeq?: number
  origin?: string
  replaces?: string
  filingLabel?: string
}
export type BatchCondition = {
  id: string
  field: string
  condition: string
  triggered: number
  inactive: number
  exempt?: number
  unknown: number
  holds: number
  manual: number
  reasons: Record<string, number>
}
export type Summary = {
  wire?: import('./wire').WireSummary
  conditions?: BatchCondition[]
  profiles: Record<Side, { rows: number; missing: number; invalid: number; columns: number }>
  reasons: Count
  groups: Count
  changes: Count
  ruleCounts: Count
  total: number
  matched: number
  diff: number
  groupCount: number
  groupDiff: number
  failures: number
}
export type Link = { ticket: Ticket; reason: string; count: number }
export type Batch = BatchHead & {
  config: Config
  docs: Record<Side, Material>
  sha: string
  summary: Summary
  review: {
    decision?: string
    actor?: string
    created?: number
    note?: string
    exception?: string
    conditionEvidence?: string
  }
  checks: { label: string; status: 'ok' | 'explain' | 'block'; note: string }[]
  links: Link[]
  events: { created: number; actor: string; action: string; note: string }[]
}
export type ResultRow = {
  leftAddr?: string
  rightAddr?: string
  leftTitle?: string
  rightTitle?: string
  k: string
  key: string[]
  group: string[]
  reason: string
  flag: number
  lc: number
  rc: number
  lv: string | null
  rv: string | null
  delta: string | null
  ll: number | null
  rl: number | null
  tags: string[]
  change: string
  prior: string
  failures: number
  rule?: string
  actual?: string
  expected?: string
  line?: number
}
export type RawLine = {
  line: number
  key: string[]
  group: string[]
  raw: string
  amount: string | null
  fields: string[]
}
export type Evidence = {
  record: ResultRow
  sources: Record<Side, RawLine[]>
  checks: { line: number; rule: string; actual: string; expected: string }[]
  suggestion: string
  prior: ResultRow | null
}
export type BatchesProps = {
  investigate?: (input: import('./deltas').Origin) => void
  project: string
  actor: string
  message: (s: string) => void
  edit: (i: Ticket) => void
  refresh: () => Promise<void>
  model: boolean
}
export const batchApi = <T>(project: string, op: string, body: object = {}) =>
  api<T>('batches', { ...body, op, project })
export const sizes = (bytes: number) =>
  bytes < 1024
    ? bytes + ' B'
    : bytes < 1024 * 1024
      ? (bytes / 1024).toFixed(1) + ' KB'
      : (bytes / 1024 / 1024).toFixed(1) + ' MB'
export const count = (v: number | undefined) => v?.toLocaleString('zh-CN') || '0'
export const amount = (value: string | null) => {
  if (value === null || value === undefined) return '—'
  const [integer, fraction = ''] = value.split('.')
  return integer.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + '.' + fraction.padEnd(2, '0')
}
export const keyLabel = (values: string[]) =>
  values.length ? values.map((v) => v || '∅').join(' / ') : '全部记录'
export const label = (side: Side) => (side === 'left' ? '本次' : '基准')
export const running = (r: BatchHead) => ['running', 'queued', 'stopping'].includes(r.state)
export const statusText = (r: BatchHead) =>
  r.reviewed ||
  (
    {
      running: '核对中',
      queued: '排队中',
      stopping: '停止中',
      failed: '执行失败',
      cancelled: '已停止',
      ready: '待复核',
    } as Record<string, string>
  )[r.state]
export const blankSource = (): Source => ({ id: '', header: 1, sheet: '', delimiter: ',' })
export const blankPair = (v = ''): Pair => ({ left: v, right: v })
export const blankConfig = (): Config => ({
  name: '',
  date: today(),
  mode: 'detail',
  scheme: '历史报送',
  left: blankSource(),
  right: blankSource(),
  dates: blankPair(),
  value: blankPair(),
  keys: [blankPair()],
  groups: [],
  fields: [],
  rules: [],
  units: blankPair('元'),
  tolerance: '0',
  groupTolerance: '0',
  filing: '原报',
})
export const sourceFor = (file: Material): Source => ({
  id: file.id,
  header: file.sheets[0]?.header || 1,
  sheet: file.sheets[0]?.name || '',
  delimiter: file.delimiter,
})
export const versions = (run: Batch) =>
  Object.fromEntries(run.links.map((x) => [x.ticket.id, x.ticket.version]))
export const uploadFile = async (
  project: string,
  file: File,
  progress: (n: number) => void,
  allowXml = false,
): Promise<Material> => {
  const excel = /\.xlsx$/i.test(file.name)
  if (!/\.(csv|tsv|txt|dat|xlsx)$/i.test(file.name) && !(allowXml && /\.xml$/i.test(file.name)))
    throw Error(
      allowXml ? '请选择 CSV、TSV、TXT、DAT、XML 或 XLSX 文件' : '请选择 CSV、TSV、TXT、DAT 或 XLSX 文件',
    )
  if (!file.size || file.size > (excel ? 16 : TEXT_MAX_MB) * 1024 * 1024)
    throw Error(`请选择非空文件。Excel 上限 16 MB，文本上限 ${TEXT_MAX_MB} MB`)
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', '/api/batches/upload?' + new URLSearchParams({ project, name: file.name }))
    xhr.setRequestHeader('Content-Type', 'application/octet-stream')
    xhr.responseType = 'json'
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) progress(Math.round((e.loaded * 100) / e.total))
    }
    xhr.onerror = () => reject(Error('上传中断，请检查沙箱连接后重新选择文件'))
    xhr.onload = () =>
      xhr.status === 200 && xhr.response?.id
        ? resolve(xhr.response)
        : reject(Error(xhr.response?.error || '材料未上传，请检查格式与大小'))
    xhr.send(file)
  })
}
const aliases = {
  id: [
    '业务编号',
    '业务主键',
    '记录号',
    '流水号',
    '明细编号',
    '合同编号',
    '账号',
    '账户号',
    '借据号',
    '贷款账号',
    '账号编号',
    'id',
    'recordid',
    'accountid',
    'acctno',
    'accountno',
    'loanno',
    'loanid',
    'contractid',
    'htbh',
    'zh',
  ],
  amount: [
    '余额',
    '报送余额',
    '历史余额',
    '金额',
    '报送金额',
    '发生额',
    '贷款余额',
    '账面余额',
    '期末余额',
    '数值',
    '本次值',
    '基准值',
    '金额元',
    'amount',
    'amt',
    'balance',
    'bal',
    'value',
    'endbalance',
    'ye',
    'je',
  ],
  org: [
    '机构号',
    '报送机构',
    '机构代码',
    '机构编码',
    '机构',
    '机构编号',
    '机构码',
    'org',
    'orgid',
    'orgno',
    'orgcode',
    'branchid',
    'branch',
    'brno',
    'jgdm',
    'jgh',
  ],
  item: [
    '科目',
    '科目号',
    '科目编号',
    '科目代码',
    '科目码',
    '科目编码',
    '指标',
    '指标编号',
    '项目编码',
    'item',
    'subject',
    'subjectcode',
    'itemcode',
    'subjectid',
    'kmh',
    'code',
    'kmbh',
    'indicator',
  ],
  ccy: [
    '币种',
    '币种代码',
    '币种编码',
    '货币代码',
    '货币种类',
    'ccy',
    'currency',
    'currencycode',
    'currencytype',
    'ccycode',
    'ccycd',
    'bz',
  ],
  date: [
    '报送日期',
    '数据日期',
    '报表日期',
    '业务日期',
    '统计日期',
    'reportdate',
    'reportingdate',
    'datadate',
    'statdate',
    'rptdate',
    'asofdate',
    'asof',
    'bizdate',
    'sjrq',
  ],
}
const norm = (v: string) => v.replace(/[_\s()（）/.\-]/g, '').toLowerCase()
function match(headers: string[], list: string[]) {
  for (const a of list) {
    const x = headers.find((h) => norm(h) === a)
    if (x) return x
  }
  return ''
}
export function infer(left: Sample, right: Sample, mode: Config['mode']) {
  const field = (v: keyof typeof aliases) => ({
    left: match(left.headers, aliases[v]),
    right: match(right.headers, aliases[v]),
  })
  const paired = (p: Pair) => p.left && p.right
  const dates = field('date')
  const value = field('amount')
  const groups = [field('org'), field('item'), field('ccy')].filter(paired)
  const id = field('id')
  const keys =
    mode === 'total' ? [] : paired(id) ? [id] : groups.length ? groups.map((p) => ({ ...p })) : [blankPair()]
  const date = left.rows[0]?.values[left.headers.indexOf(dates.left)]
    ?.trim()
    .match(/^(\d{4})[-/]?(\d{2})[-/]?(\d{2})(?: 00:00:00)?$/)
  return { dates, value, groups, keys, fields: [], ...(date ? { date: date.slice(1).join('-') } : {}) }
}
export function sameCol(value: string, cols: string[]) {
  const exact = cols.filter((v) => v.toLowerCase() === value.toLowerCase())
  if (exact.length) return exact.length === 1 ? exact[0] : ''
  const key = norm(value)
  if (!key) return ''
  const possible = cols.filter((v) => norm(v) === key)
  return possible.length === 1 ? possible[0] : ''
}
