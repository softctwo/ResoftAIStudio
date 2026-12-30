import { api, saveBlob } from './domain'
import { requireLogin } from './Access'
export type ReleaseMode = 'local' | 'ssh' | 'drill' | 'package'
export type Env = {
  local: { current: string; previous: string; error: string }
  remote: { alias: string; versions: string[]; requireProof?: boolean }[]
  error: string
}
export type Proof = {
  id: string
  kind: 'task' | 'batch'
  title: string
  time: number
  sha: string
  detail: string
}
export type Review = { engine: string; warning: string; items: { label: string; note: string }[] }
export type RecordHead = {
  id: string
  mode: ReleaseMode
  target: string
  version: string
  action: string
  created: number
  updated: number
  actor: string
  state: string
  summary: string
  expires: number
  reviewer: string
  approved: number
  ticket: string
  resolution: string
  label: string
  change: string
}
export type ReleaseIndex = {
  labels: Record<string, string>
  items: RecordHead[]
  total: number
  offset: number
  stats: { total: number; waiting: number; busy: number; uncertain: number; healthy: number }
  last: Pick<RecordHead, 'id' | 'target' | 'version' | 'state' | 'updated' | 'resolution'>[]
}
export type Release = RecordHead & {
  own: boolean
  events: { seq: number; state: string; label: string; actor: string; created: number; summary: string }[]
  plan: { scope?: string; fallback?: string; proof?: Proof; scenario?: string }
  preflight: {
    previewId?: string
    summary?: string
    artifact?: { sha256: string; bytes: number; version: string }
    rows?: string[][]
  }
  receipt: { version?: string; status?: string; sha256?: string; code?: number; previous?: string }
  holds: string[]
  reviewNote: string
  fingerprint?: string
  rollback?: { area: string; step: string }[]
  verify?: {
    steps: string[]
    candidate: string
    previous: string
    collected: {
      observedVersion?: string
      health?: string
      sha256?: string
      note?: string
      actor?: string
      created?: number
    }
  }
}
export type Start = { mode: ReleaseMode; target?: string; action?: string; copy?: Release }
export type Props = {
  project: string
  actor: string
  model: boolean
  focus?: string
  changed: () => void
  visit: (kind: 'task' | 'batch' | 'case', id: string) => void
}
export const stage: Record<ReleaseMode, string> = {
  local: '本地沙箱',
  ssh: 'SSH 远程',
  drill: '离线演练',
  package: '取数工程包',
}
export const styleFor = (s: string) =>
  ['verified', 'released'].includes(s)
    ? 'good'
    : ['waiting', 'recovered', 'checking', 'deploying'].includes(s)
      ? 'attention'
      : ['uncertain', 'interrupted', 'blocked'].includes(s)
        ? 'risk'
        : ''
export const running = (s: string) => s === 'deploying' || s === 'checking'
export const releaseApi = <T>(project: string, op: string, data: object = {}) =>
  api<T>('releases', { ...data, op, project })
export async function exportRelease(project: string, op: 'export' | 'kit' | 'ticket', id?: string) {
  const res = await fetch('/api/releases', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ project, op, id }),
  })
  if (!res.ok) {
    if (res.status === 401) requireLogin()
    throw Error((await res.json()).error || '导出失败')
  }
  saveBlob(
    await res.blob(),
    res.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1] ||
      (op === 'kit' ? 'onboarding.zip' : op === 'ticket' ? 'release-ticket.json' : 'release.xlsx'),
  )
}
