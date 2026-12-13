import { useState } from 'react'
import { Search } from 'lucide-react'
import { labels } from './deltas'
import { keyLabel, count } from './batch'
import type { Role } from './delta-lookup'
import './delta-bundle.css'

type Column = { amount: string; unit: string }
export type Picks = Partial<Record<Role, Column>>
type Cell = {
  status: string
  value?: string
  raw?: string
  observed?: string
  prior?: string
  skip?: boolean
  valid?: boolean
}
type Amounts = {
  current: string | null
  past: string | null
  expected: string | null
  manual: string | null
  balanced: boolean
  signals: string[]
}
type Entry = {
  ref: string
  key: string[]
  currency: string
  lv: string | null
  rv: string | null
  lines: number[]
  hits: number
  cells: Record<Role, Cell>
  ready: boolean
  errors: string[]
  math: Amounts | null
}
export type Combination = {
  token: string
  stats: { read: number; empty: number; outside: number; filtered: number }
  statuses: Record<string, number>
  signals: Record<string, number>
  roles: Role[]
  columns: Record<Role, Column>
  rows: Entry[]
  name: string
  sha: string
}

const hints: Record<Role, string[]> = {
  base: ['独立复算底数', '独立底数', '源账底数', '账内底数', 'base', 'baseamount'],
  ledger: ['账外应计净额', '账外净额', '台账净额', '台帐净额', 'ledger', 'ledgeramount'],
  scope: ['口径增减', '口径增减额', '口径调整额', 'scope', 'scopeamount'],
  before: [
    '历史调前值',
    '历史调整前金额',
    '调前金额',
    '调前值',
    'before',
    'beforeadjustment',
    'beforeamount',
  ],
}
const units = ['分', '元', '千元', '万元', '亿元']
const suffixes: Record<string, string> = {
  亿元: '亿元',
  万元: '万元',
  千元: '千元',
  元: '元',
  分: '分',
  yuan: '元',
  fen: '分',
}
function candidate(header: string) {
  const key = header
    .trim()
    .toLowerCase()
    .replace(/[\s_（）()/-]/g, '')
  const suffix = Object.keys(suffixes).find((u) => key.endsWith(u))
  return {
    name: suffix ? key.slice(0, -suffix.length) : key,
    amount: header,
    unit: suffix ? suffixes[suffix] : '',
  }
}
export function suggestColumns(free: Role[], headers: string[]): Picks {
  const available = headers.map(candidate)
  const result: Picks = {}
  for (const k of free) {
    const cols = available.filter((v) => hints[k].includes(v.name))
    if (cols.length === 1) result[k] = { amount: cols[0].amount, unit: cols[0].unit }
  }
  return result
}

export function bindable(picks: Picks) {
  const values = Object.values(picks)
  return (
    values.length >= 2 &&
    values.every((x) => !!x.amount && !!x.unit) &&
    new Set(values.map((x) => x.amount)).size === values.length
  )
}

export function Columns({
  free,
  picks,
  choose,
  headers,
}: {
  free: Role[]
  headers: string[]
  picks: Picks
  choose: (p: Picks) => void
}) {
  const values = Object.values(picks)
  const duplicate = values.length !== new Set(values.map((x) => x.amount)).size
  return (
    <div className="du-picks">
      <div className="dl-row">
        <b>同一份逐笔快照 · 已选 {values.length} 列</b>
        <small>至少选两列。建议来自列名，单位不明时请补充。流水汇总需按项目单列核实。</small>
      </div>
      <div className="du-grid">
        {free.map((k) => {
          const col = picks[k]
          return (
            <div className="du-col" key={k}>
              <label>
                {labels[k]}
                <select
                  aria-label={labels[k] + '金额列'}
                  value={col?.amount || ''}
                  onChange={(e) => {
                    const amount = e.target.value
                    const next = { ...picks }
                    if (amount) next[k] = { amount, unit: candidate(amount).unit }
                    else delete next[k]
                    choose(next)
                  }}
                >
                  <option value="">本次不取</option>
                  {headers.map((h) => (
                    <option key={h}>{h}</option>
                  ))}
                </select>
              </label>
              <label>
                原单位
                <select
                  aria-label={labels[k] + '单位'}
                  disabled={!col}
                  value={col?.unit || ''}
                  onChange={(e) => {
                    if (col) choose({ ...picks, [k]: { ...col, unit: e.target.value } })
                  }}
                >
                  <option value="">请选择</option>
                  {units.map((v) => (
                    <option key={v}>{v}</option>
                  ))}
                </select>
              </label>
            </div>
          )
        })}
      </div>
      {duplicate && (
        <span role="alert" className="dl-risk">
          不同项目用了相同金额列，请重新选择。
        </span>
      )}
      <small>独立底数须明确是否已含台账金额。空值保留待核，口径扣减须带负号。</small>
    </div>
  )
}

function Money({ cell }: { cell: Cell }) {
  if (cell.skip) return <small>无历史侧 · 跳过</small>
  return (
    <>
      <b className={cell.valid ? '' : 'dl-risk'}>{cell.value ?? cell.observed ?? '—'}</b>
      {cell.raw !== undefined && cell.raw !== cell.value && <small>原值 {cell.raw}</small>}
      {!cell.valid && <small className="dl-risk">{cell.status}</small>}
      {!!cell.prior && <small>原填 {cell.prior}</small>}
    </>
  )
}

