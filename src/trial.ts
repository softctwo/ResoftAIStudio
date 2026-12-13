import { saveBlob } from './domain'
import type { Call, Impact, Revision, Session } from './meeting'
import { requireLogin } from './Access'

export type TrialRef = {
  id: string
  number: number
  revision: number
  created: number
  actor: string
  state: string
  demo: boolean
  digest: string
  current?: boolean
  stats: {
    total: number
    failed: number
    passed: number
    changed: number
    checked: number
    fields: number
    covered: number
    included: number
    excluded: number
    rejected: number
    issues: number
  }
}
type Value = string | null
type Sample = { id: string; values: Value[] }
export type BusinessCase = {
  id: string
  expect: string
  focus: string
  note: string
  field: string
  reason: string
  values?: Value[]
}
type Source = { name: string; table: string; fields: string[][] }
export type Binding = {
  field: string
  rule: string
  refs: number[]
  note: string
  address: number
  kind: string
  key: boolean
  source: [number, number][]
}
export type Observation = {
  id: string
  actual: string
  issue: string
  values: Value[]
  wrong: number[]
  joins: string[]
  fallback: number[]
  issues: { field: string; reason: string }[]
}
export type Tip = { kind: string; title: string; text: string; keys: string[] }
type Change = {
  id?: string
  number?: number
  same?: boolean
  sameInput?: boolean
  preserved?: number
  lookups?: string[]
  added?: string[]
  removed?: string[]
  edited?: string[]
  fixed?: string[]
  regressed?: string[]
  remaining?: string[]
}
export type TrialData = {
  schema: { scene: string; stamp: string; target: Source; title: string; sources: Source[] }
  data: { owner: string; basis: string; date: string; cases: BusinessCase[]; inputs: Sample[][] }
  comparison: Change
}
export type Preview = TrialData & { demo: boolean; token: string; previous?: TrialRef }
export type Trial = TrialData & {
  header: TrialRef
  quotes: Record<string, string>
  result: {
    items: Observation[]
    problems: { id: string; reason: string; field: string; table: string }[]
    gaps: string[]
    guide: Tip[]
    links: Binding[]
    sql: string
    filter: string
    sources: { table: string; matched: number; rows: number; noMatch?: number; missingKey?: number }[]
  }
}
export type Saved = { record: Revision; impact: Impact; trial: Trial }
export type DeskProps = {
  project: string
  call: Call
  target: string
  reference?: TrialRef
  model: boolean
  session?: Session
  onSave?: (s: Saved) => void
  status?: import('./trial-cases').CaseSummary
  onCase: (ticket: string) => void
  onReviewed?: () => void
  onField?: (field: string) => void
}
export type ImportMode =
  | { mode: 'practice' }
  | { mode: 'repeat'; trialId: string }
  | { mode: 'upload'; file: { name: string; encoded: string } }
export const blocked = (ref?: TrialRef) =>
  ref && (!ref.current || ref.state !== '通过') ? '本组已启用验算，请按本版映射重新运行并通过业务样例。' : ''
export const coordinate = (id: string, row: number) =>
  String.fromCharCode(68 + Number(id.slice(1))) + String(row + 3)
export const display = (v: Value | undefined) =>
  v === null ? '【空】' : v === undefined ? '—' : v === '' ? '【空串】' : v.trim() !== v ? '「' + v + '」' : v
export function inputValue(packet: TrialData, table: number, id: string, index: number) {
  return packet.data.inputs[table]?.find((r) => r.id === id)?.values[index]
}
export async function workbook(
  project: string,
  op:
    | 'briefDispatchFile'
    | 'briefDeferredFile'
    | 'briefSurveySheet'
    | 'briefReplySheet'
    | 'briefDraftSheet'
    | 'briefForm'
    | 'rangeExcel'
    | 'trialSupplementFile'
    | 'trialProbeFile'
    | 'trialSeedFile'
    | 'trialTemplate'
    | 'trialReport'
    | 'trialData',
  args: object,
  name: string,
) {
  const response = await fetch('/api/meetings', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...args, project, op }),
  })
  if (response.status === 401) requireLogin()
  if (!response.ok) throw Error((await response.json()).error || '导出工作簿失败')
  if (
    (op === 'briefSurveySheet' || op === 'briefDispatchFile') &&
    response.headers.get('Content-Type')?.includes('application/zip')
  ) {
    saveBlob(await response.blob(), name + '.zip')
    return
  }
  if (!response.headers.get('Content-Type')?.includes('spreadsheetml')) throw Error('未收到工作簿')
  saveBlob(await response.blob(), name + '.xlsx')
}
