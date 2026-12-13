import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import {
  ArrowRight,
  BookOpenCheck,
  Download,
  GitCompareArrows,
  History,
  RefreshCw,
  Search,
  Sparkles,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { trace, type Doc, type TraceProps } from './trace'
import { eligible, sample, type Action, type Advice, type Comparison } from './policyChanges'
import PolicyPanel, { PolicyHistory, CompareLabel } from './PolicyPanel'
import PolicyAction from './PolicyAction'
import './policyChanges.css'

type Props = TraceProps & {
  doc: Doc
  options: Doc[]
  close: () => void
  openClause: (id: string, asset: string) => void
}
const same = '原文一致'
export default function PolicyDesk({
  doc,
  options,
  actor,
  project,
  model,
  focus,
  changed,
  openClause,
  close,
  follow,
  visit,
}: Props) {
  const access = useAccess()
  const [baseline, choose] = useState(options.find((o) => o.id === focus?.baseline)?.id || options[0].id)
  const [version, refresh] = useState(0)
  const [board, set] = useState<Comparison>()
  const [active, select] = useState(focus?.group || '')
  const [ids, mark] = useState<string[]>([])
  const [tab, filter] = useState(focus?.group ? '全部' : '有差异')
  const [kind, scope] = useState('')
  const [term, search] = useState('')
  const [warning, fail] = useState('')
  const [info, note] = useState('')
  const [busy, work] = useState(false)
  const [operation, act] = useState<Action>()
  const [history, log] = useState(false)
  const [advice, suggest] = useState<Advice>()
  const [signal, narrow] = useState('')
  const can = access.can('analysis')
  const running = busy || !!operation
  useEffect(() => {
    let live = true
    set(undefined)
    work(true)
    fail('')
    suggest(undefined)
    mark([])
    log(false)
    trace<Comparison>(project, 'delta', { baseline, asset: doc.id })
      .then((d) => {
        if (live) {
          set(d)
          if (!d.stats.changed) filter('全部')
        }
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
      .finally(() => {
        if (live) work(false)
      })
    return () => {
      live = false
    }
  }, [project, baseline, doc.id, version])
  const items = board?.items || []
  const rows = board?.rows || {}
  const visible = items.filter((r) => {
    if (tab === '有差异' && r.kind === '未改文') return false
    if (tab === '重点' && !r.important) return false
    if (tab === '待研判' && !['待研判', '需重核'].includes(r.status)) return false
    if (tab === '已关联问题' && !r.decision?.ticket) return false
    if (kind && kind !== r.kind) return false
    if (signal && !r.signals.some((s) => s.label === signal)) return false
    const q = term.trim().toLowerCase()
    return (
      !q ||
      r.before.concat(r.after).some((k) => {
        const row = rows[k]
        return [
          row.text,
          row.number,
          row.article,
          row.owner,
          ...row.fields.flatMap((f) => [f.target, f.source, f.label]),
          r.decision?.ticket?.id,
        ].some((v) => v?.toLowerCase().includes(q))
      })
    )
  })
  const current = visible.find((r) => r.key === active) || visible[0]
  const marked = items.filter((x) => ids.includes(x.key))
  const selected = marked.length ? marked : current ? [current] : []
  const choices = [...new Set(items.map((r) => r.kind))]
  function reset() {
    scope('')
    search('')
    narrow('')
    filter('全部')
    log(false)
  }
  function showGroup(key: string) {
    select(key)
    log(false)
  }
  function jump(id: string) {
    reset()
    showGroup(items.find((r) => r.before.includes(id) || r.after.includes(id))?.key || '')
  }
  function toggle(k: string) {
    if (ids.includes(k)) mark(ids.filter((v) => v !== k))
    else if (ids.length < 30) mark([...ids, k])
    else fail('一次最多选择 30 组')
  }
  useEffect(() => {
    if (!current || history) return
    const row = document.querySelector('.dc-list .dc-active')
    row?.scrollIntoView({ block: 'nearest' })
  }, [current?.key, history])
  function done(message: string) {
    act(undefined)
    note(message)
    refresh((v) => v + 1)
    changed()
  }
  async function propose() {
    if (!board) return
    fail('')
    work(true)
    note('')
    try {
      suggest(
        await trace<Advice>(project, 'deltaAdvice', { asset: doc.id, baseline, token: board.token, model }),
      )
    } catch (e) {
      fail((e as Error).message)
    } finally {
      work(false)
    }
  }
  async function route(kind: string, id: string) {
    try {
      await follow(kind, id)
      close()
    } catch (e) {
      fail((e as Error).message)
    }
  }
  function toolbar(title: Action) {
    const enabled = eligible(title, selected)
    return (
      <button
        key={title}
        className={title === '登记问题' ? 'primary' : 'secondary'}
        disabled={running || !enabled || history}
        onClick={() => act(title)}
        title={
          title === '合并配对'
            ? '勾选至少两组，两侧各 1 至 10 条，支持一对多、多对一及多对多'
            : '对勾选分组操作，未勾选时处理当前组'
        }
      >
        {title}
      </button>
    )
  }
  const tabs = board
    ? ([
        ['有差异', board.stats.changed],
        ['重点', board.stats.important],
        ['待研判', board.stats.todo],
        ['已关联问题', board.stats.linked],
        ['全部', board.stats.total],
      ] as const)
    : []
  return createPortal(
    <Overlay
      title={
        <>
          <GitCompareArrows size={20} />
          发文修订比对
        </>
      }
      size="dc-window"
      onClose={close}
      footer={
        <>
          {!history && board && can && (
            <>
              <small>
                {marked.length ? (
                  <button className="link" onClick={() => mark([])}>
                    已勾选 {marked.length} 组 · 清空
                  </button>
                ) : current ? (
                  '当前组'
                ) : (
                  '未选中'
                )}
              </small>
              {toolbar('合并配对')}
              {toolbar('拆开配对')}
              {selected.some((r) => r.decision && !r.decision.ticket) && toolbar('撤回说明')}
              {selected.some((r) => r.stale) && toolbar('重新确认')}
              {toolbar('无需调整')}
              {access.can('issue') && toolbar('登记问题')}
            </>
          )}
          <button className="secondary" onClick={close}>
            返回
          </button>
        </>
      }
    >
      <div className="dc-scope">
        <label>
          对照版
          <select
            aria-label="对照版发文"
            value={baseline}
            disabled={running}
            onChange={(e) => {
              choose(e.target.value)
              note('')
              reset()
              filter('有差异')
              select('')
            }}
          >
            {options.map((d) => (
              <option value={d.id} key={d.id}>
                V{d.version} · {d.title}
              </option>
            ))}
          </select>
        </label>
        <ArrowRight size={16} />
        <strong title={doc.title}>
          当前版 V{doc.version} · {doc.title}
        </strong>
        <button
          className="icon-btn"
          aria-label="重新比对"
          disabled={running}
          onClick={() => {
            note('')
            refresh((v) => v + 1)
          }}
        >
          <RefreshCw size={15} />
        </button>
        {can && (
          <button className="secondary" disabled={running || !board} onClick={propose}>
            <Sparkles size={15} />
            复核建议
          </button>
        )}
        <button className="secondary" disabled={!board || running} onClick={() => log(!history)}>
          <History size={15} />
          {history ? '返回比对' : '研判记录'}
        </button>
        {access.can('internal') && (
          <button className="secondary" disabled={!board || running} onClick={() => act('导出底稿')}>
            <Download size={15} />
            导出底稿
          </button>
        )}
      </div>
      {warning && (
        <div className="dc-note dc-error" role="alert">
          {warning}
        </div>
      )}
      {info && (
        <div className="dc-note dc-green" role="status">
          {info}
        </div>
      )}
      {board ? (
        <>
          {history ? (
            <PolicyHistory board={board} />
          ) : (
            <>
              <div className="dc-guide">
                <BookOpenCheck size={16} />
                <span>
                  按归档顺序比对。单侧出现不代表新增或废止，请核实制度、选页与生效期。旧版验收不会自动沿用。
                </span>
                <strong>涉及 {board.stats.fields} 个已关联字段</strong>
              </div>
              {advice && (
                <div className="dc-advice">
                  <strong>{advice.mode}</strong>
                  {!advice.actions.length && <small>未发现待研判的特定变化词，仍需复核全文。</small>}
                  {advice.actions.map((x) => (
                    <button
                      key={x.label}
                      className={signal === x.label ? 'on' : ''}
                      title={x.hint}
                      onClick={() => {
                        reset()
                        filter('待研判')
                        narrow(x.label === signal ? '' : x.label)
                      }}
                    >
                      {x.label} · {x.count}
                    </button>
                  ))}
                  <button
                    className="link"
                    onClick={() => {
                      suggest(undefined)
                      narrow('')
                    }}
                  >
                    收起
                  </button>
                  {!!advice.actions.length && (
                    <small>
                      {(advice.actions.find((x) => x.label === signal) || advice.actions[0]).hint}
                    </small>
                  )}
                </div>
              )}
              <nav className="dc-tabs">
                {tabs.map(([name, count]) => (
                  <button
                    key={name}
                    className={tab === name ? 'on' : ''}
                    onClick={() => {
                      filter(name)
                      narrow('')
                      scope('')
                      search('')
                    }}
                  >
                    {name}
                    <strong>{count}</strong>
                  </button>
                ))}
              </nav>
              <div className="dc-layout">
                <div className="dc-nav">
                  <div className="dc-filter">
                    <label>
                      <Search size={14} />
                      <input
                        value={term}
                        placeholder="查条款、字段、责任人"
                        aria-label="搜索发文差异"
                        onChange={(e) => search(e.target.value)}
                      />
                    </label>
                    <select value={kind} aria-label="差异类型" onChange={(e) => scope(e.target.value)}>
                      <option value="">全部类型</option>
                      {choices.map((x) => (
                        <option key={x}>{x}</option>
                      ))}
                    </select>
                  </div>
                  <div className="dc-list">
                    {visible.map((r) => (
                      <div className={r.key === current?.key ? 'dc-active' : ''} key={r.key}>
                        {can && (
                          <input
                            type="checkbox"
                            aria-label={'勾选 ' + sample(r, rows)}
                            checked={ids.includes(r.key)}
                            onChange={() => toggle(r.key)}
                          />
                        )}
                        <button onClick={() => showGroup(r.key)}>
                          <div>
                            <b className={r.important ? 'dc-amber' : ''}>{r.kind}</b>
                            <span>
                              <CompareLabel r={r} board={board} />
                            </span>
                          </div>
                          <strong>{sample(r, rows)}</strong>
                          <small>
                            <span>{r.signals.map((s) => s.label).join(' · ') || r.method}</span>
                            <i
                              className={
                                r.stale
                                  ? 'dc-red'
                                  : r.status !== same && r.status !== '待研判'
                                    ? 'dc-green'
                                    : ''
                              }
                            >
                              {r.status}
                            </i>
                          </small>
                        </button>
                      </div>
                    ))}
                    {!visible.length && (
                      <div className="dc-empty">
                        没有符合条件的分组
                        <button className="link" onClick={reset}>
                          查看全部
                        </button>
                      </div>
                    )}
                  </div>
                  <div className="dc-count">
                    显示 {visible.length} / {items.length} 组　·　已记录 {board.version} 次操作
                  </div>
                </div>
                <div className="dc-panel" key={current?.key}>
                  {current ? (
                    <PolicyPanel
                      board={board}
                      r={current}
                      openClause={openClause}
                      follow={route}
                      visit={visit}
                      point={jump}
                    />
                  ) : (
                    <div className="dc-empty">请选择一组差异</div>
                  )}
                </div>
              </div>
            </>
          )}
        </>
      ) : (
        busy && (
          <div className="dc-empty">
            <Spinner />
            整理新旧原文与取数依据
          </div>
        )
      )}
      {busy && board && (
        <div className="dc-note">
          <Spinner />
          正在整理，请稍候
        </div>
      )}
      {board && operation && (
        <PolicyAction
          op={operation}
          project={project}
          actor={actor}
          board={board}
          selected={selected}
          close={() => act(undefined)}
          done={done}
        />
      )}
    </Overlay>,
    document.body,
  )
}
