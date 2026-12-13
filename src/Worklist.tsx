import { useEffect, useRef, useState } from 'react'
import {
  ArrowUpRight,
  BookMarked,
  CheckCheck,
  ClipboardList,
  Database,
  FileText,
  GitCompareArrows,
  GitPullRequest,
  Inbox,
  Lightbulb,
  Search,
  Sparkles,
  TicketCheck,
  X,
} from 'lucide-react'
import { agents, api, formatTime, kinds, type State } from './domain'
import { Overlay, Spinner } from './common'
import './worklist.css'

export const workTypes = {
  case: '问题',
  govern: '分组整改',
  diagnosis: '归因复盘',
  requirement: '监管要求',
  brief: '会前提纲',
  meeting: '需求访谈',
  rulebook: '质量规则',
  delta: '差异调查',
  ledger: '补录台账',
  interview: '访谈批次',
  dossier: '项目交接',
  register: '报表范围',
  schedule: '实施计划',
  task: '任务',
  batch: '批次',
  product: '产品需求',
  standard: '标准接口',
  standardReview: '接口复核',
  pg: '工程回执',
  review: '共享复核',
  knowledge: '知识',
  field: '字段',
  customer: '客户元数据',
  agent: '智能体',
}
const types = workTypes
export const workIcons = {
  case: TicketCheck,
  govern: CheckCheck,
  diagnosis: GitPullRequest,
  requirement: FileText,
  brief: ClipboardList,
  meeting: ClipboardList,
  rulebook: CheckCheck,
  delta: GitCompareArrows,
  ledger: Database,
  interview: ClipboardList,
  dossier: CheckCheck,
  register: ClipboardList,
  schedule: ClipboardList,
  task: FileText,
  batch: GitCompareArrows,
  product: Lightbulb,
  standard: Database,
  standardReview: GitPullRequest,
  pg: FileText,
  review: GitPullRequest,
  knowledge: BookMarked,
  field: Database,
  customer: Database,
  agent: Sparkles,
}
const icons = workIcons
type Type = keyof typeof types
export type Target = {
  collection?: string
  baseline?: string
  group?: string
  kind: Type
  id: string
  term?: string
  task?: string
  removed?: boolean
}
export type WorkItem = Target & {
  agent?: string
  demo?: boolean
  title: string
  meta: string
  action: string
  updated: number
  rank: number
}
type Item = WorkItem
type Result = { items: Item[]; limit: number }
type Props = { state: State; inbox: boolean; close: () => void; onSelect: (item: Target) => Promise<void> }

export function useBadge(state: State | undefined, page: string, modal: string, locked: boolean) {
  const [active, set] = useState(false)
  const project = state?.project
  const known =
    state &&
    (state.tasks.some((t) => ['waiting', 'failed'].includes(t.status)) ||
      state.caseStats.total > state.caseStats.closed)
  useEffect(() => {
    if (!project || locked || known) return
    let live = true
    async function poll() {
      if (document.hidden) return
      try {
        const { active } = await api<{ active: boolean }>('worklist', { project, op: 'badge' })
        if (live) set(active)
      } catch {
        if (live) set(false)
      }
    }
    void poll()
    const timer = window.setInterval(poll, 60000)
    document.addEventListener('visibilitychange', poll)
    return () => {
      live = false
      clearInterval(timer)
      document.removeEventListener('visibilitychange', poll)
    }
  }, [project, page, modal, locked, known])
  return !!known || active
}

