import { useState } from 'react'
import { ArrowUpRight, ChevronRight, FileSearch, RotateCcw, Search } from 'lucide-react'
import { label, count } from './batch'
import { checks, type WireDetails, type CheckRule, type Count, type RuleRecord } from './quality'
import { Overlay } from './common'
import QualitySample from './QualitySample'
import { WireLocate } from './QualityWire'

type Side = 'left' | 'right'
type Pair<T> = Record<Side, T>
const sides = ['left', 'right'] as const
type Evidence = {
  id: string
  revision: number
  name: string
  file: string
  fileSha: string
  sha: string
  rows: number
  issues: number
  keys: string[]
  wire: WireDetails
}
type Aligned = Pair<CheckRule> & { id: string; inputs: Pair<string>[] }
type Item = {
  study?: { id: string; state: string; title: string }
  id: number
  rule: string
  k: string
  kind: string
  reason: string
  lc: number
  rc: number
  ll: number | null
  rl: number | null
  lh: number | null
  rh: number | null
  lwhy: string | null
  rwhy: string | null
  values: Pair<string | null>[]
}
export const blank = { part: '', rule: '', q: '', result: '' }
export type Query = typeof blank
export type Review = Pair<Evidence> & {
  token: string
  run: string
  keys: Pair<string>[]
  rules: Aligned[]
  excluded: { id: string; why: string }[]
  labels: Record<string, string>
  book?: RuleRecord
  scope: string
  demo: boolean
  stats: Pair<Record<string, Count>>
  byRule: Record<string, Record<string, number>>
  totals: Record<string, number>
  filters: Query
  rows: { page: number; total: number; size: number; items: Item[] }
}
type Props = { project: string; value: Review; visit: (id: string) => void; basis?: (id: string) => void }
function raw(value: string | null) {
  return value === null ? '无已测行' : JSON.stringify(value)
}
function mark(row: Item, side: Side) {
  if (side === 'left' ? row.lh : row.rh) return '命中'
  return ['left', 'right'].includes(row.kind) ? '已检未命中' : '待核'
}

