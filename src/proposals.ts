import { saveBlob } from './domain'
import { requireLogin } from './Access'
export type Meta = { id: string; system: string; version: number; digest: string }
export type Source = {
  id: string
  asset: string
  system: string
  version: number
  table: string
  label: string
  columns: number
  role: string
  keys: string[]
  keyMatches: number
  declaredHits: number
  declaredConfirmed: number
  keyConfirmed: number
  extra: string[]
  hits: number
  semantic: number
  compatible: number
  amounts: number
  ambiguous: number
  topic: string[]
  risks: string[]
}
type Pins = {
  version: number
  digest: string
  target: string
  table: string
  label: string
  purpose: string
  assets: Meta[]
  token: string
}
type Discovery = {
  tables: number
  columns: number
  matched: number
  counts: Record<string, number>
  keyNames: string[]
  allKeys: string[]
  choices: string[]
  candidateCount: number
  count: number
}
export type Scan = Pins & Discovery & { candidates: Source[]; targetCount: number; blindToken: string }
export type Target = {
  id: string
  line: number
  name: string
  field: string
  type: string
  key: string
  required: string
  domain: string
  usage: string
}
export type Col = {
  field: string
  name: string
  type: string
  nullable: string
  key: string
  domain: string
  line: number
  change: string
  note: string
}
type Pair = { left: string; right: string }
export type Option = {
  support?: number
  id: string
  source: string
  system: string
  version: number
  asset: string
  table: string
  tableLabel: string
  column: Col
  route: string
  join: Pair[]
  rule: string
  why: string
  risks: string[]
  level: number
}
export type BlendHint = {
  keys: string[]
  where: string
  topics: {
    id: string
    op: string
    unit: string
    blocked: string[]
    routes: {
      id: string
      choices: { id: string; column: Col; unit: string; why: string; risks: string[]; valid: boolean }[]
    }[]
  }[]
  lanes: {
    id: string
    alias: string
    identity: Col[]
    blocked: string[]
    where: string
    role: string
    dimensions?: { currency?: string[]; period?: string[] }
  }[]
}
export type BlendPolicies = { where: string; missing: string; extra: string; allRows?: boolean }
export type BlendTerms = {
  terms: {
    source: string
    alias: string
    option: string
    column: string
    op: string
    direction: string
    unit: string
    targetUnit: string
  }[]
  skipped: { source: string; alias: string; exclude: string }[]
}
export type BlendLayout = {
  lanes: (BlendPolicies & {
    alias: string
    source: string
    group: string
    identity: string[]
    role: string
  })[]
  duplicates: string
}
export type ProposalRow = {
  hypotheses?: {
    branch: number
    ref: string[] | null
    side: string[]
    kind: string
    option: string
    why: string
    risks: string[]
    compatible: boolean
    ambiguous?: boolean
    checks?: { tag: string; ask: string }[]
  }[]
  blend?: number
  id: string
  status: string
  total: number
  options: Option[]
  proposed: string
  ask: string
  originalAsk?: string
}
export type Branch = {
  blend?: BlendHint | null
  prior?: import('./PriorMatch').Reference
  id: string
  main: Source
  related: {
    id: string
    system: string
    table: string
    role: string
    version: number
    join: Pair[]
    count: number
  }[]
  risks: string[]
  rows: ProposalRow[]
  stats: Record<string, number>
}
export type Head = {
  id: string
  created: number
  actor: string
  target: string
  base: number
  digest: string
  brief: {
    table: string
    label: string
    branches: number
    columns: number
    items: number
    stats: Record<string, number>
    systems: number
  }
}
export type Opinion = {
  mode: string
  model?: string
  question: string
  focus?: string
  option?: string
  hold?: string
  proposed?: string
}
export type Proposal = Head & {
  withdrawn?: boolean
  review: ReviewState
  branches: Branch[]
  current: boolean
  targets: Target[]
  pins: Pins
  report: Discovery
  usedHelpers: number
  helpers: number
  existing: { id: string; name: string; filled: number; where: string }[]
  opinion?: Opinion & { first: string; roles: { id: string; role: string }[] }
}
export const routes = (v: Pair[]) => v.map((p) => p.left + ' = ' + p.right).join(' · ')
export const badge = (v: Source) => v.system + ' / ' + v.table
export const proof = (v: Head) => ({ id: v.id, digest: v.digest })
export const hypothesis = (r: ProposalRow) => r.options.find((v) => v.id === r.proposed)
export const label = (t: Target) => t.name || t.field || t.id
export const number = (n: number) => n.toLocaleString('zh-CN')
export async function exportProposal(project: string, draft: Proposal) {
  const res = await fetch('/api/interviews', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ op: 'agentSheet', project, ...proof(draft) }),
  })
  if (res.status === 401) requireLogin()
  if (!res.ok) throw Error((await res.json()).error || '评审稿生成失败')
  if (!res.headers.get('Content-Type')?.includes('spreadsheetml')) throw Error('未收到评审工作簿')
  saveBlob(await res.blob(), 'RegPilot-Mapping-Proposal-' + draft.id.slice(0, 10) + '.xlsx')
}

export type Decision = {
  assembly?: BlendTerms
  layout?: BlendLayout
  actor: string
  revision: number
  note: string
  evidence: string
  decision: string
  option: string
  field: string
  where?: string
  created: number
}
export type ScopeDecision = Decision & { fields: Record<string, Decision> }
export type Adoption = {
  base: number
  revision: number
  columns: number
  preserved: number
  accepted: number
  follow: number
  token: string
  scenes: {
    id: string
    branch: string
    system: string
    table: string
    reference?: {
      recipe: string
      matched: number
      changed: number
      pending: number
      uncovered: number
      fields: { field: string; column: string; state: string; changes: string[]; disputed: boolean }[]
    }
    assembly?: { sources: number; fields: number; terms: number; excluded: number; duplicates: string } | null
    filled: boolean
    where: string
    accepted: number
    follow: number
    ready: boolean
    errors: number
    warnings: number
  }[]
}
export type ReviewState = {
  phase: string
  revision: number
  scopes: Record<string, ScopeDecision>
  included: number
  excluded: number
  accepted: number
  follow: number
  blocked: number
  unread: number
  ready: boolean
  applied?: Adoption & { actor: string; version: number; created: number }
}
