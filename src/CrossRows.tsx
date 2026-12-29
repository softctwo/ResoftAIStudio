import { useEffect, useState } from 'react'
import { ChevronLeft, ChevronRight, Search } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { cross, type Result, type Page, type RecordPage, type CrossRun } from './cross'
import { count } from './batch'
import { COL_PAGE, colRange } from './columnWindow'
import { ColPager } from './ColPager'

function Pages({ data, turn }: { data: Page<unknown>; turn: (n: number) => void }) {
  const pages = Math.ceil(data.total / data.size) || 1
  return (
    <div className="qa-bar">
      <small>
        共 {count(data.total)} 条 · 每页 {data.size} 条
      </small>
      <div className="qa-line">
        <button
          className="icon-btn"
          aria-label="上一页"
          disabled={data.page === 1}
          onClick={() => turn(data.page - 1)}
        >
          <ChevronLeft size={16} />
        </button>
        <span>
          {data.page} / {count(pages)}
        </span>
        <button
          className="icon-btn"
          aria-label="下一页"
          disabled={data.page >= pages}
          onClick={() => turn(data.page + 1)}
        >
          <ChevronRight size={16} />
        </button>
      </div>
    </div>
  )
}

function Inspect({
  project,
  run,
  row,
  close,
}: {
  project: string
  run: CrossRun
  row: Result
  close: () => void
}) {
  const plan = run.config.plan
  const rule = plan.rules.find((r) => r.id === row.rule)!
  const members = rule.terms!.flat().map(([, k]) => k)
  const metrics = members.map((id) => plan.metrics.find((m) => m.id === id)!)
  const sources = plan.sources.filter((s) => metrics.some((m) => m.source === s.id))
  const [src, choose] = useState(sources[0].id)
  const [metric, filter] = useState('')
  const [previous, before] = useState(false)
  const [page, turn] = useState(1)
  const [data, fill] = useState<RecordPage>()
  const [error, fail] = useState('')
  const [colPage, setColPage] = useState(0)
  useEffect(() => {
    let active = true
    fill(undefined)
    fail('')
    cross<RecordPage>(project, 'inspect', {
      id: run.id,
      g: row.g,
      rule: row.rule,
      src,
      metric,
      page,
      previous,
    })
      .then((r) => {
        if (active) fill(r)
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
    return () => {
      active = false
    }
  }, [project, run.id, row.g, row.rule, src, metric, page, previous])
  const swap = (k: string, m = '') => {
    choose(k)
    filter(m)
    turn(1)
  }
  const d = previous ? row.prior! : row
  return (
    <Overlay title="逐组核算与来源明细" size="qa-wizard" onClose={close}>
      <div className="qa qa-stack">
        <div className="qa-bar">
          <h2>
            {row.keys.join('　/　')}　·　{row.rule} {rule.message}
          </h2>
          <div className="qa-line">
            <span className="qa-tag">{row.change}</span>
            {row.prior && (
              <div className="qa-series">
                <button
                  className={previous ? '' : 'active'}
                  onClick={() => {
                    before(false)
                    turn(1)
                  }}
                >
                  本轮
                </button>
                <button
                  className={previous ? 'active' : ''}
                  onClick={() => {
                    before(true)
                    turn(1)
                  }}
                >
                  上一轮
                </button>
              </div>
            )}
          </div>
        </div>
        <div className="cr-equation">
          <div>
            <small>{rule.left}</small>
            <strong>{d.lv ?? '—'}</strong>
          </div>
          <b>{rule.operator}</b>
          <div>
            <small>{rule.right}</small>
            <strong>{d.rv ?? '—'}</strong>
          </div>
          <div>
            <small>左减右 · {rule.unit}</small>
            <strong>{d.delta ?? '无法计算'}</strong>
          </div>
          <div>
            <small>
              容差 {rule.tolerance} {rule.unit}
            </small>
            <b className={'qa-tag ' + (d.reason === '通过' ? 'ok' : 'bad')}>{d.reason}</b>
          </div>
        </div>
        <p>
          {rule.ref}
          {d.problem ? '　·　' + d.problem : ''}
        </p>
        {error ? (
          <div role="alert" className="form-error">
            {error}
          </div>
        ) : !data ? (
          <Spinner />
        ) : (
          <>
            <div className="qa-scroll">
              <table className="cr-terms">
                <thead>
                  <tr>
                    {['指标', '来源与取值', '筛选', '纳入行数', '无效', '折算结果', '操作'].map((h) => (
                      <th key={h}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {metrics.map((m) => {
                    const v = data.totals[m.id]
                    return (
                      <tr key={m.id} className={metric === m.id ? 'qa-target' : ''}>
                        <td>
                          <b>{m.id}</b>　{m.name}
                        </td>
                        <td>
                          {m.source} · {m.op} {m.field}（{m.unit}）
                        </td>
                        <td>{m.where ? m.where + ' ∈ ' + m.values : '全部行'}</td>
                        <td>{count(v.count)}</td>
                        <td>{count(v.invalid)}</td>
                        <td>
                          {v.issue ? (
                            <span className="qa-tag bad">{v.issue}</span>
                          ) : (
                            v.value + ' ' + rule.unit
                          )}
                        </td>
                        <td>
                          <button className="link" onClick={() => swap(m.source, m.id)}>
                            查看贡献 {m.id}
                          </button>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            <div className="qa-bar">
              <div className="qa-series">
                {sources.map((s) => (
                  <button key={s.id} className={src === s.id ? 'active' : ''} onClick={() => swap(s.id)}>
                    {s.id} · {s.name}
                  </button>
                ))}
              </div>
              {metric && (
                <div className="qa-line">
                  <span className="qa-chip">仅 {metric} 贡献行</span>
                  <button className="link" onClick={() => swap(src)}>
                    查看本组全部行
                  </button>
                </div>
              )}
            </div>
            <small>
              R{data.revision}　·　{data.name}　{data.source.sheet}　·　表头第 {data.source.header}{' '}
              行　·　金额贡献折算为元
            </small>
            {data.total ? (
              <div className="qa-scroll">
                <table className="cr-raw">
                  <thead>
                    <tr>
                      <th>源行</th>
                      <th>指标贡献</th>
                      {data.headers
                        .slice(colRange(data.headers.length, colPage).start, colRange(data.headers.length, colPage).end)
                        .map((h) => (
                        <th key={h}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((r) => (
                      <tr key={r.line}>
                        <td>{r.line}</td>
                        <td>
                          {Object.entries(r.matched).map(([k, v]) => (
                            <div key={k}>
                              <b>{k}</b>　{v ?? '无效值'}
                            </div>
                          ))}
                          {!Object.keys(r.matched).length && '未纳入'}
                        </td>
                        {r.cells
                          .slice(colRange(data.headers.length, colPage).start, colRange(data.headers.length, colPage).end)
                          .map((v, i) => (
                          <td key={colRange(data.headers.length, colPage).start + i}>{v}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="qa-note">
                {metric ? '没有匹配该指标的明细，请检查筛选条件或切回全部行。' : '本组在所选来源中没有记录。'}
              </div>
            )}
            <ColPager count={data.headers.length} page={colPage} size={COL_PAGE} onPage={setColPage} />
            <Pages data={data} turn={turn} />
          </>
        )}
      </div>
    </Overlay>
  )
}

export type Scope = { state?: string; reason?: string; change?: string; rule?: string }
export function CrossRows({ project, run, scope }: { project: string; run: CrossRun; scope: Scope }) {
  const [page, turn] = useState(1)
  const [data, fill] = useState<Page<Result>>()
  const [params, select] = useState<Scope>({ state: run.issues ? 'failed' : 'all', ...scope })
  const [q, search] = useState('')
  const [row, view] = useState<Result>()
  const [error, fail] = useState('')
  const [refresh, bump] = useState(0)
  const s = run.summary!
  const plan = run.config.plan
  useEffect(() => {
    let active = true
    fill(undefined)
    fail('')
    const id = setTimeout(
      () =>
        cross<Page<Result>>(project, 'rows', { id: run.id, ...params, page, q })
          .then((r) => {
            if (active) fill(r)
          })
          .catch((e) => {
            if (active) fail(e.message)
          }),
      q ? 200 : 0,
    )
    return () => {
      clearTimeout(id)
      active = false
    }
  }, [project, run.id, params, page, q, refresh])
  const change = (patch: Scope) => {
    select((v) => ({ ...v, ...patch }))
    turn(1)
  }
  return (
    <div className="qa-stack">
      <div className="qa-line qa-filter cr-filters">
        <select
          aria-label="分组状态"
          value={params.state}
          onChange={(e) => change({ state: e.target.value, reason: '', change: '' })}
        >
          <option value="all">全部核对</option>
          <option value="failed">仅异常</option>
          <option value="pass">仅通过</option>
        </select>
        <select
          aria-label="勾稽关系"
          value={params.rule || ''}
          onChange={(e) => change({ rule: e.target.value })}
        >
          <option value="">全部关系</option>
          {plan.rules.map((r) => (
            <option key={r.id} value={r.id}>
              {r.id} · {r.message}
            </option>
          ))}
        </select>
        <select
          aria-label="核对原因"
          value={params.reason || ''}
          onChange={(e) => change({ reason: e.target.value, state: 'all' })}
        >
          <option value="">全部结果</option>
          {Object.keys(s.reasons).map((r) => (
            <option key={r}>{r}</option>
          ))}
        </select>
        {run.parent && (
          <select
            aria-label="复测变化"
            value={params.change || ''}
            onChange={(e) => change({ change: e.target.value, state: 'all' })}
          >
            <option value="">全部变化</option>
            {Object.keys(s.changes).map((k) => (
              <option key={k}>{k}</option>
            ))}
          </select>
        )}
        <div className="qa-search">
          <Search size={15} />
          <input
            value={q}
            onChange={(e) => {
              search(e.target.value)
              turn(1)
            }}
            maxLength={128}
            placeholder="搜索机构或币种"
          />
        </div>
      </div>
      {error ? (
        <div className="form-error">
          {error}{' '}
          <button className="link" onClick={() => bump((v) => v + 1)}>
            重试
          </button>
        </div>
      ) : !data ? (
        <Spinner />
      ) : data.total ? (
        <>
          <div className="qa-scroll">
            <table className="cr-groups">
              <thead>
                <tr>
                  {[
                    ...plan.keys!,
                    '关系',
                    '左值',
                    '右值',
                    '差额',
                    '结果',
                    run.parent ? '本轮变化' : '初检',
                    '核算',
                  ].map((h, i) => (
                    <th key={i}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.items.map((r) => {
                  const rule = plan.rules.find((x) => x.id === r.rule)!
                  return (
                    <tr key={r.rule + r.g}>
                      {r.keys.map((k, i) => (
                        <td key={i}>{k}</td>
                      ))}
                      <td title={rule.field}>
                        <b>{r.rule}</b>　{rule.unit}
                      </td>
                      <td>{r.lv ?? '—'}</td>
                      <td>{r.rv ?? '—'}</td>
                      <td>{r.delta ?? '—'}</td>
                      <td>
                        <span className={'qa-tag ' + (r.flag ? 'bad' : 'ok')} title={r.problem}>
                          {r.reason}
                        </span>
                      </td>
                      <td>{r.change}</td>
                      <td>
                        <button className="link" onClick={() => view(r)}>
                          追溯源行 <ChevronRight size={14} />
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <Pages data={data} turn={turn} />
        </>
      ) : (
        <p className="qa-nothing">没有匹配的维度组</p>
      )}
      {row && <Inspect project={project} run={run} row={row} close={() => view(undefined)} />}
    </div>
  )
}
