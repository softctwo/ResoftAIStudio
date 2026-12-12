import { useEffect, useRef, useState, type ReactNode } from 'react'
import {
  ArrowRight,
  Check,
  ChevronRight,
  Clock3,
  Ellipsis,
  FileText,
  LoaderCircle,
  Search,
  TriangleAlert,
  X,
} from 'lucide-react'
import { agents, formatTime, statuses, type Kind, type Task } from './domain'

export function Icon({ kind }: { kind: Kind }) {
  const slot = agents[kind][2]
  return (
    <span
      aria-hidden="true"
      className="agent-icon"
      style={{ backgroundPosition: ((slot % 4) * 100) / 3 + '% ' + (slot >= 4 ? 100 : 0) + '%' }}
    />
  )
}
export function Spinner() {
  return <LoaderCircle className="spin" size={18} />
}
export function Status({ value }: { value: Task['status'] }) {
  const Glyph = { done: Check, running: LoaderCircle, failed: TriangleAlert, waiting: Clock3 }[value]
  return (
    <span className={'status ' + value}>
      <Glyph size={14} className={value === 'running' ? 'spin' : ''} />
      {statuses[value]}
    </span>
  )
}
export function Overlay({
  title,
  onClose,
  children,
  footer,
  size = '',
}: {
  title: ReactNode
  onClose: () => void
  children: ReactNode
  footer?: ReactNode
  size?: string
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const root = ref.current!
    root.showModal()
    return () => root.close()
  }, [])
  return (
    <dialog
      ref={ref}
      className={'overlay ' + size}
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
      onClick={(e) => {
        if (e.target === ref.current) onClose()
      }}
    >
      <div className="dialog-panel">
        <header className="modal-header">
          <h2>{title}</h2>
          <button aria-label="关闭" className="icon-btn" onClick={onClose}>
            <X size={20} />
          </button>
        </header>
        <div className="dialog-body">{children}</div>
        {footer && <footer className="modal-footer">{footer}</footer>}
      </div>
    </dialog>
  )
}
export function Filter({
  value,
  change,
  placeholder = '搜索任务名称、智能体',
}: {
  value: string
  change: (v: string) => void
  placeholder?: string
}) {
  return (
    <label className="filter">
      <Search size={17} />
      <input placeholder={placeholder} value={value} onChange={(e) => change(e.target.value)} />
      {value && (
        <button aria-label="清空搜索" onClick={() => change('')}>
          <X size={16} />
        </button>
      )}
    </label>
  )
}
export function Grid({ list, choose }: { list: Kind[]; choose: (k: Kind) => void }) {
  return (
    <div className="agent-grid">
      {list.map((k) => (
        <button className="agent-card" key={k} onClick={() => choose(k)}>
          <Icon kind={k} />
          <div>
            <strong>{agents[k][0]}</strong>
            <small>{agents[k][1]}</small>
          </div>
        </button>
      ))}
    </div>
  )
}
export function Empty({ children }: { children: ReactNode }) {
  return (
    <div className="empty">
      <FileText size={32} strokeWidth={1.4} />
      {children}
    </div>
  )
}
export function TaskTable({
  list,
  open,
  all,
  more,
}: {
  list: Task[]
  open: (t: Task) => void
  all?: () => void
  more: (t: Task, action: string) => void
}) {
  const [menu, setMenu] = useState('')
  useEffect(() => {
    const hide = () => setMenu('')
    window.addEventListener('click', hide)
    return () => window.removeEventListener('click', hide)
  }, [])
  return (
    <section className="card task-box">
      {all && (
        <div className="section-title">
          <h2>最近任务</h2>
          <button className="link" onClick={all}>
            查看全部 <ArrowRight size={16} />
          </button>
        </div>
      )}
      {list.length ? (
        <div className="task-list">
          <div className="task-row table-label">
            <span>任务名称</span>
            <span>执行智能体</span>
            <span>状态</span>
            <span>创建时间</span>
            <span>操作</span>
          </div>
          {list.map((t) => (
            <div key={t.id} className="task-row data-row" onClick={() => open(t)}>
              <button className="task-title">
                <FileText size={18} />
                <span title={t.title}>{t.title}</span>
              </button>
              <div className="task-agent">
                <Icon kind={t.kind} />
                {t.agent}
              </div>
              <div>
                <Status value={t.status} />
              </div>
              <time>{formatTime(t.created)}</time>
              <div className="actions">
                <button
                  className="icon-btn"
                  aria-label={t.title + ' 操作'}
                  onClick={(e) => {
                    e.stopPropagation()
                    setMenu(menu === t.id ? '' : t.id)
                  }}
                >
                  <Ellipsis size={21} />
                </button>
                {menu === t.id && (
                  <div className="popup action-pop" onClick={(e) => e.stopPropagation()}>
                    {['查看详情', '复用参数', ...(t.filename ? ['下载成果'] : [])].map((a) => (
                      <button
                        key={a}
                        onClick={() => {
                          setMenu('')
                          more(t, a)
                        }}
                      >
                        {a}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>
          ))}
        </div>
      ) : (
        <Empty>这里还没有任务，选择智能体开始实施</Empty>
      )}
    </section>
  )
}
export function GroupList({ list, choose }: { list: Kind[]; choose: (k: Kind) => void }) {
  return (
    <div className="choice-list">
      {list.map((k) => (
        <button key={k} onClick={() => choose(k)}>
          <Icon kind={k} />
          <div>
            <strong>{agents[k][0]}</strong>
            <small>{agents[k][1]}</small>
          </div>
          <ChevronRight size={17} />
        </button>
      ))}
    </div>
  )
}
