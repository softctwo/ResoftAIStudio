import { requireLogin, type Session } from './Access'
export const agents = {
  policy: ['监管发文解读', '提取监管要求与变更点', 0],
  metadata: ['元数据分析', '梳理字段映射与业务口径', 1],
  etl: ['ETL 开发', '生成 SQL 并造数验证', 2],
  test: ['监管数据测试', '执行报送数据质量测试', 3],
  compare: ['报表比对', '比对初始化与历史数据', 4],
  cause: ['问题归因', '定位数据差异与异常根因', 5],
  compliance: ['合规分析', '检查数据规则与合规风险', 6],
  deploy: ['应用部署', '一键部署与远程发布', 7],
  detail: ['明细比对', '按主键逐字段核对差异', 4],
  cross: ['跨制度校验', '核对 1104 与 EAST 数据。一表通和可信区请用监管口径样板', 6],
  delivery: ['交付文档', '整理项目交付物与验收记录', 0],
  weekly: ['项目周报', '汇总本周进度与后续计划', 3],
  ssh: ['SSH 远程部署', '预检制品并确认远程发布', 7],
  package: ['取数工程包', '登记摘要并预检回退', 7],
} as const
export type Kind = keyof typeof agents
export const kinds = Object.keys(agents) as Kind[]
export const groups: Record<string, Kind[]> = {
  法规与需求: ['policy', 'metadata'],
  'ETL 开发': ['etl'],
  数据测试: ['test'],
  数据比对: ['compare', 'detail', 'cause'],
  合规校验: ['compliance', 'cross'],
  项目交付: ['delivery', 'weekly'],
  应用部署: ['deploy', 'ssh', 'package'],
}
export const statuses = { done: '已完成', waiting: '待确认', running: '进行中', failed: '未通过' }
export type Task = {
  id: string
  title: string
  kind: Kind
  batch: string
  agent: string
  project: string
  model: string
  status: keyof typeof statuses
  created: number
  summary: string
  issues: number
  filename: string
  reviewed: number
  generated: number
  has_word: number
}
export type Values = Record<string, string>
export type InputOrigin = { field: string; request: Record<string, unknown>; label: string; sha: string }
export type Job = {
  pdfSource?: import('./notice').NoticeSource | null
  kind: Kind
  payload: Values
  origins?: InputOrigin[]
}
export type Details = Task &
  Job & {
    prompt: string
    releaseId?: string
    result: {
      metrics?: { label: string; value: string }[]
      columns?: string[]
      rows?: string[][]
      sections?: { title: string; columns: string[]; rows: string[][]; total: number }[]
      steps?: string[]
      content?: string
      filename?: string
      generatedData?: string
      passLabel?: string
      docxBase64?: string
      canConfirm?: boolean
      previewId?: string
      modelError?: string
      advice?: string
    }
  }
export type Field = { key: string; label: string; value: string; help: string }
export type State = {
  session: Session
  project: string
  projects: { id: string; name: string }[]
  tasks: Task[]
  cases: Ticket[]
  batchStats: { total: number; running: number; signed: number }
  caseStats: { total: number; closed: number; high: number; product: number }
  templates: Record<Kind, Field[]>
  model: { available: boolean; model: string; reason: string }
  volume?: {
    materialBytes: number
    materialRows: number
    qualityFindings: number
    crossInput: number
    crossKeys: number
    crossChecks: number
    crossValues: number
    wireMarks: number
    tableFields?: number
    sceneFields?: number
    materialCols?: number
    xlsxCols?: number
  }
}
export type Plan = { kinds: Kind[]; mode: string; values: Values }
export type Attach = { name: string; text: string }
export type Draft = { jobs: Job[]; title: string; prompt: string; mode: string; files: Attach[] }
export type Ext = 'output' | 'csv' | 'word'
export const formats = { output: '成果文件', csv: '造数明细', word: 'Word 文档' }
// Automatic issue IDs share a task prefix and differ by the finding number.
export const recordCode = (id: string) => id.slice(0, 8).toUpperCase() + id.slice(32)
export const formatTime = (t: number) => {
  const date = new Date(t * 1000)
  return date.toLocaleString('sv-SE', { timeZone: 'Asia/Shanghai' }).slice(0, 16)
}
export async function api<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(
    '/api/' + path,
    body
      ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
      : {},
  )
  if (!response.headers.get('Content-Type')?.includes('application/json'))
    throw Error('沙箱未连接，请检查服务地址')
  const result = await response.json()
  if (response.status === 401 && result.login) requireLogin()
  if (!response.ok) throw Error(result.error || '请求失败，请重试')
  return result as T
}
export function getTask(t: Pick<Task, 'id' | 'project'>) {
  return api<Details>('task?project=' + encodeURIComponent(t.project) + '&id=' + encodeURIComponent(t.id))
}
export const filename = (task: Task, ext: Ext) =>
  ext === 'word'
    ? task.filename.replace(/\.md$/, '.docx')
    : ext === 'csv'
      ? task.filename.replace(/\.sql$/, '.csv')
      : task.filename
