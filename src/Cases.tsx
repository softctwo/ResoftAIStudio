import { useAccess } from './Access'
import { lazy, Fragment, useEffect, useMemo, useState, type FormEvent } from 'react'
import {
  ArrowUpRight,
  Workflow,
  Download,
  FileSpreadsheet,
  ListChecks,
  SlidersHorizontal,
  BookOpen,
  Boxes,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  CircleCheck,
  ClipboardList,
  Flag,
  History,
  Lightbulb,
  Link2,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  X,
} from 'lucide-react'
import { api, recordCode, formatTime, today, type ScopeCompare, type State, type Ticket } from './domain'
import { Overlay, Spinner } from './common'
import { IssueActions, SourceHistory } from './IssueActions'
import { CLOSE_TEAM, standaloneCloseBlocked } from './issueClose'
import type { Publish } from './Knowledge'
import { dx, shortId, type Suggestion } from './diagnosis'
import type { Action, Filters } from './issues'
import './cases.css'

const ScopeRecord = lazy(() => import('./ScopeRecord'))
const DiagnosisDesk = lazy(() => import('./DiagnosisDesk'))
const categories = ['数据问题', '产品问题', '口径问题', '实施问题']
const statuses = ['待处理', '修复中', '待复测', '待复核', '已关闭']
const priorities = ['高', '中', '低']
const pageSize = 25
const blankFilters: Filters = {
  q: '',
  status: '',
  category: '',
  task: '',
  priority: '',
  owner: '',
  channel: '',
  overdue: false,
}
type ListResult = { items: Ticket[]; total: number; owners?: string[] }
type CaseProps = {
  focus?: string
  actor: string
  revision: number
  model: boolean
  publish: (p: Publish) => void
  message: (s: string) => void
  changed: (s: string) => void
  pg: (id: string) => void
  policy: (ref: NonNullable<Ticket['policyRef']>) => void
  meeting: (id: string) => void
  customer: (ref: NonNullable<Ticket['customerRef']>) => void
  inquiry?: (input: import('./deltas').Origin) => void
  batch: (id: string) => void
  state: State
  open: (taskId: string) => void
  edit: (item: Partial<Ticket>) => void
  share: (item: Ticket, kind: '产品需求' | '解决方案') => void
  reuse: (taskId: string) => void
}

function Options({ items }: { items: string[] }) {
  return items.map((text) => (
    <option key={text} value={text}>
      {text}
    </option>
  ))
}

function TaskOptions({
  state,
  value = '',
  retest = false,
}: {
  state: State
  value?: string
  retest?: boolean
}) {
  const list = state.tasks.filter((t) => !retest || t.status === 'done' || t.status === 'waiting')
  return (
    <>
      {value && !list.some((t) => t.id === value) && <option value={value}>{value}</option>}
      {list.map((task) => (
        <option key={task.id} value={task.id}>
          {task.title} · {task.agent} · {formatTime(task.created)}
        </option>
      ))}
    </>
  )
}

function Progress({ value }: { value: string }) {
  return <span className={'cs-status cs-phase-' + statuses.indexOf(value)}>{value}</span>
}

export function CaseDesk(props: CaseProps) {
  return <Register key={props.state.project} {...props} />
}