export function BundleTable({
  result,
  ids,
  choose,
}: {
  result: Combination
  ids: string[]
  choose: (a: string[]) => void
}) {
  const [scope, filter] = useState('全部')
  const [q, find] = useState('')
  const [tag, signal] = useState('')
  const set = new Set(ids)
  const selected = result.rows.filter((r) => set.has(r.ref))
  const { stats, statuses } = result
  const rows = result.rows.filter(
    (r) =>
      (!tag || r.math?.signals.includes(tag)) &&
      (scope === '全部' || (scope === '已选' ? set.has(r.ref) : scope === '可带入' ? r.ready : !r.ready)) &&
      [r.ref, ...r.key, ...r.errors, ...(r.math?.signals || [])]
        .join(' ')
        .toLowerCase()
        .includes(q.trim().toLowerCase()),
  )
  const add = rows.filter((r) => r.ready && !set.has(r.ref))
  return (
    <>
      <div>
        <div className="dl-row">
          <b>
            {result.name} · {result.sha.slice(0, 12)}
          </b>
          <span>
            共读 {count(stats.read)} 行 · 范围外 {count(stats.outside)} · 空键 {count(stats.empty)} ·
            已排除其他有效日期 {count(stats.filtered)}
          </span>
        </div>
        <small>按整笔带入。任一适用列有冲突或无效时保留待核。没有历史侧金额的业务键跳过调前值。</small>
      </div>
      <div className="dl-filters">
        {['全部', '可带入', '需核实', '已选'].map((v) => (
          <button
            key={v}
            aria-pressed={scope === v}
            onClick={() => {
              filter(v)
              signal('')
            }}
          >
            {v} {v === '全部' ? result.rows.length : v === '已选' ? ids.length : statuses[v] || 0}
          </button>
        ))}
        <select
          className="du-signal"
          aria-label="按核查线索筛选"
          value={tag}
          onChange={(e) => signal(e.target.value)}
        >
          <option value="">全部核查线索</option>
          {Object.entries(result.signals).map(([k, n]) => (
            <option value={k} key={k}>
              {k} · {n}
            </option>
          ))}
        </select>
      </div>
      <div className="dl-row du-tools">
        <label className="dl-search">
          <Search size={14} />
          <input
            type="search"
            aria-label="多列底稿检索"
            placeholder="业务键、异常、核查线索"
            value={q}
            onChange={(e) => find(e.target.value)}
          />
        </label>
        <button
          className="link"
          disabled={!add.length}
          onClick={() => choose([...ids, ...add.map((r) => r.ref)])}
        >
          选入可带回 {add.length} 笔
        </button>
        <button className="link" disabled={!ids.length} onClick={() => choose([])}>
          清空选择
        </button>
        <span>
          已选 {ids.length} 笔 ·{' '}
          {selected.reduce((n, r) => n + Object.values(r.cells).filter((x) => x.valid).length, 0)} 个金额
        </span>
      </div>
      <div className="mt-scroll dl-table du-table">
        <table className="mt-table">
          <thead>
            <tr>
              <th>选择</th>
              <th>业务键 / 原行</th>
              <th>本次 / 基准</th>
              {result.roles.map((k) => (
                <th key={k}>
                  {labels[k]}
                  <small>
                    {result.columns[k].amount} · {result.columns[k].unit}
                  </small>
                </th>
              ))}
              <th>应计值 / 核查线索</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.ref} className={set.has(r.ref) ? 'du-on' : ''}>
                <td>
                  <input
                    type="checkbox"
                    disabled={!r.ready}
                    checked={set.has(r.ref)}
                    aria-label={'带回 ' + keyLabel(r.key)}
                    onChange={(e) =>
                      choose(e.target.checked ? [...ids, r.ref] : ids.filter((k) => k !== r.ref))
                    }
                  />
                </td>
                <td>
                  <b>{keyLabel(r.key)}</b>
                  <small>
                    {r.currency} · {r.lines.length ? '第 ' + r.lines.join('、') + ' 行' : '无原行'}
                    {r.hits > r.lines.length ? ' 等 ' + r.hits + ' 行' : ''}
                  </small>
                </td>
                <td>
                  {r.lv ?? '缺失'}
                  <small>{r.rv ?? '缺失'}</small>
                </td>
                {result.roles.map((k) => (
                  <td key={k}>
                    <Money cell={r.cells[k]} />
                  </td>
                ))}
                <td>
                  {r.math ? (
                    <>
                      <b>应计 {r.math.expected ?? '待核'}</b>
                      <small>{r.math.signals.join(' · ') || '待核实'}</small>
                      <small>
                        本次偏差 {r.math.current ?? '—'}　历史偏差 {r.math.past ?? '—'}　调前减报送{' '}
                        {r.math.manual ?? '—'}
                      </small>
                    </>
                  ) : (
                    <span className="dl-risk">{r.errors.join('，')}</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!rows.length && <p>暂无匹配记录。</p>}
      </div>
      <small>
        金额统一按元展示，列标题注明底稿单位。各线索会交叉，不能据此判断调整动机。已选项跨筛选保留。
      </small>
    </>
  )
}