export function download(d: Details, ext: Ext = 'output') {
  const v = d.result
  const file =
    ext === 'word' && v.docxBase64
      ? new Blob([Uint8Array.from(atob(v.docxBase64), (c) => c.charCodeAt(0))], {
          type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        })
      : new Blob([ext === 'csv' ? '\uFEFF' + v.generatedData : v.content || ''], {
          type: ext === 'csv' ? 'text/csv;charset=utf-8' : 'text/plain;charset=utf-8',
        })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(file)
  a.download = filename(d, ext)
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 10000)
}
export async function readFile(file: File): Promise<Attach> {
  if (/\.(docx|xlsx)$/i.test(file.name)) {
    if (file.size > 2 * 1024 * 1024) throw Error('Word 和 Excel 单份材料最大为 2 MB')
    const encoded = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader()
      reader.onerror = () => reject(Error('文件读取失败'))
      reader.onload = () => resolve(String(reader.result).split(',')[1] || '')
      reader.readAsDataURL(file)
    })
    const { text } = await api<{ text: string }>('convert', { name: file.name, encoded })
    return { name: file.name, text }
  }
  if (file.size > 600000) throw Error('单份材料最大为 600 KB')
  let text = ''
  try {
    text = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer())
  } catch {
    throw Error('请将材料保存为 UTF-8 编码的 CSV、TXT 或 Markdown')
  }
  if (text.includes('\0') || !text.trim()) throw Error('文件为空或格式不支持')
  return { name: file.name, text }
}
export const textFields = ['data', 'mapping', 'dictionary', 'history', 'east', 'rules', 'document', 'notes']
export function initialJob(templates: State['templates'], kind: Kind, values: Values = {}): Job {
  return { kind, payload: Object.fromEntries(templates[kind].map((f) => [f.key, values[f.key] ?? f.value])) }
}
export const inputTypes = '.txt,.csv,.md,.xlsx,.docx'

export type ScopeSnap = { day: string; orgs: string[]; sha: string }
export type ScopeCompare = {
  origin: ScopeSnap
  retest: ScopeSnap
  shrink: boolean
  notes: string[]
  message: string
  reason?: string
}
export type Closure = { kind: string; reason: string; approver: string; scope?: ScopeCompare }
export type Ticket = {
  id: string
  closure?: Closure
  scopeCompare?: ScopeCompare
  externalRef?: {
    external: string
    tracker: string
    line: number
    area?: string
    round?: string
    opened?: string
  }
  scopeRef?: { id: string; revision: number; kind: string }
  trialRef?: { id: string; number: number; topic: string; trial: string }
  pgRef?: { id: string; scene: string }
  policyRef?: { baseline: string; current: string; group: string; source: number; target: number }
  customerRef?: { id: string; term: string; version: number; status: string; collection?: string }
  deltaRefs?: { id: string; title: string; state: string; control: number }[]
  batchRun?: { id: string; revision: number }
  category: string
  title: string
  status: string
  task: string
  priority: string
  owner: string
  actor: string
  due: string
  note: string
  evidence: string
  updated: number
  created: number
  version: number
  retest: string
  history: {
    category: string
    status: string
    actor: string
    time: number
    owner: string
    note: string
    retest: string
  }[]
}
export const isSheetField = (key: string) =>
  ['mapping', 'history', 'east', 'rules', 'data', 'dictionary'].includes(key)
export function saveBlob(data: Blob, name: string) {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(data)
  link.download = name
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 10000)
}
export const today = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Shanghai' })
