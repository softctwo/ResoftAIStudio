import { useEffect, useState } from 'react'
import {
  ArrowRight,
  CalendarRange,
  Check,
  CircleAlert,
  CircleDashed,
  Download,
  FileSpreadsheet,
  History,
  Info,
  ListChecks,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  TriangleAlert,
} from 'lucide-react'
import { useAccess } from './Access'
import { Spinner } from './common'
import { request, type DeskProps } from './dossier'
import {
  scopeDownload,
  progress,
  tint,
  revise,
  actions,
  type Action,
  type Desk,
  type Register,
  type Row,
} from './reportScope'
import ScopePlan, { PlanVersions } from './ScopePlan'
import { ScopeDetail } from './ScopeDetail'
import ScopeReview from './ScopeReview'
import './scope.css'

type Layer =
  | { screen: 'plan'; edit?: number }
  | { screen: 'versions' }
  | { screen: 'detail'; row: Row; first: string }
  | { screen: 'review'; rows: Row[]; act: Action | 'Assist' }
const states = ['待补齐', '受阻', '待重核', '待提交', '待复核', '已核验', '已退回']
const incomplete = (s: string) => !['已关联', '已说明'].includes(s)
const label = (n: number | undefined) => (n || 0).toLocaleString('zh-CN')
const allReady = (rows: Row[], fn: (r: Row) => boolean) =>
  !!rows.length && rows.length <= 200 && rows.every(fn)

function CellIcon({ state }: { state: string }) {
  return state === '已关联' ? (
    <Check size={16} strokeWidth={2.6} />
  ) : state === '已说明' ? (
    <Info size={15} />
  ) : state === '待重核' ? (
    <RefreshCw size={14} />
  ) : state === '受阻' ? (
    <CircleAlert size={15} />
  ) : state === '需说明' ? (
    <TriangleAlert size={15} />
  ) : (
    <CircleDashed size={14} />
  )
}

