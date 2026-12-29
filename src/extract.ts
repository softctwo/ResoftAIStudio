import { api, saveBlob, type Ticket, type State } from './domain'
import type { BatchPreset, Material, Source } from './batch'
import { requireLogin } from './Access'

export type Problem = { sheet: string; rowNo: number; message: string; suggestion: string; severity: string }
export type Action = Problem & { count: number; role: string; affected: number }
export type Scene = {
  combined?: boolean
  id: string
  name: string
  target: string
  label: string
  owner: string
  sourceRow: number
  filter: string
  total: number
  eligible: number
  errors: number
  warnings: number
  ready: boolean
  reason: string
}
type CustomerVersion = { id: string; system: string; version: number; digest: string }
export type Design = {
  metadata: CustomerVersion[]
  metaTag: string
  fixes: (Action & { scene: string; locations: number })[]
  fixCount: number
  version: number
  digest: string
  name: string
  tables: number
  fields: number
  eligible: number
  pending: number
  ready: number
  scenes: Scene[]
  issues: Problem[]
  issueCount: number
  reviewNote?: string
}
export type PlanSource = {
  system?: string
  physical?: string
  condition?: string
  missing?: string
  extra?: string
  group?: string
  identity?: string[]
  key: string
  table: string
  role: string
  fields: string[]
  join: string[]
}
export type Field = {
  rowNo: number
  key: string
  required: string
  targetField: string
  targetName: string
  targetType: string
  sourceTable: string
  sourceField: string
  rule: string
}
export type Plan = Scene & {
  terms?: {
    mapping: number
    row: number
    target: string
    lane: number
    column: string
    op: string
    unit: string
    targetUnit: string
    sign: number
  }[]
  metadata: CustomerVersion[]
  metaTag: string
  actions: (Action & { rows: number[] })[]
  sources: PlanSource[]
  issues: Problem[]
  sql: string
  where: string
  mappings: Field[]
}
export type Binding = {
  key: string
  source: Source
  columns: Record<string, string>
  sha: string
  name: string
}
export type RunHead = {
  group?: { id: string; index: number; count: number; note: string }
  id: string
  family: string
  parent: string
  round: number
  actor: string
  version: number
  scene: string
  target: string
  name: string
  date: string
  state: string
  step: string
  processed: number
  rows: number
  issues: number
  created: number
  completed: number
  sha: string
  demo: boolean
  passKind?: 'fixture' | 'material'
  passLabel?: string
  reviewNote?: string
}
export type Group = { reason: string; origin: string; field: string; count: number; line: number }
export type RunDetail = RunHead & {
  latest: string
  summary: {
    comparison?: {
      added: number
      removed: number
      previous: number
      priorRows: number
      priorMissing: number
      missing: number
      covered: boolean
    }
    rows: number
    issues: number
    affected: number
    excluded: number
    groups: Group[]
    substitutions?: {
      index: number
      target: string
      row: number
      source: string
      mode: string
      value: string
      empty: number
      unknown: number
      unmatched: number
    }[]
    sources: {
      table: string
      rows: number
      matched: number
      role?: string
      system?: string
      physical?: string
      selected?: number
      groups?: number
      extraRows?: number
      missing?: string
      extra?: string
      extraExamples?: number[]
      stage?: 'first' | 'reuse'
      join?: string[]
      missingKey?: number
      noMatch?: number
    }[]
    headers: string[]
    keys: string[]
  }
  config: {
    combined?: boolean
    bindings: Binding[]
    sql: string
    where: string
    workbook: string
    digest: string
    metadata?: CustomerVersion[]
    warningCount: number
    history: string
  }
  output: Material | null
  history: Material | null
  tickets: (Pick<Ticket, 'id' | 'status' | 'title' | 'version' | 'owner'> & Group & { prior: number })[]
}
export type DeskProps = {
  initial?: { scene: string; date: string }
  state: State
  actor: string
  caseRefresh: number
  archive: () => void
  dirty: boolean
  versions: { version: number; name: string }[]
  request?: string
  complete: () => void
  locate: (p: Problem) => void
  design: (scene: string) => void
  setFilter: (s: Scene, text: string) => void
  test: (source: Material) => void
  compare: (preset: BatchPreset) => void
  edit: (t: Ticket) => void
  refresh: () => Promise<void>
  message: (v: string) => void
}
export const extract = <T>(project: string, op: string, payload: object = {}) =>
  api<T>('extract', { ...payload, project, op })
export const status = (key: string, demo = false) =>
  (
    ({
      ready: demo ? '合成夹具通过' : '项目材料通过',
      blocked: '异常拦截',
      running: '执行中',
      queued: '排队中',
      failed: '执行失败',
      cancelled: '已停止',
      stopping: '停止中',
    }) as Record<string, string>
  )[key] || key
export const activeRun = (run: RunHead) => ['running', 'queued', 'stopping'].includes(run.state)
export async function exportFile(
  project: string,
  op:
    | 'package'
    | 'download'
    | 'pgPackage'
    | 'jobPackage'
    | 'pgReview'
    | 'groupLab'
    | 'mergeFile'
    | 'composeFile'
    | 'composeTrialLab'
    | 'priorLab'
    | 'replayLab'
    | 'blendLab'
    | 'composeLab',
  body: object,
) {
  const response = await fetch('/api/extract', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...body, project, op }),
  })
  if (!response.ok) {
    if (response.status === 401) requireLogin()
    throw Error((await response.json()).error || '导出失败')
  }
  const name = response.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1]
  saveBlob(await response.blob(), name || 'RegPilot-ETL.' + (op === 'package' ? 'zip' : 'csv'))
}
