import { useState, useEffect } from 'react'
import { ArrowUpRight, FileSearch, Layers3, Search, Sparkles } from 'lucide-react'
import { DeltaQueue } from './DeltaQueue'
import { Spinner } from './common'
import { Pager } from './BatchRecords'
import { batchApi, keyLabel, amount, count, type ResultRow, type Batch } from './batch'
import { type Workspace, type Call, type Props, type Scope } from './deltas'

type Page = { items: ResultRow[]; total: number }
type Prior = Record<string, { id: string; state: string; title: string }>
export function Choose({
  db,
  props,
  call,
  initial,
  start,
  open,
  family,
}: {
  db: Workspace
  props: Props
  call: Call
  initial?: string
  start: (x: Scope) => void
  open: (id: string) => void
  family: (id: string) => void
}) {
  const [id, pick] = useState(initial || db.runs[0]?.id || '')
  const [choice, switchMode] = useState<'groups' | 'rows'>()
  const [view, show] = useState('results'),
    [filters, update] = useState({ q: '', reason: 'diff', page: 1 })
  const [term, write] = useState('')
  const [run, load] = useState<Batch>(),
    [page, put] = useState<Page>(),
    [seen, save] = useState<Prior>({})
  const [error, fail] = useState(''),
    [selected, select] = useState<string[]>([])
  const size = 25
  const head = db.runs.find((r) => r.id === id)
  const rows = view === 'rollups' ? head?.groupDiff : (head?.diff || 0) + (head?.removed || 0)
  const grouped = choice ? choice === 'groups' : (rows || 0) > 40
  const roll = view === 'rollups' && run?.mode === 'detail'
  useEffect(() => {
    let live = true
    if (!id) return
    load(undefined)
    fail('')
    batchApi<Batch>(props.project, 'detail', { id })
      .then((r) => {
        if (live) load(r)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [props.project, id])
  useEffect(() => {
    if (!id || grouped) return
    let live = true
    async function get() {
      put(undefined)
      fail('')
      try {
        const body = {
          id,
          view: filters.reason === '已移除' ? 'changes' : view,
          filter: filters.reason,
          q: filters.q,
          page: filters.page,
          size,
        }
        const result = await batchApi<Page>(props.project, 'records', body)
        const keys = result.items.map((r) => r.k)
        const known = keys.length
          ? await call<{ items: Prior }>('assigned', { run: id, view, keys })
          : { items: {} }
        if (live) {
          save(known.items)
          put(result)
        }
      } catch (e) {
        if (live) fail((e as Error).message)
      }
    }
    void get()
    return () => {
      live = false
    }
  }, [props.project, call, filters, id, view, grouped])
  function reset(v: string) {
    show(v)
    put(undefined)
    select([])
    write('')
    update({ q: '', reason: 'diff', page: 1 })
  }
  function refresh() {
    update({ ...filters, page: 1, q: term })
  }
  const available = page?.items.map((v) => v.k).filter((k) => !seen[k]) || []
  const checked = !!available.length && available.every((k) => selected.includes(k))
  const options =
    run && !roll
      ? [
          ...Object.keys(run.summary.reasons).filter((k) => !['一致', '容差内', '已移除'].includes(k)),
          ...(run.summary.changes['已移除'] ? ['已移除'] : []),
        ]
      : []
  return (
    <div className="mt-card dt-select">
      <header className="mt-card-head">
        <h2>
          <Layers3 size={17} />
          选择核对结果
        </h2>
        {!!head && (
          <div className="mt-tabs dq-switch">
            <button
              aria-pressed={!grouped}
              className={grouped ? '' : 'on'}
              onClick={() => switchMode('rows')}
            >
              逐项选择
            </button>
            <button
              aria-pressed={grouped}
              disabled={!!selected.length}
              title={selected.length ? '请先清空已选项' : ''}
              className={grouped ? 'on' : ''}
              onClick={() => switchMode('groups')}
            >
              按差异分组
            </button>
          </div>
        )}
        <button className="link" onClick={() => props.batch(id)}>
          打开交付批次
          <ArrowUpRight size={14} />
        </button>
      </header>
      {!db.runs.length ? (
        <div className="dt-empty">
          <FileSearch size={32} />
          <h3>先对照本次结果与历史基准</h3>
          <p>
            在交付批次中上传报表指标或明细文件，也可先运行合成演练。完成后在这里选择差异，核实原因并提交处置记录。
          </p>
          <button className="primary" onClick={() => props.batch()}>
            进入交付批次
          </button>
        </div>
      ) : (
        <>
          <div className="dt-bar">
            <label>
              含差异或移除项的批次
              <select
                value={id}
                onChange={(e) => {
                  pick(e.target.value)
                  reset('results')
                }}
              >
                {db.runs.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.demo ? '[演练] ' : ''}
                    {r.name} · {r.date} · V{r.revision} ·{' '}
                    {r.wire ? '报文' : r.mode === 'total' ? '指标' : '明细'} {r.reviewed}
                  </option>
                ))}
              </select>
            </label>
            {head && (
              <div className="mt-tabs">
                <button
                  className={roll ? '' : 'on'}
                  onClick={() => {
                    if (view !== 'results') reset('results')
                  }}
                >
                  {head.mode === 'total' ? '指标' : '明细'} {count(head.diff || 0)}
                </button>
                {!head.wire && head.mode === 'detail' && (
                  <button
                    disabled={!head.groupDiff}
                    className={roll ? 'on' : ''}
                    onClick={() => {
                      if (!roll) reset('rollups')
                    }}
                  >
                    汇总 {count(head.groupDiff)}
                  </button>
                )}
              </div>
            )}
            {run && (
              <button className="link" onClick={() => family(run.family)}>
                本系列调查
              </button>
            )}
          </div>
          {run && (
            <div className="dt-origin">
              <span>
                <b>本次</b>
                {run.docs.left.name}
              </span>
              <span>
                <b>基准</b>
                {run.docs.right.name}
              </span>
              <small>{run.scheme} · 按元核对</small>
            </div>
          )}
          {error && (
            <p role="alert" className="mt-alert">
              {error}
            </p>
          )}
          {head?.reviewed && (
            <div className="mt-caution">此版本已签收，只可查看既有记录。新调查请另建批次。</div>
          )}
          {grouped ? (
            run && run.id === id ? (
              <DeltaQueue key={id + view} run={run} call={call} view={view} start={start} open={open} />
            ) : (
              !error && <Spinner />
            )
          ) : (
            <>
              <div className="mt-subhead">
                <div className="mt-opts">
                  <label className="mt-search">
                    <Search size={14} />
                    <input
                      type="search"
                      value={term}
                      placeholder="业务键或分组值"
                      maxLength={160}
                      onChange={(e) => write(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') refresh()
                      }}
                    />
                  </label>
                  <select
                    aria-label="差异现象"
                    value={filters.reason}
                    onChange={(e) => update({ page: 1, reason: e.target.value, q: term })}
                  >
                    <option value="diff">全部差异</option>
                    {options.map((k) => (
                      <option key={k}>{k}</option>
                    ))}
                  </select>
                  <button className="secondary" onClick={refresh}>
                    查询
                  </button>
                </div>
                <div className="mt-opts">
                  <small>已选 {selected.length}/300 项</small>
                  {!!selected.length && (
                    <button className="link" onClick={() => select([])}>
                      清空
                    </button>
                  )}
                  <button
                    className="primary"
                    disabled={!selected.length || !run || !!head?.reviewed}
                    onClick={() => start({ run: id, view, keys: selected })}
                  >
                    <Sparkles size={14} />
                    研判差异
                  </button>
                </div>
              </div>
              {head?.removed && view === 'results' && filters.reason !== '已移除' ? (
                <button
                  className="link"
                  onClick={() => {
                    update({ reason: '已移除', page: 1, q: '' })
                    write('')
                  }}
                >
                  另有 {count(head.removed)} 项双方均已移除，单独核实
                </button>
              ) : null}
              {!error && !page ? (
                <Spinner />
              ) : (
                page &&
                run && (
                  <>
                    <div className="mt-scroll">
                      <table className="mt-table dt-pick">
                        <thead>
                          <tr>
                            <th>
                              <input
                                aria-label="选中本页未调查项"
                                type="checkbox"
                                checked={checked}
                                disabled={!available.length || !!head?.reviewed}
                                onChange={() =>
                                  select(
                                    checked
                                      ? selected.filter((k) => !available.includes(k))
                                      : [...new Set([...selected, ...available])].slice(0, 300),
                                  )
                                }
                              />
                            </th>
                            {[
                              roll || run.mode === 'total' ? '分组或指标' : '业务键',
                              '现象',
                              '本次',
                              '基准',
                              '差额',
                              '笔数',
                              '调查状态',
                            ].map((h) => (
                              <th key={h}>{h}</th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {page.items.map((r, i) => {
                            const done = seen[r.k],
                              on = selected.includes(r.k)
                            return (
                              <tr key={r.k} className={on ? 'active' : ''}>
                                <td>
                                  <input
                                    type="checkbox"
                                    aria-label={'选取差异 ' + (i + 1)}
                                    disabled={!!done || !!head?.reviewed || (!on && selected.length >= 300)}
                                    checked={on}
                                    onChange={() =>
                                      select(on ? selected.filter((k) => k !== r.k) : [...selected, r.k])
                                    }
                                  />
                                </td>
                                <td>
                                  <b>{keyLabel(r.key)}</b>
                                  {!roll && run.mode === 'detail' && !!r.group.length && (
                                    <small>{keyLabel(r.group)}</small>
                                  )}
                                </td>
                                <td>
                                  {r.reason}
                                  <small>{r.change}</small>
                                </td>
                                <td>{amount(r.lv)}</td>
                                <td>{amount(r.rv)}</td>
                                <td className={r.delta && r.delta !== '0' ? 'dt-difference' : ''}>
                                  {amount(r.delta)}
                                </td>
                                <td>
                                  {r.lc} / {r.rc}
                                </td>
                                <td>
                                  {done ? (
                                    <button className="link" title={done.title} onClick={() => open(done.id)}>
                                      {done.state}
                                      <ArrowUpRight size={13} />
                                    </button>
                                  ) : (
                                    <span className="dt-dim">未登记</span>
                                  )}
                                </td>
                              </tr>
                            )
                          })}
                        </tbody>
                      </table>
                    </div>
                    {!page.total && <p className="mt-empty">没有符合条件的差异记录。</p>}
                    <div className="mt-subhead">
                      <small>
                        共 {count(page.total)} 项 · 按绝对差额排序。原因或处置路径不同的记录应分开调查。
                      </small>
                      {!!page.total && (
                        <Pager
                          page={filters.page}
                          pages={Math.ceil(page.total / size)}
                          go={(n) => update({ ...filters, page: n })}
                        />
                      )}
                    </div>
                  </>
                )
              )}
            </>
          )}
        </>
      )}
    </div>
  )
}
