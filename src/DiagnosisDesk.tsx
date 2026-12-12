import { useEffect, useState } from 'react'
import {
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  CheckCircle2,
  ClipboardCheck,
  RefreshCw,
  Search,
  Sparkles,
  Workflow,
} from 'lucide-react'
import { useAccess } from './Access'
import { Spinner } from './common'
import { api, formatTime, type Ticket } from './domain'
import type { Publish } from './Knowledge'
import {
  dx,
  reference,
  shortId,
  stateLabel,
  type Board,
  type Ref,
  type RecordDetail,
  type Proposed,
} from './diagnosis'
import { DiagnosisForm } from './DiagnosisForm'
import { DiagnosisDetail } from './DiagnosisDetail'
import './diagnosis.css'

type Props = {
  project: string
  actor: string
  model: boolean
  initial: Ref[]
  target?: string
  revision: number
  back: () => void
  edit: (r: Ticket) => void
  publish: (v: Publish) => void
  message: (s: string) => void
}
const buckets = [
  ['all', '全部'],
  ['new', '未纳入复盘'],
  ['reopened', '曾经重开'],
  ['open', '未关闭'],
  ['high', '高优先级未关闭'],
  ['closed', '已关闭'],
]
const blank = { scope: 'all', q: '', theme: '', page: 1 }
export default function DiagnosisDesk({
  project,
  actor,
  model,
  initial,
  target,
  revision,
  back,
  edit,
  publish,
  message,
}: Props) {
  const access = useAccess()
  const [pool, set] = useState<Board>()
  const [items, choose] = useState<Ref[]>(initial.map(reference))
  const [filters, change] = useState(blank)
  const [tab, view] = useState('group')
  const [stage, showStage] = useState('')
  const [loading, wait] = useState(false)
  const [busy, working] = useState(false)
  const [counter, refresh] = useState(0)
  const [error, fail] = useState('')
  const [record, show] = useState<RecordDetail>()
  const [draft, compose] = useState<Proposed>()
  const [recordQ, query] = useState('')
  const lock = busy || loading
  const stats = pool?.stats || {}
  const records = pool?.records || []
  const highlighted = records.filter((r) => ['待更新', '待复核'].includes(stateLabel(r))).length
  useEffect(() => {
    let live = true
    wait(true)
    fail('')
    const t = window.setTimeout(
      () => {
        dx<Board>(project, 'index', filters)
          .then((r) => {
            if (!live) return
            const pages = Math.max(1, Math.ceil(r.total / 25))
            if (filters.page > pages) change({ ...filters, page: pages })
            else set(r)
          })
          .catch((e) => {
            if (live) fail(e.message)
          })
          .finally(() => {
            if (live) wait(false)
          })
      },
      filters.q ? 220 : 0,
    )
    return () => {
      live = false
      clearTimeout(t)
    }
  }, [project, filters, revision, counter])
  async function execute(task: () => Promise<void>) {
    if (busy) return
    working(true)
    fail('')
    try {
      await task()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      working(false)
    }
  }
  function load(id: string) {
    return execute(async () => {
      const r = await dx<RecordDetail>(project, 'detail', { id })
      show(r)
      choose([])
      view('records')
      compose(undefined)
      refresh((v) => v + 1)
    })
  }
  useEffect(() => {
    if (target) void load(target)
  }, [target])
  useEffect(() => {
    window.scrollTo(0, 0)
  }, [record, draft])
  function analyze(refs: Ref[]) {
    return execute(async () => {
      compose(await dx<Proposed>(project, 'analyze', { items: refs.map(reference), model }))
    })
  }
  const detail = (id: string) => execute(async () => edit(await api<Ticket>('case-detail', { project, id })))
  function filter(update: Partial<typeof blank>) {
    change({ ...filters, page: 1, ...update })
  }
  function reset() {
    show(undefined)
    compose(undefined)
    fail('')
    refresh((v) => v + 1)
  }
  const present = (r: Ref) => items.some((x) => x.id === r.id)
  const checked = !!pool?.items.length && pool.items.every(present)
  const chosen = records.filter(
    (r) =>
      (!stage ||
        stateLabel(r) === stage ||
        (stage === 'action' && ['待更新', '待复核'].includes(stateLabel(r)))) &&
      [r.title, r.owner, r.theme, r.id, r.layer].some((s) =>
        s.toLowerCase().includes(recordQ.trim().toLowerCase()),
      ),
  )
  const max = Math.max(...(pool?.groups.map((r) => r.all) || []), 1)
  return (
    <div className="dx">
      {draft && pool ? (
        <DiagnosisForm
          project={project}
          actor={actor}
          board={pool}
          plan={draft}
          model={model}
          item={record}
          close={() => compose(undefined)}
          saved={async (id, note) => {
            message(note)
            await load(id)
          }}
        />
      ) : record ? (
        <DiagnosisDetail
          project={project}
          actor={actor}
          data={record}
          cancel={reset}
          refresh={() => load(record.id)}
          edit={() => analyze(record.items)}
          publish={publish}
          message={message}
          busy={busy}
        />
      ) : (
        <>
          <div className="dx-between">
            <div className="dx-line">
              <button className="icon-btn" title="返回问题台账" aria-label="返回问题台账" onClick={back}>
                <ArrowLeft size={19} />
              </button>
              <h2>归因复盘</h2>
              <div className="dx-tabs">
                <button aria-pressed={tab === 'group'} onClick={() => view('group')}>
                  <Workflow size={15} />
                  排查信号
                </button>
                <button aria-pressed={tab === 'records'} onClick={() => view('records')}>
                  <ClipboardCheck size={15} />
                  复盘记录 {records.length}
                </button>
              </div>
            </div>
            <button
              className="secondary"
              disabled={lock}
              onClick={() => {
                refresh((v) => v + 1)
                choose([])
              }}
            >
              {loading ? <Spinner /> : <RefreshCw size={15} />}刷新
            </button>
          </div>
          {pool && (
            <>
              <div className="dx-strip card">
                <div>
                  <small>问题总数</small>
                  <b>{stats.all || 0}</b>
                </div>
                <div>
                  <small>曾经重开</small>
                  <b>{stats.reopened || 0}</b>
                </div>
                <div>
                  <small>复核覆盖问题</small>
                  <b>
                    {stats.reviewed || 0}
                    <small> / {stats.all || 0}</small>
                  </b>
                </div>
                <button
                  onClick={() => {
                    view('records')
                    showStage('action')
                    query('')
                  }}
                >
                  <div>
                    <small>待复核或更新</small>
                    <b>{highlighted}</b>
                  </div>
                  <ChevronRight size={16} />
                </button>
              </div>
              {tab === 'group' ? (
                <div className="dx-grid">
                  <section className="card dx-facets">
                    <h3>信号分布</h3>
                    <p>按规则、问题标题及外部分类归组，需核实原因。</p>
                    <button aria-pressed={!filters.theme} onClick={() => filter({ theme: '' })}>
                      <b>全部信号</b>
                      <b>{pool.groups.reduce((n, r) => n + r.all, 0)}</b>
                    </button>
                    {pool.groups.map((r) => (
                      <button
                        key={r.theme}
                        aria-pressed={filters.theme === r.theme}
                        onClick={() => filter({ theme: r.theme })}
                      >
                        <span>{r.theme}</span>
                        <b>{r.all}</b>
                        <span className="dx-meter">
                          <i style={{ width: (100 * r.all) / max + '%' }} />
                          <em style={{ width: (100 * (r.high || 0)) / max + '%' }} />
                        </span>
                      </button>
                    ))}
                    <small className="dx-legend">橙色表示高优先级未关闭</small>
                  </section>
                  <section className="card dx-bucket">
                    <div className="dx-between">
                      <div className="dx-line">
                        <label className="dx-search">
                          <Search size={15} />
                          <input
                            aria-label="筛选复盘问题"
                            type="search"
                            maxLength={100}
                            placeholder="问题、外部编号、模块或责任人"
                            value={filters.q}
                            onChange={(e) => filter({ q: e.target.value, theme: '' })}
                          />
                        </label>
                        <select
                          aria-label="排查范围"
                          value={filters.scope}
                          onChange={(e) => filter({ scope: e.target.value, theme: '' })}
                        >
                          {buckets.map(([k, v]) => (
                            <option key={k} value={k}>
                              {v} · {stats[k] || 0}
                            </option>
                          ))}
                        </select>
                      </div>
                      <button
                        className="primary"
                        disabled={!items.length || lock || !access.can('issue')}
                        onClick={() => analyze(items)}
                      >
                        {busy ? <Spinner /> : <Sparkles size={15} />}研判所选 · {items.length}
                      </button>
                    </div>
                    <div className="dx-between dx-selection">
                      <label className="dx-check">
                        <input
                          type="checkbox"
                          aria-label="选择本页复盘问题"
                          disabled={
                            !pool.items.length ||
                            lock ||
                            !access.can('issue') ||
                            (!checked && items.length + pool.items.filter((r) => !present(r)).length > 50)
                          }
                          checked={checked}
                          onChange={(e) =>
                            choose(
                              e.target.checked
                                ? [...items, ...pool.items.filter((r) => !present(r)).map(reference)]
                                : items.filter((r) => !pool.items.some((v) => v.id === r.id)),
                            )
                          }
                        />
                        {filters.theme || '当前范围'} · {pool.total} 条
                      </label>
                      {items.length ? (
                        <button className="link" onClick={() => choose([])}>
                          清除所选 {items.length} 条
                        </button>
                      ) : (
                        <small>可跨信号和分页选择，最多 50 条</small>
                      )}
                    </div>
                    <div className="dx-list">
                      {pool.items.map((r) => (
                        <div key={r.id} className="dx-option" data-selected={present(r)}>
                          <input
                            type="checkbox"
                            disabled={lock || !access.can('issue') || (!present(r) && items.length >= 50)}
                            aria-label={'纳入复盘 ' + r.title}
                            checked={present(r)}
                            onChange={(e) =>
                              choose(
                                e.target.checked
                                  ? [...items, reference(r)]
                                  : items.filter((x) => x.id !== r.id),
                              )
                            }
                          />
                          <div>
                            <button className="dx-title" onClick={() => void detail(r.id)}>
                              {r.title}
                            </button>
                            <p>
                              {[r.external, r.category, r.status, r.owner, r.area]
                                .filter(Boolean)
                                .join(' · ')}
                            </p>
                          </div>
                          <div className="dx-hit">
                            <strong>{r.theme}</strong>
                            <p>{r.hints.join(' · ') || '需人工指定'}</p>
                          </div>
                          <div className="dx-end">
                            <span className={'dx-priority ' + (r.priority === '高' ? 'dx-high' : '')}>
                              {r.priority}优先级
                            </span>
                            <p>
                              {r.reviewed ? (
                                <>
                                  <CheckCircle2 size={12} />
                                  已复核
                                </>
                              ) : r.reopened ? (
                                '曾重开'
                              ) : r.covered ? (
                                '已关联'
                              ) : (
                                '未复盘'
                              )}
                            </p>
                          </div>
                        </div>
                      ))}
                      {!pool.items.length && (
                        <p className="dx-empty">
                          当前范围没有问题。可从问题台账导入已有记录或先执行数据测试。
                        </p>
                      )}
                    </div>
                    <div className="dx-paging">
                      <button
                        className="icon-btn"
                        disabled={lock || filters.page === 1}
                        onClick={() => filter({ page: filters.page - 1 })}
                        aria-label="排查上一页"
                      >
                        <ChevronLeft size={15} />
                      </button>
                      {filters.page} / {Math.max(1, Math.ceil(pool.total / 25))}
                      <button
                        className="icon-btn"
                        disabled={lock || filters.page * 25 >= pool.total}
                        onClick={() => filter({ page: filters.page + 1 })}
                        aria-label="排查下一页"
                      >
                        <ChevronRight size={15} />
                      </button>
                    </div>
                  </section>
                </div>
              ) : (
                <section className="card dx-pad">
                  <div className="dx-between">
                    <div className="dx-line">
                      <label className="dx-search">
                        <Search size={15} />
                        <input
                          type="search"
                          value={recordQ}
                          onChange={(e) => query(e.target.value)}
                          placeholder="复盘标题、责任人或根因环节"
                        />
                      </label>
                      <select aria-label="复盘状态" value={stage} onChange={(e) => showStage(e.target.value)}>
                        <option value="">全部状态</option>
                        <option value="action">待复核或更新</option>
                        {['待更新', '待复核', '已复核', '草稿', '已退回', '已撤回'].map((s) => (
                          <option key={s}>{s}</option>
                        ))}
                      </select>
                    </div>
                    <small>共 {chosen.length} 份记录</small>
                  </div>
                  {chosen.map((r) => (
                    <button disabled={busy} className="dx-record" key={r.id} onClick={() => load(r.id)}>
                      <div>
                        <b>{r.title}</b>
                        <p>
                          {shortId(r)}　{r.theme} · {r.layer} · {r.count} 条问题
                        </p>
                      </div>
                      <div>
                        {r.owner}
                        <p>{formatTime(r.created)}</p>
                      </div>
                      <span className="dx-stage" data-state={stateLabel(r)}>
                        {stateLabel(r)}
                      </span>
                      <ChevronRight size={16} />
                    </button>
                  ))}
                  {!chosen.length && (
                    <div className="dx-empty">
                      没有匹配的复盘记录。
                      <button className="link" onClick={() => view('group')}>
                        查看排查信号
                      </button>
                    </div>
                  )}
                </section>
              )}
            </>
          )}
          {!pool && loading && <Spinner />}
        </>
      )}
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
    </div>
  )
}
