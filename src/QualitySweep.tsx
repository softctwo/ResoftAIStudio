import { useEffect, useState } from 'react'
import { ChevronLeft, ChevronRight, Search } from 'lucide-react'
import { count } from './batch'
import { Spinner } from './common'
import { qa, type CompositionAudit, type Detail } from './quality'
import { QualityTrace } from './QualityTrace'
import './quality-sweep.css'

const labels: Record<string, string> = {
  quiet: '两轮均无行异常',
  same: '送测值未变',
  stable: '各路小计也未变',
  offset: '有抵消',
  moved: '同键换源',
  held: '待核',
}
type Item = {
  id: number
  line: number
  prior: number
  rule: string
  field: string
  key: string[]
  flags: string[]
  reason?: string
  previous: string
  current: string
  unit: string
  changed: number
  paired: number
  net: string
  offset: string
}
type Info = { items: Item[]; total: number; page: number; size: number }

export function QualitySweep({
  project,
  run,
  audit,
}: {
  project: string
  run: Detail
  audit: CompositionAudit
}) {
  const [filter, select] = useState('')
  const [q, query] = useState('')
  const [field, target] = useState('')
  const [page, turn] = useState(1)
  const [error, fail] = useState('')
  const [data, set] = useState<Info>()
  const pages = data ? Math.ceil(data.total / data.size) : 0
  const uncovered = run.summary!.rows - audit.pairs
  const old = run.summary!.coverage.priorRows - audit.pairs
  useEffect(() => {
    let alive = true
    fail('')
    set(undefined)
    const timer = setTimeout(
      () => {
        qa<Info>(project, 'sweepRows', { id: run.id, page, filter, target: field, query: q })
          .then((r) => {
            if (alive) set(r)
          })
          .catch((e) => {
            if (alive) fail(e.message)
          })
      },
      q ? 225 : 0,
    )
    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [project, run.id, page, filter, field, q])
  return (
    <section className="qa-stack qsweep">
      <div className="qsweep-overview">
        <div>
          <small>对齐业务键</small>
          <strong>{count(audit.pairs)}</strong>
        </div>
        <div>
          <small>已核字段项</small>
          <strong>{count(audit.checked)}</strong>
        </div>
        <div>
          <small>有变动的业务键</small>
          <strong>{count(audit.affected)}</strong>
        </div>
        <div>
          <small>有变化的字段项</small>
          <strong>{count(audit.changes)}</strong>
        </div>
      </div>
      <p className="qa-note">
        只核对两轮都参检、唯一且对齐的业务键。上轮有 {count(old)} 行、本轮有 {count(uncovered)}{' '}
        行未配对。每键每个组合字段只计一次，变化标签可重叠。变动线索不计入规则异常。
      </p>
      <div className="qa-line qsweep-types">
        {[['', '全部'], ...Object.entries(labels)].map(([flag, label]) => (
          <button
            key={flag}
            aria-pressed={flag === filter}
            onClick={() => {
              select(flag)
              turn(1)
            }}
          >
            {label} <b>{count(flag ? audit.counts[flag] : audit.rows)}</b>
          </button>
        ))}
      </div>
      <div className="qa-bar">
        <div className="qa-line">
          <select
            aria-label="选择核对字段"
            value={field}
            onChange={(e) => {
              target(e.target.value)
              turn(1)
            }}
          >
            <option value="">全部组合字段</option>
            {Object.entries(audit.targets).map(([name, stat]) => (
              <option value={name} key={name}>
                {name} · {count(stat.changes)} 变动
              </option>
            ))}
          </select>
          <div className="qa-search">
            <Search size={14} />
            <input
              type="search"
              placeholder="按测试业务键查找"
              aria-label="按测试业务键查找"
              maxLength={128}
              value={q}
              onChange={(e) => {
                query(e.target.value)
                turn(1)
              }}
            />
          </div>
        </div>
        <small>键列　{run.config.plan.keys.join(' / ')}</small>
      </div>
      {error ? (
        <div className="form-error" role="alert">
          {error}
        </div>
      ) : !data ? (
        <Spinner />
      ) : !data.total ? (
        <p className="qa-nothing">
          {audit.rows
            ? '当前筛选没有匹配的核对项。'
            : audit.checked
              ? '已核范围内没有逐笔变动。'
              : '本轮没有可对照的业务键，请核实两轮范围。'}
        </p>
      ) : (
        <>
          <div className="qa-scroll">
            <table>
              <thead>
                <tr>
                  {['字段 / 测试业务键', '上轮 → 本轮', '组成变化', '核查线索', '操作'].map((k) => (
                    <th key={k}>{k}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.items.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <b>{r.field}</b>
                      <small>{r.key.join(' / ')}</small>
                    </td>
                    <td>
                      {r.previous || '留空'} → {r.current || '留空'} {r.unit}
                      <small>
                        原行 {r.prior} → {r.line}
                      </small>
                    </td>
                    <td>
                      {r.reason || (
                        <>
                          <b>
                            {count(r.changed)} / {count(r.paired)} 项
                          </b>
                          <small>
                            抵消 {r.offset} {r.unit} · 净变动 {r.net}
                          </small>
                        </>
                      )}
                    </td>
                    <td>
                      {r.flags.map((f) => (
                        <span key={f} className={f === 'offset' || f === 'held' ? 'attention' : ''}>
                          {labels[f]}
                        </span>
                      ))}
                      {!r.flags.length && '有变化'}
                    </td>
                    <td>
                      {r.reason ? (
                        <small>请分路核实原件</small>
                      ) : (
                        <QualityTrace
                          project={project}
                          id={run.id}
                          target={r.field}
                          selection={{ composition: r.id }}
                        />
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="qa-bar">
            <small>筛选到 {count(data.total)} 项 · 内部底稿含全部线索</small>
            <div className="qa-line">
              <button aria-label="上一页组成变化" disabled={page === 1} onClick={() => turn(page - 1)}>
                <ChevronLeft size={16} />
              </button>
              <small>
                {page} / {pages}
              </small>
              <button aria-label="下一页组成变化" disabled={page >= pages} onClick={() => turn(page + 1)}>
                <ChevronRight size={16} />
              </button>
            </div>
          </div>
        </>
      )}
    </section>
  )
}
