import { blankSource, infer, sameCol, type Sample, type Source } from './batch'
import { labels, type Facts, type Form, type Reference } from './deltas'
export const roles = ['base', 'ledger', 'scope', 'before'] as const
export type Role = (typeof roles)[number]
export type Rollup = { method: 'sum'; identity: string[]; note: string; expected: number | null }
export type Example = { line: number; ids: string[]; raw: string; value: string }
export type Options = {
  aggregate?: Rollup
  source: Source
  kind: Role
  keys: string[]
  amount: string
  day: string
  onlyDay: boolean
  currency: string
  fixed: string
  reportDay: string
  unit: string
  basis: string
}
export type Input = { config: Options; selection: string[]; retained: string[]; stamp: string }
export type Rows = Partial<Record<Role, Input>>
export type EvidenceRow = {
  ref: string
  currency: string
  hits: number
  lines: number[]
  line?: number
  raw?: string
  value?: string
  filtered: number
  error?: string
  observed?: string
  positive?: string
  negative?: string
  zeros?: number
  gross?: string
  offset?: string
  last?: number
  examples?: Example[]
  fingerprint?: string
  violations?: Record<string, number>
}
export type Entry = EvidenceRow & { status: string; prior: string; ready: boolean }
export type Meta = {
  config: Options
  stamp: string
  name: string
  sha: string
  material: string
  stats: {
    read: number
    empty: number
    outside: number
    filtered: number
    duplicates?: number
    badIds?: number
    otherDay?: number
  }
  states: Record<string, number>
}
export type Preview = Meta & { rows: Entry[]; token: string }
export type Used = Meta & {
  rows: (EvidenceRow & { receipt: string })[]
  retained: string[]
  pointer: Reference
}
export function defaults(facts: Facts, kind: Role): Options {
  const currencies = new Set(facts.items.map((v) => v.currency))
  return {
    kind,
    source: blankSource(),
    keys: facts.run.fields.map(() => ''),
    amount: '',
    day: '',
    onlyDay: false,
    currency: '',
    fixed: currencies.size === 1 ? facts.items[0].currency : '',
    reportDay: facts.run.date,
    unit: '元',
    basis: '',
  }
}
export function propose(facts: Facts, kind: Role, sample: Sample) {
  const { fields, value } = facts.run
  const { headers } = sample
  const detected = infer(sample, sample, 'detail')
  const column = (left: string, right: string) => sameCol(left, headers) || sameCol(right, headers)
  const ccy = detected.groups.find((p) => /ccy|currency|币种|货币|^bz$/i.test(p.left))
  return {
    ...defaults(facts, kind),
    source: sample.source,
    keys: fields.map((pair) => column(pair.left, pair.right)),
    amount: column(value.left, value.right) || detected.value.left,
    day: detected.dates.left,
    currency: ccy?.left || '',
  }
}
export const locked = (form: Form, ref: string, k: string) =>
  !!form.lookups?.[k as Role]?.selection.includes(ref)
export const bound = (form: Form, row: Reference) =>
  roles.some(
    (k) =>
      form.lookups?.[k]?.config.source.id === row.material && row.reference.startsWith(labels[k] + '匹配 · '),
  )

// Draft-only: a suspended or removed material must not trap the editor.
// Every save and submission rechecks all remaining bindings in the sandbox.
export function removeLookup(form: Form, entries: Used[], entry: Used): Partial<Form> {
  const role = entry.config.kind
  const lookups = { ...form.lookups }
  const answers = { ...form.answers }
  for (const row of entry.rows) {
    const a = { ...answers[row.ref] }
    if (!entry.retained.includes(row.ref)) {
      if (role === 'base' && (a.ledger || a.scope))
        throw Error('请先移除依赖本次独立底数的台账净额或口径增减')
      a[role] = ''
    }
    if (a.receipt === row.receipt) {
      a.receipt =
        entries
          .filter((e) => e !== entry)
          .flatMap((e) => e.rows)
          .find((v) => v.ref === row.ref)?.receipt || ''
    }
    if (Object.values(a).some(Boolean)) answers[row.ref] = a
    else delete answers[row.ref]
  }
  delete lookups[role]
  const p = entry.pointer
  const references = form.references.filter(
    (r) => r.kind !== p.kind || r.reference !== p.reference || r.note !== p.note || r.material !== p.material,
  )
  return { lookups, answers, references }
}