function Proof({
  value: v,
  row,
  project,
  close,
  basis,
}: { row: Item; close: () => void } & Omit<Props, 'visit'>) {
  const rule = v.rules.find((r) => r.id === row.rule)!
  const clause = v.book?.clauses.find((c) => c.id === row.rule)
  const key = JSON.parse(row.k) as string[]
  return (
    <Overlay size="qa qt-pop qt-proof" title={'命中依据 · ' + row.rule} onClose={close}>
      <div className="qa-stack">
        <div className="qa-bar">
          <div className="qa-line">
            <span className="qa-tag watch">{v.labels[row.kind]}</span>
            <b>报文结论 · {row.reason}</b>
          </div>
          <small>
            业务键出现 {row.lc} / {row.rc} 行
          </small>
        </div>
        <div className="qt-key">
          {v.keys.map((k, i) => (
            <span key={k.left}>
              {k.left}
              {k.left !== k.right ? ' / ' + k.right : ''} <code>{raw(key[i])}</code>
            </span>
          ))}
        </div>
        <div>
          <b>
            {checks[rule.left.check]?.[0]} · {rule.left.level} ·{' '}
            {rule.left.skipBlank ? '跳过空值' : '空值不跳过'}
          </b>
          <p>{rule.left.message}</p>
        </div>
        {clause && (
          <div className="qa-note">
            <b>
              {v.book?.reference} · {clause.ref} {clause.article} · 原文第 {clause.line} 行
            </b>
            <p>{clause.text}</p>
            {basis && v.book && (
              <button className="link" onClick={() => basis(v.book!.id)}>
                查看发文和规则 <ArrowUpRight size={14} />
              </button>
            )}
          </div>
        )}
        <div className="qt-sources">
          {sides.map((side) => {
            const item = v[side],
              line = side === 'left' ? row.ll : row.rl,
              why = side === 'left' ? row.lwhy : row.rwhy
            return (
              <section key={side}>
                <b>
                  {label(side)} · {mark(row, side)}
                  {line ? ' · ' + (item.wire.method === 'xml' ? '记录序号 ' : '源行 ') + line : ''}
                </b>
                <p>{item.file}</p>
                <small title={item.fileSha}>SHA-256 {item.fileSha.slice(0, 16)}</small>
                <p>
                  检查列　{rule[side].field} {rule[side].arg && ' · 参数 ' + rule[side].arg}
                </p>
                <p>{why || (mark(row, side) === '待核' ? v.labels[row.kind] : '检查已执行，本条未命中')}</p>
                {line && (
                  <WireLocate
                    project={project}
                    wire={item.wire}
                    row={line}
                    version={label(side)}
                    name={rule[side].field}
                  />
                )}
              </section>
            )
          })}
        </div>
        <div className="qa-scroll">
          <table>
            <thead>
              <tr>
                <th>本次引用列</th>
                <th>送测原值</th>
                <th>基准引用列</th>
                <th>送测原值</th>
              </tr>
            </thead>
            <tbody>
              {rule.inputs.map((k, i) => (
                <tr key={k.left}>
                  {sides.map((side) => (
                    <Cell key={side} name={k[side]} value={row.values[i][side]} />
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p>
          双侧同值按所有引用列的送测原值判断。双引号内保留前后空格，空串与无已测行分开显示。仅凭命中情况无法判断报错方或调整动机。
        </p>
      </div>
    </Overlay>
  )
}

function Cell({ name, value }: { name: string; value: string | null }) {
  return (
    <>
      <td>{name}</td>
      <td>
        <code>{raw(value)}</code>
      </td>
    </>
  )
}

function Coverage({ value: v, select }: { value: Review; select: (id: string) => void }) {
  return (
    <details className="qt-rules">
      <summary>
        核实规则口径和覆盖　{v.rules.length} 条可比　{v.excluded.length} 条未配对
      </summary>
      {v.excluded.length > 0 && (
        <div className="qa-warn">
          {v.excluded.map((r) => (
            <p key={r.id}>
              {r.id}　{r.why}
            </p>
          ))}
        </div>
      )}
      {v.scope && <p>{v.scope}</p>}
      <div className="qa-scroll">
        <table>
          <thead>
            <tr>
              <th>规则</th>
              <th>本次 / 基准列</th>
              <th>本次已检 / 跳过 / 命中</th>
              <th>基准已检 / 跳过 / 命中</th>
              <th>报文一致仍命中</th>
            </tr>
          </thead>
          <tbody>
            {v.rules.map((r) => (
              <tr key={r.id}>
                <td>
                  <button className="link" onClick={() => select(r.id)}>
                    {r.id}
                    <ChevronRight size={13} />
                  </button>{' '}
                  {checks[r.left.check]?.[0]} · {r.left.level}
                  <p>{r.left.message}</p>
                </td>
                <td>
                  {sides.map((s) => (
                    <div key={s}>
                      {r[s].field} {r[s].arg}
                    </div>
                  ))}
                </td>
                {sides.map((s) => {
                  const t = v.stats[s][r.id]
                  return <td key={s}>{[t.checked, t.skipped, t.failed].map(count).join(' / ')}</td>
                })}
                <td>{count(v.byRule[r.id]?.consistent)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  )
}

export function QualityTwinResult({
  project,
  value: v,
  load,
  visit,
  basis,
  pending,
  investigate,
  write,
}: Props & {
  investigate?: (v: import('./deltas').Origin) => void
  write: boolean
  pending: boolean
  load: (query: Query, page?: number) => void
}) {
  const [detail, open] = useState<Item>()
  const [query, edit] = useState(v.filters.q)
  const { totals: t, rows, filters: f } = v
  const pages = Math.max(1, Math.ceil(rows.total / rows.size))
  const [selected, pick] = useState<string[]>([])
  const selectable = (row: Item) =>
    !row.study && row.lc === 1 && row.rc === 1 && !['currency', 'ambiguous'].includes(row.kind)
  const pageKeys = Array.from(new Set(rows.items.filter(selectable).map((r) => r.k)))
  const launch = (keys: string[]) =>
    investigate?.({
      run: v.run,
      view: 'results',
      keys,
      quality: { id: v.left.id, peer: v.right.id, token: v.token },
    })
  const onPage = pageKeys.length > 0 && pageKeys.every((k) => selected.includes(k))
  const all = Array.from(new Set([...selected, ...pageKeys]))
  const filter = (patch: Partial<Query>, reset = false) => {
    pick([])
    const next = { ...(reset ? blank : f), ...patch }
    edit(next.q)
    load(next)
  }
  return (
    <div className="qa-stack" aria-busy={pending}>
      <div className="qt-sources">
        {sides.map((s) => {
          const a = v[s]
          return (
            <section key={s}>
              <div className="qa-bar">
                <b>
                  {label(s)} · {a.file}
                </b>
                <button type="button" className="link" onClick={() => visit(a.id)}>
                  查看{label(s)}测试 <ArrowUpRight size={14} />
                </button>
              </div>
              <p>
                {a.name} · R{a.revision}　{count(a.rows)} 行参检　{count(t[s + 'Hits'])} 项同口径命中
              </p>
              <small title={a.sha}>
                报文键 {a.wire.keys.join(' ＋ ')}　·　测试底稿 {a.sha.slice(0, 12)}
              </small>
            </section>
          )
        })}
      </div>
      <div className="qt-totals">
        {(
          [
            ['合并后核查项', 'items', {}],
            ['报文一致仍命中', 'consistent', { result: 'same' }],
            ['双侧同值命中', 'same', { part: 'same' }],
            ['仅本次命中', 'left', { part: 'left' }],
            ['仅基准命中', 'right', { part: 'right' }],
          ] as const
        ).map(([name, k, patch]) => (
          <button
            key={k}
            type="button"
            aria-pressed={(Object.keys(blank) as (keyof Query)[]).every(
              (key) => f[key] === { ...blank, ...patch }[key],
            )}
            disabled={pending}
            onClick={() => filter(patch, true)}
          >
            <span>{name}</span>
            <strong>{count(t[k])}</strong>
          </button>
        ))}
      </div>
      <p>
        同键同规则合并 {count(t.matched)}{' '}
        项。“报文一致仍命中”与其他分类有交集。跳过、范围外和未配对项均不计为通过。
      </p>
      <Coverage
        value={v}
        select={(id) => {
          if (!pending) filter({ rule: id }, true)
        }}
      />
      <form
        className="qt-filters"
        onSubmit={(e) => {
          e.preventDefault()
          if (!pending) filter({ q: query.trim() })
        }}
      >
        <select
          aria-label="核对规则"
          disabled={pending}
          value={f.rule}
          onChange={(e) => filter({ rule: e.target.value })}
        >
          <option value="">全部规则</option>
          {v.rules.map((r) => (
            <option key={r.id} value={r.id}>
              {r.id} · {r.left.field} · {checks[r.left.check]?.[0]}
            </option>
          ))}
        </select>
        <select
          aria-label="命中类型"
          disabled={pending}
          value={f.part}
          onChange={(e) => filter({ part: e.target.value })}
        >
          <option value="">全部命中类型</option>
          {Object.entries(v.labels).map(([k, s]) => (
            <option key={k} value={k}>
              {s} · {count(t[k])}
            </option>
          ))}
        </select>
        <select
          aria-label="报文结论"
          disabled={pending}
          value={f.result}
          onChange={(e) => filter({ result: e.target.value })}
        >
          <option value="">全部报文结论</option>
          <option value="same">一致</option>
          <option value="changed">差异或不可比</option>
        </select>
        <div className="qa-line">
          <input
            placeholder="按业务键搜索"
            aria-label="按业务键搜索"
            maxLength={128}
            disabled={pending}
            value={query}
            onChange={(e) => edit(e.target.value)}
          />
          <button type="submit" disabled={pending} aria-label="查找业务键" className="secondary">
            <Search size={15} />
          </button>
          <button type="button" disabled={pending} className="link" onClick={() => filter({}, true)}>
            <RotateCcw size={13} />
            重置
          </button>
        </div>
      </form>
      <div className="qa-line qt-range">
        <b>筛选结果 {count(rows.total)} 项</b>
        {f.q && <span>已查业务键　{f.q}</span>}
        {investigate && write && (
          <>
            <QualitySample project={project} value={v} busy={pending || !rows.total} launch={launch} />
            <button
              className="link"
              disabled={pending || !pageKeys.length || (!onPage && all.length > 300)}
              onClick={() => pick(onPage ? selected.filter((k) => !pageKeys.includes(k)) : all)}
            >
              {onPage ? '取消本页' : '选本页可调查键'}
            </button>
            {selected.length > 0 && (
              <button className="link" disabled={pending} onClick={() => pick([])}>
                清空选择
              </button>
            )}
            <button
              className="primary"
              disabled={pending || !selected.length}
              onClick={() => launch(selected)}
            >
              调查所选 · {selected.length} 键
            </button>
          </>
        )}
        <small>
          {write ? '同键纳入全部同口径命中，改筛选会清空选择' : '下方为检查列原值，可点开全部引用列'}
        </small>
      </div>
      {rows.total ? (
        <div className="qa-scroll qt-events" key={JSON.stringify(f) + rows.page}>
          <table>
            <thead>
              <tr>
                <th>报文业务键</th>
                <th>规则 · 检查列</th>
                <th>本次</th>
                <th>基准</th>
                <th>报文结论</th>
                <th>命中类型</th>
                <th>取证</th>
              </tr>
            </thead>
            <tbody>
              {rows.items.map((row) => {
                const rule = v.rules.find((r) => r.id === row.rule)!
                return (
                  <tr key={row.id}>
                    <td>
                      {investigate && write && selectable(row) && (
                        <input
                          type="checkbox"
                          aria-label={'选择调查 ' + row.k + ' ' + row.rule}
                          disabled={pending || (!selected.includes(row.k) && selected.length >= 300)}
                          checked={selected.includes(row.k)}
                          onChange={(e) =>
                            pick(
                              e.target.checked ? [...selected, row.k] : selected.filter((k) => k !== row.k),
                            )
                          }
                        />
                      )}
                      <code>{row.k}</code>
                    </td>
                    <td>
                      {row.rule} · {rule.left.field}
                      <p>{checks[rule.left.check]?.[0]}</p>
                    </td>
                    {sides.map((s) => (
                      <td key={s}>
                        <code>{raw(row.values[0][s])}</code>
                        <p className={s === 'left' ? (row.lh ? 'qt-hit' : '') : row.rh ? 'qt-hit' : ''}>
                          {mark(row, s)}
                        </p>
                      </td>
                    ))}
                    <td>{row.reason}</td>
                    <td>
                      <span className={'qa-tag ' + (['left', 'right'].includes(row.kind) ? 'bad' : 'watch')}>
                        {v.labels[row.kind]}
                      </span>
                    </td>
                    <td>
                      <button type="button" className="link" onClick={() => open(row)}>
                        <FileSearch size={14} />
                        核实依据
                      </button>
                      {investigate &&
                        (row.study ? (
                          <button
                            type="button"
                            className="link"
                            title={row.study.title + ' · ' + row.study.state}
                            onClick={() => investigate({ id: row.study!.id })}
                          >
                            已有调查
                          </button>
                        ) : write && selectable(row) ? (
                          <button
                            type="button"
                            className="link"
                            disabled={pending}
                            onClick={() => launch([row.k])}
                          >
                            调查此键
                          </button>
                        ) : null)}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="qa-note">当前条件下没有核查项。请同时检查两侧已检查数、跳过数和未配对的规则。</div>
      )}
      {pages > 1 && (
        <div className="qa-line">
          <button
            className="secondary"
            disabled={pending || rows.page === 1}
            onClick={() => load(f, rows.page - 1)}
          >
            上一页
          </button>
          <span>
            {rows.page} / {pages}
          </span>
          <button
            className="secondary"
            disabled={pending || rows.page >= pages}
            onClick={() => load(f, rows.page + 1)}
          >
            下一页
          </button>
          <form
            key={JSON.stringify(f) + rows.page}
            className="qa-line"
            onSubmit={(e) => {
              e.preventDefault()
              const page = Number(new FormData(e.currentTarget).get('page'))
              if (!pending && Number.isInteger(page) && page !== rows.page && page >= 1 && page <= pages)
                load(f, page)
            }}
          >
            <input
              type="number"
              min={1}
              max={pages}
              name="page"
              aria-label="跳至核查页"
              required
              disabled={pending}
              defaultValue={rows.page}
              style={{ width: 100 }}
            />
            <button className="secondary" disabled={pending}>
              跳页
            </button>
            <button
              type="button"
              className="link"
              disabled={pending || rows.page === pages}
              onClick={() => load(f, pages)}
            >
              末页
            </button>
          </form>
        </div>
      )}
      {detail && (
        <Proof project={project} row={detail} value={v} close={() => open(undefined)} basis={basis} />
      )}
    </div>
  )
}