export function Worklist({ state, inbox, close, onSelect }: Props) {
  const [q, search] = useState('')
  const [filter, choose] = useState('')
  const [selected, select] = useState(0)
  const [busy, loading] = useState(true)
  const [opening, wait] = useState(false)
  const [error, fail] = useState('')
  const [result, set] = useState<Result>({ items: [], limit: 40 })
  const input = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const scope = state.projects.find((p) => p.id === state.project)?.name
  useEffect(() => {
    input.current?.focus()
  }, [])
  useEffect(() => {
    let live = true
    loading(true)
    const timer = window.setTimeout(
      () =>
        api<Result>('worklist', { project: state.project, op: inbox ? 'inbox' : 'search', q })
          .then((data) => {
            if (!live) return
            set(data)
            select(0)
            fail('')
          })
          .catch((e) => {
            if (live) {
              fail(e.message)
              set({ items: [], limit: 40 })
            }
          })
          .finally(() => {
            if (live) loading(false)
          }),
      q ? 180 : 0,
    )
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [state.project, inbox, q])
  const items: Item[] = [...result.items]
  if (!inbox)
    for (const k of kinds) {
      if (!agents[k].join(' ').toLowerCase().includes(q.trim().toLowerCase())) continue
      items.push({
        id: k,
        kind: 'agent',
        title: agents[k][0],
        meta: agents[k][1],
        updated: 0,
        rank: 5,
        action: '新建任务',
      })
    }
  const groups = (Object.keys(types) as Type[]).filter((k) => items.some((x) => x.kind === k))
  const rows = items.filter((i) => !filter || filter === i.kind)
  useEffect(() => {
    list.current?.querySelector('[data-selected=true]')?.scrollIntoView({ block: 'nearest' })
  }, [selected, filter, result])
  async function run(i: Item) {
    if (busy || opening) return
    wait(true)
    fail('')
    try {
      await onSelect(i)
    } catch (e) {
      fail((e as Error).message)
      wait(false)
    }
  }
  return (
    <Overlay
      size="wide wl"
      title={
        <>
          {inbox ? <Inbox size={18} /> : <Search size={18} />}
          {inbox ? '项目待办' : '工作台搜索'}
        </>
      }
      onClose={close}
    >
      <div className="wl-box">
        <div className="wl-input">
          <Search size={17} />
          <input
            ref={input}
            aria-label={inbox ? '筛选待办' : '搜索项目'}
            type="search"
            value={q}
            maxLength={100}
            placeholder={inbox ? '按标题、编号或责任人筛选' : '搜索问题、字段、文件、批次、知识或需求编号'}
            onChange={(e) => {
              search(e.target.value)
              choose('')
              select(0)
            }}
            onKeyDown={(e) => {
              if (e.nativeEvent.isComposing || !rows.length || busy) return
              if (['ArrowUp', 'ArrowDown'].includes(e.key)) {
                e.preventDefault()
                select((selected + rows.length + (e.key === 'ArrowDown' ? 1 : -1)) % rows.length)
              }
              if (e.key === 'Enter' && rows[selected]) {
                e.preventDefault()
                void run(rows[selected])
              }
            }}
          />
          {busy || opening ? (
            <Spinner />
          ) : (
            q && (
              <button
                aria-label="清空搜索"
                onClick={() => {
                  search('')
                  choose('')
                  input.current?.focus()
                }}
              >
                <X size={15} />
              </button>
            )
          )}
        </div>
        <div className="wl-groups">
          <button
            aria-pressed={!filter}
            onClick={() => {
              choose('')
              select(0)
              input.current?.focus()
            }}
          >
            全部
          </button>
          {groups.map((k) => (
            <button
              key={k}
              aria-pressed={filter === k}
              onClick={() => {
                choose(k === filter ? '' : k)
                select(0)
                input.current?.focus()
              }}
            >
              {types[k]} <span>{items.filter((x) => x.kind === k).length}</span>
            </button>
          ))}
        </div>
        {error && <div className="form-error">{error}</div>}
        <div className="wl-rows" ref={list} aria-busy={busy}>
          {!busy && !rows.length && !error && (
            <div className="wl-empty">
              <CheckCheck size={25} />
              {q || filter ? '没有符合条件的记录' : '本项目暂时没有待办'}
            </div>
          )}
          {rows.map((row, i) => {
            const Icon = icons[row.kind]
            return (
              <button
                disabled={busy || opening}
                data-selected={selected === i}
                onFocus={() => select(i)}
                onClick={() => void run(row)}
                key={row.kind + row.id + i}
              >
                <i className={'wl-' + row.kind}>
                  <Icon size={17} />
                </i>
                <div>
                  <strong>{row.title}</strong>
                  <small>
                    {types[row.kind]}　·　{row.meta}
                  </small>
                </div>
                <span className={inbox && row.rank <= 1 ? 'wl-important' : ''}>
                  {row.action}
                  {row.updated > 0 && <small>{formatTime(row.updated)}</small>}
                </span>
                <ArrowUpRight size={14} />
              </button>
            )
          })}
        </div>
        <div className="wl-bottom">
          <span>
            {scope}　·　{inbox ? '按紧急程度排序' : '含公司已共享内容'}　·　每类最多 {result.limit} 项
          </span>
          <span>↑ ↓ 选择　↵ 打开</span>
        </div>
      </div>
    </Overlay>
  )
}
