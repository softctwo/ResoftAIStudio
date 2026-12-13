import { useEffect, useState } from 'react'
import { Check, ChevronRight, Database, FileSearch, Search } from 'lucide-react'
import type { Call } from './meeting'
import { Spinner } from './common'
import './brief-sources.css'

export type Bindings = Record<string, string>
type Evidence = {
  key: string
  address: string
  system?: string
  version?: number
  asset?: string
  table?: string
  name?: string
  field?: string
  type?: string
  nullable?: string
  isKey?: string
  line?: number
  warnings: string[]
}
type Option = {
  token: string
  asset: string
  system: string
  version: number
  table: string
  label: string
  digest: string
  matched: number
  questions: number
  cautions: number
  first: Evidence
  single: boolean
}
export type Lookup = {
  total: number
  missed: number
  ambiguous: number
  guarded: number
  notice: string
  selected: string
  before?: { grounded: number }
  options: Option[]
}
export type Outline = { id: string; title: string; table: string; lookup?: Lookup }
type Props = {
  call: Call
  args: Record<string, unknown>
  rows: Outline[]
  proposed: Bindings
  set: (v: Bindings) => void
  busy: boolean
  start: string
}
type Proof = {
  evidence: Evidence[]
  rows: {
    key: string
    label: string
    field: string
    text: string
    author: string
    day: string
    basis: string
    line: number
  }[]
}
export function selectedOrigin(r: Outline) {
  return r.lookup?.options.find((o) => o.token === r.lookup?.selected)
}
const without = (p: Bindings, id: string) => Object.fromEntries(Object.entries(p).filter(([k]) => k !== id))

function Sources({
  row,
  call,
  args,
  pick,
  choose,
  busy,
}: {
  row: Outline
  call: Call
  args: Props['args']
  pick?: string
  choose: (v: string) => void
  busy: boolean
}) {
  const info = row.lookup!
  const [data, show] = useState<Proof>()
  const [error, fail] = useState('')
  const [q, search] = useState('')
  const [only, focus] = useState(false)
  useEffect(() => {
    let alive = true
    call<Proof>('briefDraftRows', { ...args, id: row.id })
      .then((x) => {
        if (alive) show(x)
      })
      .catch((e) => {
        if (alive) fail(e.message)
      })
    return () => {
      alive = false
    }
  }, [args, row.id, call])
  const selected = info.options.find((o) => o.token === pick)
  const here = (e: Evidence) => !!selected && e.asset === selected.asset && e.table === selected.table
  const byKey = new Map(data?.rows.map((r) => [r.key, r]))
  const term = q.trim().toLowerCase()
  const lines =
    data?.evidence.filter((e) => {
      const f = byKey.get(e.key)
      return (
        (!only || e.warnings.length || (!!selected && !here(e))) &&
        (!term ||
          [e.key, e.address, e.name, e.system, f?.field, f?.label, f?.text]
            .join(' ')
            .toLowerCase()
            .includes(term))
      )
    }) || []
  return (
    <section className="bs-proof">
      <header>
        <div>
          <b>{row.title}</b>
          <small>
            {row.table} · {info.total} 处表字段引用
          </small>
        </div>
        <span>
          {info.missed} 未找到　{info.ambiguous} 跨系统同名　{info.guarded} 原话待核
        </span>
      </header>
      {info.notice && <p className="bs-notice">{info.notice}。可保留未指定状态，在访谈中继续补充。</p>}
      {!!info.options.length && (
        <fieldset disabled={busy}>
          <legend>
            选择起草主表<span>　只作用于本场的访谈草稿</span>
          </legend>
          <div className="bs-options">
            {info.options.map((o) => (
              <label key={o.token} className={pick === o.token ? 'is-bound' : ''}>
                <input
                  name="bs-origin"
                  aria-label={'起草主表 ' + o.system + ' ' + o.table}
                  type="radio"
                  checked={pick === o.token}
                  onChange={() => choose(o.token)}
                />
                <div>
                  <b>{o.table}</b> {o.label}
                  <small title={o.digest}>
                    {o.system} · V{o.version} · 摘要 {o.digest.slice(0, 10)}
                  </small>
                </div>
                <div>
                  <b>
                    命中 {o.matched} / {info.total} 处
                  </b>
                  <small>
                    {o.questions} 题 ·{' '}
                    {o.cautions ? o.cautions + ' 处需核对' : '首项 ' + o.first.key + ' · 行 ' + o.first.line}
                  </small>
                </div>
              </label>
            ))}
          </div>
          <button className="link" disabled={!pick || busy} onClick={() => choose('')}>
            取消本场主表
          </button>
        </fieldset>
      )}
      {error && (
        <div className="bd-error" role="alert">
          {error}
        </div>
      )}
      {!error && !data && <Spinner />}
      {!!data?.evidence.length && (
        <>
          <div className="bd-line">
            <b>
              答复与字典 · {lines.length}/{data.evidence.length}
            </b>
            <label className="bs-search">
              <Search size={15} />
              <input
                type="search"
                aria-label="筛选引用证据"
                placeholder="题号、字段或原话"
                value={q}
                onChange={(e) => search(e.target.value)}
              />
            </label>
            <label className="bs-only">
              <input type="checkbox" checked={only} onChange={(e) => focus(e.target.checked)} />
              只看待核和其他来源
            </label>
          </div>
          <div className="bs-evidence">
            {lines.map((e) => {
              const f = byKey.get(e.key)!
              return (
                <article key={e.key + '.' + e.address + '.' + e.asset}>
                  <div>
                    <strong>
                      {e.key} · {f.label} <span>{f.field}</span>
                    </strong>
                    <p>{f.text}</p>
                    <small>
                      P{f.line} · {f.author} · {f.day} · {f.basis}
                    </small>
                  </div>
                  <ChevronRight size={16} />
                  <div>
                    {e.asset ? (
                      <>
                        <strong>
                          {e.table}.{e.field}
                        </strong>
                        <p>
                          {e.name}　{e.type} ·{' '}
                          {e.nullable === 'N' ? '非空' : e.nullable === 'Y' ? '可空' : '空值待核'}
                          {e.isKey === 'Y' ? ' · 主键' : ''}
                        </p>
                        <small>
                          {e.system} V{e.version} · 字典行 {e.line}{' '}
                          {here(e) ? ' · 已选主表' : selected ? ' · 其他来源' : ''}
                        </small>
                      </>
                    ) : (
                      <strong>{e.address}</strong>
                    )}
                    {!!e.warnings.length && <small className="bd-alert">{e.warnings.join(' · ')}</small>}
                  </div>
                </article>
              )
            })}
            {!lines.length && <p>当前筛选没有引用。</p>}
          </div>
        </>
      )}
    </section>
  )
}