function Content({
  props,
  data,
  reload,
  selectDate,
  handover,
}: {
  props: DeskProps
  data: Register
  reload: () => void
  selectDate: (s: string) => void
  handover: () => void
}) {
  const a = useAccess()
  const [date, period] = useState(data.date)
  const target = props.register?.split(':')[1] || ''
  const [layer, overlay] = useState<Layer | undefined>(() => {
    const row = data.rows.find((r) => r.id === target)
    if (row) return { screen: 'detail', row, first: '' }
  })
  const [choices, select] = useState<string[]>([])
  const [q, filter] = useState('')
  const [stage, narrow] = useState(data.labels[target] ? target : '')
  const [status, show] = useState('')
  const [owner, assign] = useState('')
  const [page, go] = useState(0)
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const s = data.summary,
    stages = Object.entries(data.labels)
  const selected = data.rows.filter((r) => choices.includes(r.id))
  const owners = [...new Set(data.rows.map((r) => r.owner))]
  const found = data.rows.filter(
    (r) =>
      (!status ||
        (status === '逾期' ? r.late : status === '待核验' ? r.state !== '已核验' : r.state === status)) &&
      (!owner || owner === r.owner) &&
      (!stage || (r.cells[stage] && incomplete(r.cells[stage].state))) &&
      [r.title, r.code, r.regime, r.unit, r.owner].join(' ').toLowerCase().includes(q.trim().toLowerCase()),
  )
  const visible = found.slice(page * 40, page * 40 + 40)
  const assistant = selected.length ? selected : found.length <= 200 ? found : visible
  const board: Desk = {
    ...props,
    data,
    close: () => overlay(undefined),
    refresh: (msg) => {
      overlay(undefined)
      props.message(msg)
      reload()
    },
    handover,
  }
  const active = !!data.version
  async function download(template = false) {
    wait(true)
    fail('')
    try {
      await scopeDownload(props.project, data, template, props.actor)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  function details(row: Row, first = '') {
    overlay({ screen: 'detail', row, first })
  }
  function review(act: Action | 'Assist') {
    overlay({ screen: 'review', act, rows: act === 'Assist' ? assistant : selected })
  }
  function clear() {
    filter('')
    narrow('')
    assign('')
    show('')
    go(0)
  }
  const waiting = allReady(selected, (r) => r.state === '待复核')
  const submittable = allReady(selected, (r) => r.ready && !['待复核', '已核验'].includes(r.state))
  const passed = allReady(selected, (r) => r.state === '已核验')
  const edit = a.can('schedule')
  return (
    <div className="bw sr-desk">
      <div className="sr-title">
        <div className="sr-line">
          <CalendarRange size={16} />
          <label>
            报告日
            <input aria-label="报告日" type="date" value={date} onChange={(e) => period(e.target.value)} />
          </label>
          {date !== data.date ? (
            <button className="secondary" disabled={!date} onClick={() => selectDate(date)}>
              前往该期
            </button>
          ) : (
            active && (
              <button className="link" onClick={() => overlay({ screen: 'versions' })}>
                <History size={14} />
                清单 V{data.version}
              </button>
            )
          )}
          {data.periods.length > 0 && (
            <select
              aria-label="切换报告期"
              value={data.periods.some((p) => p.period === data.date) ? data.date : ''}
              onChange={(e) => selectDate(e.target.value)}
            >
              {!active && (
                <option value="" disabled>
                  往期清单
                </option>
              )}
              {data.periods.map((p) => (
                <option key={p.period} value={p.period}>
                  {p.period} · {p.n} 张
                </option>
              ))}
            </select>
          )}
          <button className="icon-btn" title="刷新报表范围" onClick={reload}>
            <RefreshCw size={14} />
          </button>
        </div>
        <div className="sr-line">
          {active && a.can('analysis') && (
            <button
              className="secondary"
              disabled={busy || !assistant.length || assistant.length > 200}
              onClick={() => review('Assist')}
            >
              <Sparkles size={15} />
              缺口研判
            </button>
          )}
          {active && a.can('internal') && (
            <button className="secondary" disabled={busy} onClick={() => download()}>
              <Download size={14} />
              导出进度
            </button>
          )}
          {active && edit && (
            <button className="primary" disabled={busy} onClick={() => overlay({ screen: 'plan' })}>
              <FileSpreadsheet size={14} />
              维护清单
            </button>
          )}
        </div>
      </div>
      {!!error && (
        <div role="alert" className="bw-error">
          {error}
        </div>
      )}
      {date !== data.date && (
        <div className="sr-warning">当前显示 {data.date} 的记录，请点击「前往该期」切换。</div>
      )}
      {!active ? (
        <div className="sr-empty">
          <ListChecks size={36} strokeWidth={1.5} />
          <h3>建立 {data.date} 的报表范围</h3>
          <p>
            一行对应一个制度、报表和机构口径。先确认应做的环节、负责人和计划完成日，再关联本期的访谈、取数设计、规则和测试结果。
          </p>
          <div className="sr-line">
            <button disabled={busy} className="secondary" onClick={() => download(true)}>
              <Download size={15} />
              下载范围模板
            </button>
            {edit ? (
              <button className="primary" onClick={() => overlay({ screen: 'plan' })}>
                <Plus size={16} />
                建立范围清单
              </button>
            ) : (
              <small>请由项目负责人建立清单。</small>
            )}
          </div>
        </div>
      ) : (
        <>
          <div className="sr-summary">
            <button onClick={clear}>
              <span>报表与接口</span>
              <strong>{label(s.total)}</strong>
              <small>{owners.length} 位负责人</small>
            </button>
            <button
              onClick={() => {
                clear()
                show('待核验')
              }}
            >
              <span>适用环节齐备率</span>
              <strong>{progress(s.done, s.tasks)}%</strong>
              <small>
                {label(s.done)} / {label(s.tasks)} 个环节
              </small>
              <div className="sr-meter">
                <i style={{ width: progress(s.done, s.tasks) + '%' }} />
              </div>
            </button>
            <button
              onClick={() => {
                clear()
                show('待复核')
              }}
            >
              <span>待复核</span>
              <strong>{label(s['待复核'])}</strong>
              <small>{label(s['待提交'])} 张待提交</small>
            </button>
            <button
              className={s.late ? 'late' : ''}
              onClick={() => {
                clear()
                show('逾期')
              }}
            >
              <span>已逾期</span>
              <strong>{label(s.late)}</strong>
              <small>截至 {data.today}</small>
            </button>
            <button
              onClick={() => {
                clear()
                show('已核验')
              }}
              className="sr-passed"
            >
              <span>独立核验</span>
              <strong>
                {label(s['已核验'])} <em>/ {label(s.total)}</em>
              </strong>
              <small>按报表口径计数</small>
            </button>
          </div>
          <div className="sr-filters">
            <div className="sr-find">
              <Search size={15} />
              <input
                placeholder="搜报表、制度、机构"
                value={q}
                onChange={(e) => {
                  filter(e.target.value)
                  go(0)
                }}
              />
            </div>
            <select
              aria-label="负责人筛选"
              value={owner}
              onChange={(e) => {
                assign(e.target.value)
                go(0)
              }}
            >
              <option value="">全部负责人</option>
              {owners.map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
            <select
              aria-label="核验状态筛选"
              value={status}
              onChange={(e) => {
                show(e.target.value)
                go(0)
              }}
            >
              <option value="">全部状态</option>
              {[...states, '逾期', '待核验'].map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
            <select
              aria-label="筛选环节缺口"
              value={stage}
              onChange={(e) => {
                narrow(e.target.value)
                go(0)
              }}
            >
              <option value="">全部环节</option>
              {stages.map(([k, v]) => (
                <option key={k} value={k}>
                  {v}缺口 · {(data.stages[k].total || 0) - (data.stages[k].done || 0)}
                </option>
              ))}
            </select>
            {(q || owner || stage || status) && (
              <button className="link" onClick={clear}>
                重置
              </button>
            )}
            <small>共 {label(found.length)} 张</small>
            <button className="link" onClick={handover}>
              进入交接清单
              <ArrowRight size={13} />
            </button>
          </div>
          {selected.length > 0 && (
            <div className="sr-bulk">
              <b>已选 {selected.length} 张</b>
              <button className="link" onClick={() => select([])}>
                清空选择
              </button>
              {selected.length > 200 ? (
                <small>每次最多 200 张，请缩小选择范围。</small>
              ) : (
                <>
                  {a.can('analysis') && (
                    <button className="secondary" onClick={() => review('Submit')} disabled={!submittable}>
                      {actions.Submit}
                    </button>
                  )}
                  {a.can('accept') && waiting && (
                    <>
                      <button className="secondary" onClick={() => review('Return')}>
                        {actions.Return}
                      </button>
                      <button className="primary" onClick={() => review('Sign')}>
                        {actions.Sign}
                      </button>
                    </>
                  )}
                  {a.can('accept') && passed && (
                    <button className="secondary" onClick={() => review('Reopen')}>
                      {actions.Reopen}
                    </button>
                  )}
                  {!submittable && !waiting && !passed && (
                    <small>请点击环节核实缺口，按相同状态选择后办理。</small>
                  )}
                </>
              )}
            </div>
          )}
          <div className="sr-grid-scroll">
            <table className="sr-grid">
              <thead>
                <tr>
                  <th>
                    <input
                      type="checkbox"
                      aria-label="勾选本页报表"
                      disabled={!visible.length}
                      checked={!!visible.length && visible.every((r) => choices.includes(r.id))}
                      onChange={(e) => select(revise(visible, choices, e.target.checked))}
                    />
                  </th>
                  <th>
                    报表与口径<small>制度 · 机构</small>
                  </th>
                  <th>
                    负责人<small>计划完成</small>
                  </th>
                  {stages.map(([k, v]) => (
                    <th key={k}>
                      <button
                        title={'筛选' + v + '未齐备的报表'}
                        className={stage === k ? 'picked' : ''}
                        onClick={() => {
                          narrow(k === stage ? '' : k)
                          go(0)
                        }}
                      >
                        {v}
                        <small>
                          {data.stages[k].done || 0} / {data.stages[k].total || 0}
                        </small>
                      </button>
                    </th>
                  ))}
                  <th>
                    核验状态<small>齐备 / 适用</small>
                  </th>
                </tr>
              </thead>
              <tbody>
                {visible.map((r) => (
                  <tr key={r.id} className={choices.includes(r.id) ? 'on' : ''}>
                    <td>
                      <input
                        type="checkbox"
                        aria-label={'勾选 ' + r.code + ' ' + r.unit}
                        checked={choices.includes(r.id)}
                        onChange={(e) => select(revise([r], choices, e.target.checked))}
                      />
                    </td>
                    <td>
                      <button
                        className="sr-name"
                        onClick={() => details(r)}
                        title={[r.code, r.title, r.regime, r.unit].join(' · ')}
                      >
                        <b>
                          {r.code}　{r.title}
                        </b>
                        <small>
                          {r.regime} · {r.unit}
                        </small>
                      </button>
                    </td>
                    <td title={r.owner}>
                      <span>{r.owner}</span>
                      <small className={r.late ? 'sr-alert' : ''}>{r.due}</small>
                    </td>
                    {stages.map(([k, v]) => {
                      const c = r.cells[k]
                      return (
                        <td key={k}>
                          {!c ? (
                            <span title={r.note} className="sr-skip">
                              —
                            </span>
                          ) : (
                            <button
                              className={'sr-cell ' + tint(c.state)}
                              title={v + ' · ' + c.state + ' ' + (c.problem || '')}
                              aria-label={r.code + ' ' + r.unit + ' ' + v + ' ' + c.state}
                              onClick={() => details(r, k)}
                            >
                              <CellIcon state={c.state} />
                              {c.amount > 1 && <small>{c.amount}</small>}
                            </button>
                          )}
                        </td>
                      )
                    })}
                    <td>
                      <button className="sr-end" onClick={() => details(r)}>
                        <span className={'sr-tag ' + tint(r.state)}>{r.state}</span>
                        <small>
                          {r.done} / {r.stages.length}
                        </small>
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!found.length && <p className="sr-notice">没有匹配的报表</p>}
          </div>
          <div className="sr-caption">
            {['已关联', '已说明', '缺证据', '受阻', '待重核'].map((k) => (
              <span key={k} className={tint(k)}>
                <CellIcon state={k} />
                {k}
              </span>
            ))}
            <small>— 不适用</small>
            <small>点击表头筛选缺口，点击单元格核对依据。</small>
            {found.length > 40 && (
              <div className="sr-line">
                <button className="link" disabled={!page} onClick={() => go(page - 1)}>
                  上一页
                </button>
                {page + 1}/{Math.ceil(found.length / 40)}
                <button
                  className="link"
                  disabled={(page + 1) * 40 >= found.length}
                  onClick={() => go(page + 1)}
                >
                  下一页
                </button>
              </div>
            )}
          </div>
        </>
      )}
      {layer?.screen === 'plan' && <ScopePlan desk={board} edit={layer.edit} />}
      {layer?.screen === 'versions' && <PlanVersions desk={board} />}
      {layer?.screen === 'detail' && (
        <ScopeDetail
          desk={board}
          row={layer.row}
          first={layer.first}
          others={choices.includes(layer.row.id) ? selected : []}
        />
      )}
      {layer?.screen === 'review' && <ScopeReview desk={board} act={layer.act} rows={layer.rows} />}
    </div>
  )
}

export default function ScopeDesk(
  props: DeskProps & { initial: string; changePeriod: (v: string) => void; handover: () => void },
) {
  const [data, save] = useState<Register>()
  const [error, fail] = useState('')
  const [rev, bump] = useState(0)
  const reload = () => bump((n) => n + 1)
  useEffect(() => {
    let live = true
    fail('')
    save(undefined)
    request<Register>(props.project, 'scopeBoard', { date: props.initial })
      .then((d) => {
        if (live) save(d)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [props.project, props.initial, rev])
  return error ? (
    <div role="alert" className="bw-error">
      {error}
      <button className="link" onClick={reload}>
        重新读取
      </button>
    </div>
  ) : data ? (
    <Content
      props={{
        ...props,
        register: rev === 0 && props.initial === props.register?.split(':')[0] ? props.register : undefined,
      }}
      data={data}
      reload={reload}
      selectDate={props.changePeriod}
      handover={props.handover}
    />
  ) : (
    <div className="sr-loading">
      <Spinner />
      读取清单和最新证据…
    </div>
  )
}
