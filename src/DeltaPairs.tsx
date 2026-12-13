import { useState } from 'react'
import { ArrowLeft, ArrowRight, Search } from 'lucide-react'
import { Spinner } from './common'
import { Pager } from './BatchRecords'
import { count } from './batch'
import { usePage } from './delta-page'
import type { Call } from './deltas'

export type Transition = { left: string; right: string; stamp: string }
type Change = Transition & { n: number; split: number; merge: number; hint: string }
type Matrix = {
  combinations: number
  population: number
  missing: number
  splits: number
  merges: number
  currentKinds: number
  baselineKinds: number
  total: number
  matched: number
  items: Change[]
}
const relations = [
  ['all', '全部关系'],
  ['split', '同一基准对应多值'],
  ['merge', '多个基准对应同一本次值'],
  ['missing', '一侧或双方为空串'],
]
const size = 10

export function PairValue({ v }: { v: string }) {
  return (
    <code className="dp-value" title={JSON.stringify(v)}>
      {v ? JSON.stringify(v) : '"" 空串'}
    </code>
  )
}

export function PairPicker({
  call,
  body,
  choose,
  title,
  scope,
}: {
  call: Call
  body: object
  choose: (item?: Transition) => void
  title: string
  scope: string
}) {
  const [filters, set] = useState({ q: '', relation: 'all', page: 1 })
  const [term, write] = useState('')
  const find = () => set({ ...filters, q: term.trim(), page: 1 })
  const { value: d, error, retry } = usePage<Matrix>(call, 'patternPairs', { ...body, ...filters, size })
  return (
    <section className="dq-group dp-matrix">
      <div className="mt-subhead">
        <div className="mt-opts">
          <button className="link" onClick={() => choose()}>
            <ArrowLeft size={14} />
            返回组内记录
          </button>
          <b>{title}</b>
          <small>{scope}</small>
        </div>
        {d && (
          <strong>
            {count(d.population)} 项 · {count(d.combinations)} 种取值组合
          </strong>
        )}
      </div>
      <div className="dq-note">
        只统计所选差异组内当前进度和金额方向的业务键。请对照两期码表、适用条件和生效日期。同一记录在此列只计一次，未参与比对的记录不在范围内。
      </div>
      {d && (
        <div className="dp-metrics">
          <span>
            基准取值 <b>{count(d.baselineKinds)}</b> 种
          </span>
          <span>
            本次取值 <b>{count(d.currentKinds)}</b> 种
          </span>
          <span>
            对应多个本次值的基准值 <b>{count(d.splits)}</b> 种
          </span>
          <span>
            对应多个基准值的本次值 <b>{count(d.merges)}</b> 种
          </span>
          <span>
            含空串 <b>{count(d.missing)}</b> 项
          </span>
        </div>
      )}
      <div className="mt-subhead">
        <div className="mt-opts">
          <label className="mt-search">
            <Search size={14} />
            <input
              aria-label="搜索两侧原值"
              placeholder="基准或本次值"
              type="search"
              maxLength={120}
              value={term}
              onChange={(e) => write(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') find()
              }}
            />
          </label>
          <select
            aria-label="取值关系"
            value={filters.relation}
            onChange={(e) => set({ q: term.trim(), relation: e.target.value, page: 1 })}
          >
            {relations.map(([k, t]) => (
              <option key={k} value={k}>
                {t}
              </option>
            ))}
          </select>
          <button className="secondary" onClick={find}>
            查询取值
          </button>
        </div>
        {d && (
          <small>
            筛选后 {count(d.matched)} 项 · {count(d.total)} 种组合
          </small>
        )}
      </div>
      {error ? (
        <div className="mt-alert" role="alert">
          {error}　
          <button className="link" onClick={retry}>
            重新统计
          </button>
        </div>
      ) : !d ? (
        <Spinner />
      ) : (
        <>
          {!!d.items.length && (
            <div className="mt-scroll">
              <table className="mt-table dp-values">
                <thead>
                  <tr>
                    <th>基准值</th>
                    <th>本次值</th>
                    <th>项数 / 占组内比例</th>
                    <th>核实线索</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {d.items.map((p) => {
                    const rate = (p.n / d.population) * 100
                    return (
                      <tr key={p.stamp}>
                        <td>
                          <PairValue v={p.right} />
                          {p.split > 1 && <small>对应 {count(p.split)} 种本次值</small>}
                        </td>
                        <td>
                          <PairValue v={p.left} />
                          {p.merge > 1 && <small>对应 {count(p.merge)} 种基准值</small>}
                        </td>
                        <td>
                          <b>{count(p.n)}</b>　{rate < 0.1 ? '<0.1' : rate.toFixed(1)}%
                          <div className="dp-share">
                            <span style={{ width: rate + '%' }} />
                          </div>
                        </td>
                        <td>{p.hint}</td>
                        <td>
                          <button
                            className="link"
                            onClick={() => choose({ stamp: p.stamp, left: p.left, right: p.right })}
                          >
                            查看这 {count(p.n)} 项<ArrowRight size={14} />
                          </button>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
          {!d.items.length && <p className="mt-empty">没有符合条件的取值组合。</p>}
          <div className="mt-subhead">
            <small className="dq-note">
              左侧为基准，右侧为本次。占比与对应关系按上方范围计算，不随值搜索变化。请结合原始凭据认定原因。
            </small>
            {d.total > size && (
              <Pager
                page={filters.page}
                pages={Math.ceil(d.total / size)}
                go={(page) => set({ ...filters, page })}
              />
            )}
          </div>
        </>
      )}
    </section>
  )
}