export default function BriefSources({ rows, proposed, set, busy, call, args, start }: Props) {
  const [id, view] = useState(start)
  const current = rows.find((r) => r.id === id) || rows[0]
  const easy = Object.fromEntries(
    rows.flatMap((r) => {
      const o = r.lookup?.options.find((o) => o.single)
      return o ? [[r.id, o.token]] : []
    }),
  )
  return (
    <>
      <div className="bs-head">
        <FileSearch size={20} />
        <div className="bd-grow">
          <b>按答复查客户字典</b>
          <p>
            仅匹配已答复字段题中的完整物理地址。系统重名、引用多表或类型有风险时，请逐场选择。关联关系和单位仍需核实。
          </p>
        </div>
        <button
          className="secondary"
          disabled={busy || !Object.keys(easy).length}
          onClick={() => set({ ...easy, ...proposed })}
        >
          <Check size={15} />
          选择唯一匹配 · {Object.keys(easy).length} 场
        </button>
        <button className="link" disabled={busy || !Object.keys(proposed).length} onClick={() => set({})}>
          清空主表
        </button>
      </div>
      <div className="bs-layout">
        <div className="bs-scenes">
          <b>本页待定来源 · {rows.length} 场</b>
          {rows.map((r) => {
            const info = r.lookup!
            const o = info.options.find((o) => o.token === proposed[r.id])
            return (
              <button
                key={r.id}
                disabled={busy}
                className={id === r.id ? 'active' : ''}
                onClick={() => view(r.id)}
              >
                <span>{r.title}</span>
                <small>
                  {o ? (
                    <>
                      <Check size={13} />
                      {o.table}
                    </>
                  ) : (
                    <>
                      <Database size={13} />
                      {info.options.length ? info.options.length + ' 张候选表' : '留待访谈'}
                    </>
                  )}
                </small>
              </button>
            )
          })}
        </div>
        <Sources
          row={current}
          key={current.id}
          pick={proposed[current.id]}
          {...{ call, args, busy }}
          choose={(v) => set(v ? { ...proposed, [current.id]: v } : without(proposed, current.id))}
        />
      </div>
    </>
  )
}