function Register({
  focus,
  state,
  open,
  edit,
  share,
  reuse,
  inquiry,
  batch,
  pg,
  meeting,
  policy,
  customer,
  actor,
  revision,
  changed,
  model,
  publish,
  message,
}: CaseProps) {
  const access = useAccess()
  const [scopeTicket, showReturn] = useState('')
  const [filters, setFilters] = useState(blankFilters)
  const [panel, expand] = useState(false)
  const [picked, select] = useState<Ticket[]>([])
  const [action, showAction] = useState<Action>()
  const [diagnosis, investigate] = useState<Ticket[] | undefined>(focus !== undefined ? [] : undefined)
  const [target, setTarget] = useState(focus)
  const writable = access.can('issue')
  const [page, setPage] = useState(1)
  const [reload, setReload] = useState(0)
  const [expanded, setExpanded] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const stats = state.caseStats
  const [data, setData] = useState<ListResult>({ items: state.cases.slice(0, pageSize), total: stats.total })
  const selectable = data.items.filter((r) => r.status !== '已关闭')
  const extra = [filters.owner, filters.priority, filters.channel, filters.task, filters.overdue].filter(
    Boolean,
  ).length
  const active = Object.values(filters).some(Boolean)
  const version = state.cases.map((row) => row.id + '@' + row.version).join()
  const pages = Math.max(1, Math.ceil(data.total / pageSize))
  const taskNames = new Map(state.tasks.map((t) => [t.id, t.title]))
  const date = today()
  useEffect(() => {
    let cancelled = false
    setError('')
    setLoading(true)
    setExpanded('')
    select([])
    const timer = setTimeout(
      () => {
        api<ListResult>('case-list', { project: state.project, ...filters, q: filters.q.trim(), page })
          .then((result) => {
            if (cancelled) return
            const last = Math.max(1, Math.ceil(result.total / pageSize))
            if (page > last) setPage(last)
            else setData(result)
          })
          .catch((e) => {
            if (!cancelled) setError(e.message)
          })
          .finally(() => {
            if (!cancelled) setLoading(false)
          })
      },
      filters.q ? 180 : 0,
    )
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [state.project, filters, page, reload, version, stats.total, revision])

  function filter(update: Partial<typeof blankFilters>) {
    setPage(1)
    setFilters({ ...filters, ...update })
  }

  if (diagnosis)
    return (
      <DiagnosisDesk
        target={target}
        project={state.project}
        actor={actor}
        revision={revision}
        initial={diagnosis}
        model={model}
        back={() => {
          investigate(undefined)
          setTarget(undefined)
          setReload((n) => n + 1)
        }}
        edit={edit}
        publish={publish}
        message={message}
      />
    )
  const metrics = [
    { label: '全部问题', count: stats.total, icon: ClipboardList },
    { label: '高优先级未关闭', count: stats.high, icon: Flag },
    { label: '产品问题', count: stats.product, icon: Boxes },
    { label: '已关闭', count: stats.closed, icon: CircleCheck },
  ]
  return (
    <div className="cs-desk">
      <div className="cs-heading">
        <h2>问题台账</h2>
        <div className="ix-tools">
          <button className="secondary" onClick={() => investigate(picked)}>
            <Workflow size={15} />
            归因复盘
          </button>
          <button
            className="secondary"
            disabled={!data.total || !!error || loading || !access.can('internal')}
            onClick={() => showAction({ type: 'export', count: data.total, filters })}
          >
            <Download size={16} />
            导出台账
          </button>
          <button
            className="secondary"
            disabled={!writable || !access.can('batch')}
            onClick={() => showAction({ type: 'import' })}
          >
            <FileSpreadsheet size={16} />
            导入历史问题
          </button>
          <button className="primary" disabled={!access.can('issue')} onClick={() => edit({})}>
            <Plus size={17} />
            登记问题
          </button>
        </div>
      </div>
      <div className="cs-stats">
        {metrics.map(({ label, count, icon: Icon }, i) => (
          <div key={label} className={'card cs-stat-' + i}>
            <span>
              <Icon size={19} />
            </span>
            <div>
              <small>{label}</small>
              <strong>{count.toLocaleString('zh-CN')}</strong>
            </div>
          </div>
        ))}
      </div>
      <section className="card cs-list" aria-label="项目问题列表">
        <div className="cs-toolbar">
          <label className="cs-query">
            <Search size={16} />
            <input
              type="search"
              aria-label="搜索问题"
              placeholder="编号、问题、责任人或证据"
              value={filters.q}
              maxLength={100}
              onChange={(e) => filter({ q: e.target.value })}
            />
          </label>
          <select
            aria-label="问题分类"
            value={filters.category}
            onChange={(e) => filter({ category: e.target.value })}
          >
            <option value="">全部分类</option>
            <Options items={categories} />
          </select>
          <select
            aria-label="处理状态"
            value={filters.status}
            onChange={(e) => filter({ status: e.target.value })}
          >
            <option value="">全部状态</option>
            <Options items={statuses} />
          </select>
          <button className="ix-filter" aria-expanded={panel} onClick={() => expand(!panel)}>
            <SlidersHorizontal size={14} />
            更多筛选{extra ? ' · ' + extra : ''}
          </button>
          {panel && (
            <div className="ix-extra">
              <select
                aria-label="筛选责任人"
                value={filters.owner}
                onChange={(e) => filter({ owner: e.target.value })}
              >
                <option value="">全部责任人</option>
                <Options
                  items={Array.from(new Set([actor, ...(data.owners || []), filters.owner].filter(Boolean)))}
                />
              </select>
              <select
                aria-label="筛选优先级"
                value={filters.priority}
                onChange={(e) => filter({ priority: e.target.value })}
              >
                <option value="">全部优先级</option>
                <Options items={priorities} />
              </select>
              <select
                aria-label="问题来源"
                value={filters.channel}
                onChange={(e) => filter({ channel: e.target.value })}
              >
                <option value="">全部来源</option>
                <option value="external">外部台账</option>
                <option value="local">项目内登记与检测</option>
                <option value="pg">工程回执</option>
                <option value="trial">访谈验算</option>
                <option value="scope">送测退回</option>
                <option value="policy">发文比对</option>
                <option value="product">已关联研发需求</option>
              </select>
              <select
                aria-label="来源任务"
                className="cs-task"
                value={filters.task}
                onChange={(e) => filter({ task: e.target.value })}
              >
                <option value="">全部来源任务</option>
                <TaskOptions state={state} value={filters.task} />
              </select>
              <label className="ix-check">
                <input
                  type="checkbox"
                  checked={filters.overdue}
                  onChange={(e) => filter({ overdue: e.target.checked })}
                />
                仅看逾期
              </label>
            </div>
          )}
          {active && (
            <button className="link" onClick={() => filter(blankFilters)}>
              <X size={14} />
              重置
            </button>
          )}
          <button
            className="icon-btn"
            aria-label="刷新问题"
            disabled={loading}
            onClick={() => setReload((n) => n + 1)}
          >
            {loading ? <Spinner /> : <RefreshCw size={16} />}
          </button>
        </div>
        {!!picked.length && (
          <div className="ix-selection">
            <strong>已选择 {picked.length} 条</strong>
            <button className="link" disabled={loading} onClick={() => investigate(picked)}>
              一同归因
            </button>
            <button className="link" onClick={() => select([])}>
              取消选择
            </button>
            <button
              className="primary"
              disabled={loading || !!error}
              onClick={() => showAction({ type: 'bulk', items: picked })}
            >
              <ListChecks size={15} />
              批量处理
            </button>
          </div>
        )}
        {error ? (
          <div className="cs-empty" role="alert">
            {error}
            <button className="link" onClick={() => setReload((n) => n + 1)}>
              重新加载
            </button>
          </div>
        ) : (
          <div className="cs-scroll" aria-busy={loading}>
            <table>
              <thead>
                <tr>
                  {writable && (
                    <th className="ix-pick">
                      <input
                        type="checkbox"
                        aria-label="选择本页未关闭问题"
                        disabled={loading || !selectable.length}
                        checked={!!selectable.length && picked.length === selectable.length}
                        onChange={(e) => select(e.target.checked ? selectable : [])}
                      />
                    </th>
                  )}
                  <th>问题 / 来源任务</th>
                  <th>分类</th>
                  <th>优先级</th>
                  <th>处理状态</th>
                  <th>责任人</th>
                  <th>截止日期</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((item) => {
                  const show = expanded === item.id
                  const due = item.due && item.due < date && item.status !== '已关闭'
                  return (
                    <Fragment key={item.id}>
                      <tr className={show ? 'cs-active' : ''}>
                        {writable && (
                          <td className="ix-pick">
                            <input
                              type="checkbox"
                              aria-label={'选择问题 ' + item.title}
                              disabled={loading || item.status === '已关闭'}
                              checked={picked.some((t) => t.id === item.id)}
                              onChange={(e) =>
                                select(
                                  e.target.checked
                                    ? [...picked, item]
                                    : picked.filter((t) => t.id !== item.id),
                                )
                              }
                            />
                          </td>
                        )}
                        <td className="cs-title">
                          <button
                            className="cs-expand"
                            title={item.title}
                            aria-expanded={show}
                            onClick={() => setExpanded(show ? '' : item.id)}
                          >
                            {show ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                            <span>{item.title}</span>
                          </button>
                          {item.task ? (
                            <button
                              className="cs-source"
                              title={taskNames.get(item.task) || item.task}
                              onClick={() => open(item.task)}
                            >
                              <Link2 size={12} />
                              <span>{taskNames.get(item.task) || item.task}</span>
                            </button>
                          ) : item.externalRef ? (
                            <button
                              className="cs-source"
                              onClick={() => showAction({ type: 'history', item })}
                            >
                              <FileSpreadsheet size={12} />
                              <span>
                                {item.externalRef.tracker} · {item.externalRef.external}
                                {item.externalRef.area ? ' · ' + item.externalRef.area : ''}
                              </span>
                            </button>
                          ) : item.scopeRef ? (
                            <button className="cs-source" onClick={() => showReturn(item.id)}>
                              <Link2 size={12} />
                              <span>送测退回 · 第 {item.scopeRef.revision} 次</span>
                            </button>
                          ) : item.trialRef ? (
                            <button className="cs-source" onClick={() => meeting(item.trialRef!.id)}>
                              <Link2 size={12} />
                              <span>
                                访谈验算 · 第 {item.trialRef.number} 轮 · {item.trialRef.topic}
                              </span>
                            </button>
                          ) : item.pgRef ? null : item.policyRef ? (
                            <button className="cs-source" onClick={() => policy(item.policyRef!)}>
                              发文比对 V{item.policyRef.source} → V{item.policyRef.target}
                            </button>
                          ) : item.customerRef ? (
                            <button className="cs-source" onClick={() => customer(item.customerRef!)}>
                              <Link2 size={12} />
                              <span>
                                客户字典 V{item.customerRef.version} ·{' '}
                                {item.customerRef.collection ? '采集缺口' : item.customerRef.term}
                              </span>
                            </button>
                          ) : item.batchRun ? (
                            <>
                              <button className="cs-source" onClick={() => batch(item.batchRun!.id)}>
                                <Link2 size={12} />
                                <span>交付批次 · V{item.batchRun.revision}</span>
                              </button>
                              {inquiry && !!item.deltaRefs?.length && (
                                <button className="cs-source" onClick={() => inquiry({ ticket: item.id })}>
                                  <Link2 size={12} />
                                  <span>差异调查 · {item.deltaRefs.length} 份</span>
                                </button>
                              )}
                            </>
                          ) : (
                            <span className="cs-source">手工登记 · {formatTime(item.created)}</span>
                          )}
                          {item.pgRef && (
                            <button className="cs-source" onClick={() => pg(item.pgRef!.id)}>
                              <Link2 size={12} />
                              <span>工程回执 · {item.pgRef.scene}</span>
                            </button>
                          )}
                        </td>
                        <td>{item.category}</td>
                        <td>
                          <span className={'cs-rank cs-level-' + priorities.indexOf(item.priority)}>
                            <Flag size={13} />
                            {item.priority}
                          </span>
                        </td>
                        <td>
                          <Progress value={item.status} />
                        </td>
                        <td title={item.owner}>{item.owner}</td>
                        <td className={due ? 'cs-late' : ''}>
                          {item.due || '—'}
                          {due && <small>已逾期</small>}
                        </td>
                        <td className="cs-row-tools">
                          <button className="link" onClick={() => edit(item)}>
                            {access.can('issue') ? '处理' : '查看'}
                          </button>
                          {item.task && (
                            <button
                              className="link"
                              disabled={!access.can('analysis')}
                              onClick={() => reuse(item.task)}
                            >
                              复测
                            </button>
                          )}
                          <button
                            className="icon-btn"
                            title="转为产品需求"
                            aria-label={'转为产品需求 ' + item.title}
                            disabled={!access.can('share')}
                            onClick={() => share(item, '产品需求')}
                          >
                            <Lightbulb size={16} />
                          </button>
                          <button
                            className="icon-btn"
                            title="沉淀知识"
                            aria-label={'沉淀知识 ' + item.title}
                            disabled={!access.can('share')}
                            onClick={() => share(item, '解决方案')}
                          >
                            <BookOpen size={16} />
                          </button>
                        </td>
                      </tr>
                      {show && (
                        <tr className="cs-detail">
                          <td colSpan={writable ? 8 : 7}>
                            <div className="cs-content">
                              <div>
                                <h4>原始证据</h4>
                                <p>{item.evidence || '未附证据'}</p>
                              </div>
                              <div>
                                <h4>
                                  最新进展 · {item.actor} · {formatTime(item.updated)}
                                </h4>
                                <p>{item.note || '暂无处理说明'}</p>
                                {item.retest && (
                                  <button className="link" onClick={() => open(item.retest)}>
                                    查看复测结果
                                    <ArrowUpRight size={14} />
                                  </button>
                                )}
                              </div>
                            </div>
                            <div className="cs-links">
                              <button className="link" onClick={() => investigate([item])}>
                                <Workflow size={15} />
                                查看归因线索
                              </button>
                              <button className="link" onClick={() => edit(item)}>
                                <History size={14} />
                                处理记录 ({item.history?.length || 0})
                              </button>
                              <button
                                className="link"
                                disabled={!access.can('share')}
                                onClick={() => share(item, '产品需求')}
                              >
                                <Lightbulb size={14} />
                                转为产品需求
                              </button>
                              <button
                                className="link"
                                disabled={!access.can('share')}
                                onClick={() => share(item, '解决方案')}
                              >
                                <BookOpen size={14} />
                                沉淀知识
                              </button>
                            </div>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  )
                })}
              </tbody>
            </table>
            {!data.items.length && (
              <div className="cs-empty">
                {loading ? <Spinner /> : active ? '没有符合条件的问题' : '项目暂无问题记录'}
              </div>
            )}
          </div>
        )}
        {!error && (
          <div className="cs-pages">
            <span>
              共 {data.total} 条 · 每页 {pageSize} 条
            </span>
            <button
              disabled={loading || page <= 1}
              className="icon-btn"
              aria-label="上一页"
              onClick={() => setPage(page - 1)}
            >
              <ChevronLeft size={15} />
            </button>
            {page} / {pages}
            <button
              disabled={loading || page >= pages}
              className="icon-btn"
              aria-label="下一页"
              onClick={() => setPage(page + 1)}
            >
              <ChevronRight size={15} />
            </button>
          </div>
        )}
      </section>
      {scopeTicket && (
        <ScopeRecord
          project={state.project}
          actor={actor}
          ticket={scopeTicket}
          close={() => showReturn('')}
          changed={() => {
            setReload((n) => n + 1)
            changed('送测退回单已更新')
          }}
          open={(id) => {
            showReturn('')
            open(id)
          }}
        />
      )}
      {action && (
        <IssueActions
          project={state.project}
          action={action}
          actor={actor}
          close={() => showAction(undefined)}
          done={(s) => {
            showAction(undefined)
            if (action.type === 'import') {
              setPage(1)
              setFilters(blankFilters)
            }
            select([])
            changed(s)
          }}
        />
      )}
    </div>
  )
}

type FormProps = {
  state: State
  item: Partial<Ticket>
  actor: string
  close: () => void
  saved: (item: Ticket) => void
  open: (taskId: string) => void
}

export function CaseForm({ state, item, actor, close, saved, open }: FormProps) {
  const access = useAccess()
  const existing = !!item.id
  const [seeSource, viewSource] = useState(false)
  const [returnView, showReturn] = useState(false)
  const [returnChanged, changed] = useState(false)
  const [fields, setFields] = useState({
    title: item.title || '',
    category: item.category || categories[0],
    actor: actor || item.actor || '',
    owner: item.owner || actor || '',
    priority: item.priority || '中',
    status: item.status || '待处理',
    due: item.due || '',
    note: item.note || '',
    task: item.task || '',
    retest: item.retest || '',
    evidence: item.evidence || '',
  })
  const [exception, setException] = useState('')
  const [scopeReason, setScopeReason] = useState('')
  const [scopeCompare, setScopeCompare] = useState<ScopeCompare | undefined>(item.scopeCompare)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const closed = fields.status === '已关闭'
  const closeBlocked = standaloneCloseBlocked(access.team, state.project)
  const history = [...(item.history || [])].reverse()
  useEffect(() => {
    if (!item.id || !fields.retest) return
    api<Ticket>('case-detail', { project: state.project, id: item.id, retest: fields.retest })
      .then((detail) => setScopeCompare(detail.scopeCompare))
      .catch(() => undefined)
  }, [fields.retest, item.id, state.project])
  function field(key: keyof typeof fields) {
    return {
      disabled: !access.can('issue'),
      value: fields[key],
      onChange: (event: { target: { value: string } }) => setFields({ ...fields, [key]: event.target.value }),
    }
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy || !access.can('issue')) return
    if (!fields.owner.trim() || !fields.title.trim() || !fields.actor.trim()) {
      setError('请填写标题、责任人和经办人')
      return
    }
    if (closed && !fields.note.trim()) {
      setError('请填写复测结论后再关闭问题')
      return
    }
    setBusy(true)
    setError('')
    try {
      const ticket = await api<Ticket>('cases', {
        project: state.project,
        id: item.id,
        version: item.version,
        ...fields,
        exception: closed ? exception : '',
        scopeReason: closed ? scopeReason : '',
      })
      saved(ticket)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  if (returnView && item.scopeRef && item.id)
    return (
      <ScopeRecord
        project={state.project}
        actor={actor}
        ticket={item.id}
        close={() => (returnChanged ? saved(item as Ticket) : showReturn(false))}
        changed={() => changed(true)}
        open={open}
      />
    )
  return (
    <Overlay
      title={
        <>
          <ClipboardList size={21} />
          <span>{!access.can('issue') ? '问题详情 · 只读' : existing ? '处理问题' : '登记问题'}</span>
          {existing && item.id && (
            <small title={item.id} className="cs-code">
              {recordCode(item.id)}
            </small>
          )}
        </>
      }
      size="wide cs-form"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          {error && (
            <span role="alert" className="form-error">
              {error}
            </span>
          )}
          <button type="button" disabled={busy} className="secondary" onClick={close}>
            取消
          </button>
          <button
            form="case-editor"
            disabled={busy || !access.can('issue')}
            type="submit"
            className="primary"
          >
            {busy ? <Spinner /> : <Check size={16} />}
            {existing ? '保存处理记录' : '确认登记'}
          </button>
        </>
      }
    >
      {item.externalRef && (
        <div className="ix-provenance">
          <button className="link" onClick={() => viewSource(true)}>
            <FileSpreadsheet size={15} />
            {item.externalRef.tracker} · {item.externalRef.external} · 来源快照
          </button>
          {seeSource && (
            <SourceHistory project={state.project} item={item as Ticket} close={() => viewSource(false)} />
          )}
        </div>
      )}
      <form id="case-editor" onSubmit={submit}>
        <label className="cs-full">
          问题标题
          <input {...field('title')} required maxLength={140} placeholder="简述涉及的报表、字段和异常现象" />
        </label>
        <label>
          问题分类
          <select {...field('category')}>
            <Options items={categories} />
          </select>
        </label>
        <label>
          优先级
          <select {...field('priority')}>
            <Options items={priorities} />
          </select>
        </label>
        <label>
          责任人
          <input {...field('owner')} required maxLength={40} />
        </label>
        <label>
          经办人
          <input {...field('actor')} disabled={access.team || !access.can('issue')} required maxLength={40} />
        </label>
        <label>
          处理状态
          <select {...field('status')}>
            <Options
              items={
                ((item.trialRef || item.scopeRef) && item.status !== '已关闭') ||
                (closeBlocked && item.status !== '已关闭')
                  ? statuses.filter((v) => v !== '已关闭')
                  : statuses
              }
            />
          </select>
        </label>
        {closeBlocked && item.status !== '已关闭' && <p className="cs-full">{CLOSE_TEAM}</p>}
        <label>
          截止日期
          <input type="date" {...field('due')} />
        </label>
        <div className="cs-full cs-task-label">
          <label>
            来源任务{existing ? '（已锁定）' : ''}
            <select {...field('task')} disabled={existing || !access.can('issue')}>
              <option value="">
                {item.scopeRef
                  ? '送测退回 · 第 ' + item.scopeRef.revision + ' 次'
                  : item.trialRef
                    ? '访谈验算 · 第 ' + item.trialRef.number + ' 轮'
                    : '手工登记'}
              </option>
              <TaskOptions state={state} value={fields.task} />
            </select>
          </label>
          {item.scopeRef && (
            <button className="link" type="button" onClick={() => showReturn(true)}>
              查看退回与重送记录 <ArrowUpRight size={14} />
            </button>
          )}
          {item.trialRef && <small>请在「需求访谈 → 验算问题」核对复测或变更依据后关单。</small>}
          {fields.task && (
            <button type="button" className="link" onClick={() => open(fields.task)}>
              查看结果
              <ArrowUpRight size={14} />
            </button>
          )}
        </div>
        <label className="cs-full">
          原始证据{existing ? '（已锁定）' : ''}
          <textarea
            {...field('evidence')}
            readOnly={existing}
            rows={3}
            maxLength={4000}
            placeholder="记录异常行号、期望值和实际值"
          />
        </label>
        {item.id && (
          <CaseReferences
            key={state.project + item.id}
            project={state.project}
            ticket={item.id}
            version={item.version}
            title={item.title || ''}
            evidence={fields.evidence}
            note={fields.note}
            append={(note) => setFields({ ...fields, note })}
          />
        )}
        <div className="cs-full cs-task-label">
          <label>
            关联复测任务
            <select {...field('retest')} disabled={!!item.scopeRef || !access.can('issue')}>
              <option value="">未关联</option>
              <TaskOptions state={state} value={fields.retest} retest />
            </select>
          </label>
          {fields.retest && (
            <button type="button" className="link" onClick={() => open(fields.retest)}>
              查看复测
              <ArrowUpRight size={14} />
            </button>
          )}
        </div>
        <label className="cs-full">
          {closed ? '复测结论（关闭必填）' : '处理说明'}
          <textarea
            {...field('note')}
            rows={3}
            required={closed}
            maxLength={2000}
            placeholder={closed ? '记录复测依据、结论和关闭原因' : '记录原因、修复动作及后续计划'}
          />
        </label>
        {closed && existing && item.status !== '已关闭' && scopeCompare && (
          <p className="cs-full">
            关闭前已比较原轮次与复测轮次：报告日 {scopeCompare.origin.day || '未限定'} →{' '}
            {scopeCompare.retest.day || '未限定'}；机构{' '}
            {scopeCompare.origin.orgs.join('、') || '未限定'} → {scopeCompare.retest.orgs.join('、') || '未限定'}
            ；材料摘要 {scopeCompare.origin.sha.slice(0, 12) || '未记录'} →{' '}
            {scopeCompare.retest.sha.slice(0, 12) || '未记录'}
            {scopeCompare.shrink ? '。范围缩小，须填写理由。' : '。'}
          </p>
        )}
        {closed && existing && item.status !== '已关闭' && (
          <label className="cs-full">
            范围缩小理由（报告日、机构范围缩小时必填）
            <textarea
              value={scopeReason}
              onChange={(e) => setScopeReason(e.target.value)}
              rows={2}
              maxLength={1000}
              placeholder="说明为何本次复测可以小于原报告日或机构范围，理由会随问题留存"
            />
          </label>
        )}
        {closed && existing && item.status !== '已关闭' && access.can('accept') && (
          <label className="cs-full">
            例外关闭理由（没有合格复测依据时填写）
            <textarea
              value={exception}
              onChange={(e) => setException(e.target.value)}
              rows={2}
              maxLength={1000}
              placeholder="说明不能复测的原因和已接受的风险，理由和审批人会随问题留存"
            />
          </label>
        )}
      </form>
      {!!history.length && (
        <section className="cs-history">
          <h3>
            <History size={16} />
            处理记录 · {history.length}
          </h3>
          {history.map((step, i) => {
            const snap: Partial<Ticket> = step
            return (
              <div key={i}>
                <div className="cs-step">
                  <Progress value={step.status} />
                  <strong>{step.actor}</strong>
                  <time>{formatTime(step.time)}</time>
                </div>
                {snap.title && <p>{snap.title}</p>}
                <small>
                  {step.category || '分类未记录'}　责任人 {step.owner}
                  {snap.priority && '　优先级 ' + snap.priority}
                  {snap.due && '　截止 ' + snap.due}
                </small>
                {step.note && <p>{step.note}</p>}
                {snap.closure && (
                  <small>
                    关闭依据 {snap.closure.kind}　核实人 {snap.closure.approver}
                    {snap.closure.reason && '　理由 ' + snap.closure.reason}
                    {snap.closure.scope &&
                      '　范围 ' +
                        (snap.closure.scope.origin.day || '未限定') +
                        '/' +
                        (snap.closure.scope.origin.orgs.join('、') || '未限定') +
                        ' → ' +
                        (snap.closure.scope.retest.day || '未限定') +
                        '/' +
                        (snap.closure.scope.retest.orgs.join('、') || '未限定')}
                  </small>
                )}
                {step.retest && (
                  <button type="button" className="link" onClick={() => open(step.retest)}>
                    <RotateCcw size={13} />
                    查看当次复测
                  </button>
                )}
              </div>
            )
          })}
        </section>
      )}
    </Overlay>
  )
}

type Reference = {
  id: string
  ticket?: string
  projectTickets?: string[]
  kind: '解决方案' | '产品需求' | '测试规则'
  title: string
  area: string
  context: string
  solution: string
  acceptance: string
  version: number
  adopted: number | null
  status: string
  release?: string
}

// Match Chinese character pairs and field identifiers locally. Issue evidence is never sent to the knowledge API.
function terms(text: string) {
  const result = new Set<string>()
  for (const word of text.toLowerCase().match(/[a-z0-9_]+|[\p{Script=Han}]+/gu) || []) {
    if (/^[a-z0-9_]+$/.test(word)) {
      if (/[a-z]/.test(word)) result.add(word)
    } else for (let i = 0; i < word.length - 1; i++) result.add(word.slice(i, i + 2))
  }
  return result
}

function CaseReferences({
  project,
  ticket,
  version,
  title,
  evidence,
  note,
  append,
}: {
  project: string
  ticket: string
  version?: number
  title: string
  evidence: string
  note: string
  append: (note: string) => void
}) {
  const [items, setItems] = useState<Reference[]>()
  const [privateMatches, matches] = useState<{ theme: string; matches: Suggestion[] }>()
  const [matching, wait] = useState(false)
  const access = useAccess()
  async function localSuggestions() {
    if (!version || matching) return
    wait(true)
    try {
      matches(await dx(project, 'related', { id: ticket, version }))
    } catch (e) {
      setError((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const [query, setQuery] = useState('')
  const [limit, setLimit] = useState(3)
  useEffect(() => {
    let active = true
    setError('')
    api<Reference[]>('knowledge', { project, op: 'list' })
      .then((list) => {
        if (active) setItems(list)
      })
      .catch((e) => {
        if (active) setError(e.message)
      })
    return () => {
      active = false
    }
  }, [project, retry])
  const related = items?.filter(
    (x) => x.kind === '产品需求' && (x.ticket === ticket || x.projectTickets?.includes(ticket)),
  )
  const ranked = useMemo(() => {
    const subject = terms(title)
    const clues = terms(evidence)
    return (items || [])
      .filter((x) => x.kind === '解决方案')
      .map((item) => {
        const text = [item.title, item.area, item.context, item.solution, item.acceptance]
          .join(' ')
          .toLowerCase()
        let score = (item.ticket === ticket ? 100 : 0) + (item.adopted ? 2 : 0)
        for (const word of terms(text)) {
          if (subject.has(word)) score += 3
          else if (clues.has(word)) score++
        }
        return { item, text, score }
      })
      .sort((a, b) => b.score - a.score)
  }, [items, ticket, title, evidence])
  const keywords = query.trim().toLowerCase().split(/\s+/).filter(Boolean)
  const options = ranked.filter((x) =>
    keywords.length ? keywords.every((k) => x.text.includes(k)) : x.score > 0,
  )
  return (
    <section className="cs-full cs-references">
      {version && (
        <button type="button" className="link" disabled={matching} onClick={localSuggestions}>
          {matching ? <Spinner /> : <Workflow size={15} />}查找本项目已复核方案
        </button>
      )}
      {privateMatches && (
        <p>
          {privateMatches.theme} · 找到 {privateMatches.matches.length} 项有效复盘
        </p>
      )}
      {privateMatches?.matches.map((r) => {
        const ref = '参考归因复盘 ' + shortId(r)
        const candidate = [note, ref, r.solution, r.prevention].filter(Boolean).join('\n')
        const included = note.includes(ref)
        return (
          <details key={r.id}>
            <summary>
              {r.title} · V{r.version}
            </summary>
            <p>{r.solution}</p>
            <p>{r.prevention}</p>
            <button
              type="button"
              disabled={!access.can('issue') || candidate.length > 2000 || included}
              className="link"
              onClick={() => append(candidate)}
            >
              {included
                ? '已引用'
                : candidate.length > 2000
                  ? '超过说明长度，需精简后引用'
                  : '引用项目处理方案'}
            </button>
          </details>
        )
      })}
      {related?.map((x) => (
        <article key={x.id}>
          <h4>
            <Lightbulb size={15} />
            关联产品需求 <span>{x.status}</span>
          </h4>
          <strong>
            {x.title} · V{x.version}
            {x.release && ' · ' + x.release}
          </strong>
          <p>{x.solution}</p>
          <small>验收标准　{x.acceptance}</small>
        </article>
      ))}
      <h4>
        <BookOpen size={15} />
        相关解决方案
        <input
          type="search"
          aria-label="搜索解决方案"
          value={query}
          placeholder="搜索标题、模块或关键词"
          onKeyDown={(e) => {
            if (e.key === 'Enter') e.preventDefault()
          }}
          onChange={(e) => {
            setQuery(e.target.value)
            setLimit(3)
          }}
        />
      </h4>
      {error ? (
        <div role="alert">
          {error}{' '}
          <button type="button" className="link" onClick={() => setRetry(retry + 1)}>
            重新加载
          </button>
        </div>
      ) : !items ? (
        <Spinner />
      ) : options.length ? (
        <>
          {options.slice(0, limit).map(({ item: x }) => {
            const ref = '《' + x.title + '》 V' + x.version
            const prefix = (note ? '\n' : '') + ref + ' · '
            const acceptance = '\n验收标准　'
            const room = 2000 - note.length - prefix.length - acceptance.length
            const partial = room < x.solution.length + x.acceptance.length
            const unavailable = partial && room < 60
            const solutionSize = Math.min(
              x.solution.length,
              Math.max(Math.floor(room * 0.7), room - x.acceptance.length),
            )
            const excerpt = (s: string, n: number) =>
              s.length <= n ? s : s.slice(0, n - 1).replace(/[\ud800-\udbff]$/, '') + '…'
            const added = note.includes(ref)
            return (
              <details key={x.id}>
                <summary>
                  {x.title} · V{x.version}
                  {x.adopted && <span>项目已引用 V{x.adopted}</span>}
                </summary>
                <small>
                  {x.area} · {x.context}
                </small>
                <p>{x.solution}</p>
                <small>验收标准　{x.acceptance}</small>
                <div>
                  <button
                    type="button"
                    className="link"
                    disabled={added || unavailable}
                    onClick={() =>
                      append(
                        note +
                          prefix +
                          excerpt(x.solution, solutionSize) +
                          acceptance +
                          excerpt(x.acceptance, room - solutionSize),
                      )
                    }
                  >
                    {added ? <Check size={14} /> : <Plus size={14} />}
                    {added ? '已写入说明' : partial ? '引用方案摘录' : '引用到处理说明'}
                  </button>
                  {!added && (
                    <small>
                      {unavailable
                        ? '说明剩余空间不足，请先精简。'
                        : partial
                          ? '将截取部分方案和验收标准，保留原说明。'
                          : '保存问题时保留此版本内容'}
                    </small>
                  )}
                </div>
              </details>
            )
          })}
          {limit < options.length && (
            <button type="button" className="link" onClick={() => setLimit(limit + 5)}>
              查看更多方案
            </button>
          )}
        </>
      ) : (
        <small>{keywords.length ? '没有匹配的方案' : '暂无相似方案，可输入关键词查找。'}</small>
      )}
    </section>
  )
}
