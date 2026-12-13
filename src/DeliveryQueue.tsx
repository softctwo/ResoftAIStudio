import { useEffect, useRef, useState } from 'react'
import {
  ArrowUpRight,
  ChevronLeft,
  ChevronRight,
  CircleCheck,
  Inbox,
  Database,
  FlaskConical,
  FileSearch,
  GitCompareArrows,
  ShieldCheck,
  TableProperties,
  RefreshCw,
  Search,
  X,
} from 'lucide-react'
import { api, formatTime } from './domain'
import { Spinner } from './common'
import { workTypes, workIcons, type WorkItem, type Target } from './Worklist'
import './delivery-queue.css'

const agentIcons: Partial<Record<string, typeof Inbox>> = {
  metadata: Database,
  test: FlaskConical,
  policy: FileSearch,
  compare: GitCompareArrows,
  detail: TableProperties,
  cross: ShieldCheck,
  compliance: ShieldCheck,
}
const flows = ['全部环节', '访谈与取数', '规则与治理', '比对与补录', '交付与复用'] as const
function phase(x: WorkItem) {
  const id = x.agent || x.kind
  if (
    ['policy', 'metadata', 'etl', 'brief', 'meeting', 'interview', 'requirement', 'pg', 'standard'].includes(
      id,
    )
  )
    return 1
  if (['test', 'govern', 'rulebook', 'compliance', 'cross'].includes(id)) return 2
  if (['batch', 'delta', 'ledger', 'diagnosis', 'compare', 'cause', 'detail'].includes(id)) return 3
  return 4
}
type Lane = 'todo' | 'drafts'
type Listing = { items: WorkItem[]; more: Target['kind'][] }
type Snapshot = { todo: Listing; drafts: Listing; limit: number }
type Props = {
  project: string
  revision: string
  goto: (page: string) => void
  open: (item: Target) => Promise<void>
  inbox: () => void
}
const size = 5
const amount = (list?: Listing) => (list ? list.items.length + (list.more.length ? '+' : '') : '—')
export function DeliveryQueue({ project, open, goto, inbox, revision }: Props) {
  const [data, set] = useState<Snapshot>()
  const [refresh, bump] = useState(0)
  const [busy, load] = useState(false)
  const [opening, wait] = useState(false)
  const [failure, fail] = useState('')
  const [lane, select] = useState<Lane>('todo')
  const [query, find] = useState('')
  const [scope, filter] = useState(0)
  const [index, page] = useState(0)
  const selected = useRef(false)
  const [last, stamp] = useState(0)
  const [term, search] = useState('')
  useEffect(() => {
    const timeout = setTimeout(
      () => {
        search(query.trim())
        page(0)
      },
      query ? 220 : 0,
    )
    return () => clearTimeout(timeout)
  }, [query])
  useEffect(() => {
    let live = true,
      pending = false
    async function check() {
      if (pending) return
      pending = true
      load(true)
      try {
        const result = await api<Snapshot>('worklist', { project, op: 'desk', q: term })
        if (!live) return
        if (!selected.current && !term && !result.todo.items.length && result.drafts.items.length)
          select('drafts')
        selected.current = true
        set(result)
        stamp(Date.now() / 1000)
        fail('')
      } catch (e) {
        if (live) {
          fail((e as Error).message)
          set(undefined)
        }
      } finally {
        if (live) load(false)
        pending = false
      }
    }
    void check()
    const tick = () => {
      if (!document.hidden) void check()
    }
    const id = setInterval(tick, 60000)
    document.addEventListener('visibilitychange', tick)
    return () => {
      live = false
      clearInterval(id)
      document.removeEventListener('visibilitychange', tick)
    }
  }, [project, term, refresh, revision])
  const list = data?.[lane]
  const count = list?.items.length || 0
  const chosen = list?.items.filter((item) => !scope || phase(item) === scope) || []
  const pages = Math.max(1, Math.ceil(chosen.length / size))
  const ix = Math.min(index, pages - 1)
  const entries = chosen.slice(ix * size, (ix + 1) * size)
  function reset() {
    filter(0)
    find('')
    page(0)
  }
  async function launch(item: WorkItem) {
    wait(true)
    try {
      await open(item)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  function change(to: Lane) {
    selected.current = true
    page(0)
    select(to)
    filter(0)
  }
  return (
    <section className="card dq-card" aria-label="项目工作清单" aria-busy={busy || opening}>
      <div className="dq-head">
        <div className="dq-tabs">
          {(['todo', 'drafts'] as const).map((k) => (
            <button
              type="button"
              key={k}
              aria-label={k === 'todo' ? '交付待办' : '项目草稿'}
              aria-pressed={lane === k}
              onClick={() => change(k)}
            >
              {k === 'todo' ? '交付待办' : '项目草稿'}
              <span>{amount(data?.[k])}</span>
            </button>
          ))}
        </div>
        <div className="dq-util">
          <button
            className="icon-btn"
            aria-label="刷新项目工作清单"
            title={last ? '上次更新 ' + formatTime(last) : '刷新'}
            disabled={busy}
            onClick={() => bump((v) => v + 1)}
          >
            {busy ? <Spinner /> : <RefreshCw size={15} />}
          </button>
          <button className="link" onClick={inbox} aria-label="查看通知">
            通知中心
            <ArrowUpRight size={14} />
          </button>
        </div>
      </div>
      <div className="dq-toolbar">
        <select
          aria-label="按交付环节筛选"
          value={scope}
          onChange={(e) => {
            page(0)
            filter(Number(e.target.value))
          }}
        >
          {flows.map((f, i) => (
            <option key={f} value={i}>
              {f}
              {i > 0 && list ? ' · ' + list.items.filter((item) => phase(item) === i).length : ''}
            </option>
          ))}
        </select>
        <label className="dq-find">
          <Search size={15} />
          <input
            aria-label="搜索交付事项"
            placeholder="查找事项、编号或负责人"
            value={query}
            maxLength={100}
            onChange={(e) => find(e.target.value)}
          />
          {query && (
            <button className="icon-btn" aria-label="清空工作清单搜索" onClick={() => find('')}>
              <X size={14} />
            </button>
          )}
        </label>
      </div>
      {failure && (
        <div role="alert" className="form-error">
          {failure}
        </div>
      )}
      <div className="dq-list">
        {!list && !failure && (
          <div className="dq-empty">
            <Spinner />
            正在读取项目清单…
          </div>
        )}
        {list &&
          entries.map((r) => {
            const Icon = (r.agent && agentIcons[r.agent]) || workIcons[r.kind] || Inbox
            const repeated = entries.some(
              (other) => other !== r && other.title === r.title && other.kind === r.kind,
            )
            const type = workTypes[r.kind] || '事项'
            const tone =
              r.rank === 0
                ? 'urgent'
                : r.rank === 1 || r.action === '已退回'
                  ? 'watch'
                  : lane === 'todo'
                    ? 'live'
                    : 'draft'
            return (
              <button
                type="button"
                key={r.kind + '-' + r.id}
                disabled={opening || busy || query.trim() !== term}
                className={'dq-row dq-p' + phase(r)}
                onClick={() => launch(r)}
                title={r.title + ' · ' + r.meta + ' · ' + formatTime(r.updated) + ' · ' + r.id}
              >
                <span className="dq-icon">
                  <Icon size={17} />
                </span>
                <span className="dq-desc">
                  <strong>{r.title}</strong>
                  <small>
                    {repeated ? '#' + r.id.slice(0, 8) + '　' : ''}
                    {r.demo ? '演练 · ' : ''}
                    {type}　{r.meta}
                  </small>
                </span>
                <span className={'dq-action ' + tone}>{r.action}</span>
                <span className="dq-time" title={'记录时间 ' + formatTime(r.updated)}>
                  {formatTime(r.updated).slice(5, 10)}
                </span>
                <ChevronRight size={15} />
              </button>
            )
          })}
        {list && !entries.length && (
          <div className="dq-empty">
            <CircleCheck size={30} />
            <b>{term || scope ? '没有匹配的事项' : lane === 'todo' ? '暂无交付待办' : '暂无项目草稿'}</b>
            {term || scope ? (
              <button className="link" onClick={reset}>
                清除筛选
              </button>
            ) : lane === 'todo' && data?.drafts.items.length ? (
              <button className="link" onClick={() => change('drafts')}>
                查看项目草稿
              </button>
            ) : (
              <span>从需求访谈开始，或在下方选择实施环节。</span>
            )}
          </div>
        )}
      </div>
      {list && !!list.more.length && (
        <p className="dq-bound">
          {list.more.map((k) => workTypes[k]).join('、')} 各列前 {data?.limit} 项。可输入关键词缩小范围。
        </p>
      )}
      <div className="dq-foot">
        <small>{lane === 'todo' ? '优先显示紧急事项，问题单另计' : '仅显示最新草稿和筹备中的提纲'}</small>
        <div>
          {scope ? chosen.length + ' / ' + count + ' 项　' : ''}
          <button
            className="icon-btn"
            aria-label="工作清单上一页"
            disabled={!ix}
            onClick={() => page(ix - 1)}
          >
            <ChevronLeft size={15} />
          </button>
          {ix + 1} / {pages}
          <button
            className="icon-btn"
            aria-label="工作清单下一页"
            disabled={ix + 1 >= pages}
            onClick={() => page(ix + 1)}
          >
            <ChevronRight size={15} />
          </button>
        </div>
      </div>
      <div className="dq-launch">
        {['需求访谈', '质量规则', '数据测试', '差异调查', '补录台账', '项目交付'].map((k) => (
          <button className="link" aria-label={'前往' + k} key={k} onClick={() => goto(k)}>
            {k}
            <ArrowUpRight size={12} />
          </button>
        ))}
      </div>
    </section>
  )
}
