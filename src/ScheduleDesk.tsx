import { useState, useEffect } from 'react'
import {
  CalendarRange,
  Download,
  History,
  ArrowUpRight,
  ChevronRight,
  Milestone,
  Save,
  CloudCog,
} from 'lucide-react'
import { useAccess } from './Access'
import { formatTime } from './domain'
import { Spinner, Overlay } from './common'
import {
  schedule,
  calendar,
  plus,
  progress,
  phases,
  downloadPlan,
  type Stage,
  type Account,
  type Plan,
  type Version,
  type Board,
} from './schedule'
import './quality.css'
import './schedule.css'

type Props = {
  project: string
  actor: string
  board: Board
  start: string
  close: () => void
  refresh: (b: Board) => void
  switchProject: (id: string) => void
  goto: (key: string) => void
}

function chart(items: Stage[]) {
  const rows = items.filter((x) => x.start && x.due && x.status !== '不适用' && x.due >= x.start)
  if (!rows.length) return
  const start = rows.map((i) => i.start).sort()[0]
  const end = rows
    .map((i) => i.due)
    .sort()
    .at(-1)!
  const span = calendar(end) - calendar(start) + 1
  function offset(s: string) {
    return ((calendar(s) - calendar(start)) * 100) / span
  }
  return { start, end, span, offset }
}

function Timeline({
  items,
  today,
  index,
  select,
}: {
  items: Stage[]
  today: string
  index: number
  select: (n: number) => void
}) {
  const c = chart(items)
  const marks = c ? Math.min(5, c.span) : 0
  return (
    <div className="sc-list">
      <div className="sc-row sc-head">
        <span>实施阶段</span>
        <span className="sc-labels">
          {c
            ? Array.from({ length: marks }, (_, i) => {
                const day = plus(c.start, Math.floor((i * (c.span - 1)) / (marks - 1 || 1)))
                return (
                  <small key={i} title={day}>
                    {c.span > 300 ? day.slice(0, 7) : day.slice(5).replace('-', '/')}
                  </small>
                )
              })
            : '计划区间'}
        </span>
        <span>阶段状态</span>
      </div>
      {items.map((s, i) => {
        const active = s.status !== '不适用' && s.status !== '已完成'
        const bad = active && (s.status === '受阻' || (!!s.due && s.due < today))
        return (
          <button
            key={s.id}
            className={'sc-row ' + (i === index ? 'current' : '')}
            onClick={() => select(i)}
            aria-pressed={i === index}
          >
            <span>
              <b>{phases[i]}</b>
              <small>{s.owner || '待分派'}</small>
            </span>
            <div className="sc-track" title={s.start + ' — ' + s.due}>
              {c && s.start && s.due && s.due >= s.start && s.status !== '不适用' && (
                <span
                  className={
                    bad ? 'danger' : s.status === '已完成' ? 'done' : s.status === '推进中' ? 'started' : ''
                  }
                  style={{
                    left: c.offset(s.start) + '%',
                    width: ((calendar(s.due) - calendar(s.start) + 1) * 100) / c.span + '%',
                  }}
                />
              )}
              {c && today >= c.start && today <= c.end && (
                <i title="今天" style={{ left: c.offset(today) + '%' }} />
              )}
            </div>
            <span>
              <small
                className={'qa-tag ' + (bad ? 'bad' : s.status === '已完成' ? 'ok' : !active ? 'hold' : '')}
              >
                {s.status}
              </small>
              {s.due && active && s.due < today && (
                <small className="sc-late">逾期 {calendar(today) - calendar(s.due)} 天</small>
              )}
            </span>
          </button>
        )
      })}
    </div>
  )
}

function Portfolio({ data, id, visit }: { data: Account[]; id: string; visit: (key: string) => void }) {
  const [q, filter] = useState('')
  const [risks, only] = useState(false)
  const pressure = (x: Account) => x.issues.high + x.issues.overdue + x.plan.late + x.plan.blocked
  const result = data
    .filter((r) => (!risks || pressure(r)) && r.name.toLowerCase().includes(q.trim().toLowerCase()))
    .sort((a, b) => pressure(b) - pressure(a))
  return (
    <div className="qa qa-stack sc-dialog">
      <div className="qa-info">
        {data.length} 个可访问项目 · 仅汇总计划和问题数量，点击项目进入对应工作台。
      </div>
      <div className="qa-line sc-filters">
        <input
          aria-label="筛选项目"
          type="search"
          placeholder="搜索项目名称"
          value={q}
          onChange={(e) => filter(e.target.value)}
        />
        <label className="qa-consent">
          <input type="checkbox" checked={risks} onChange={(e) => only(e.target.checked)} />
          只看受阻、逾期或有高优先级问题的项目
        </label>
      </div>
      <div className="qa-scroll">
        <table>
          <thead>
            <tr>
              <th>项目</th>
              <th>阶段完成</th>
              <th>最近待办</th>
              <th>受阻 / 逾期阶段</th>
              <th>未结问题</th>
              <th>高优先级 / 逾期</th>
            </tr>
          </thead>
          <tbody>
            {result.map((x) => (
              <tr key={x.id} className={x.id === id ? 'qa-target' : ''}>
                <td>
                  <button className="link sc-open" onClick={() => visit(x.id)}>
                    {x.name}
                    <ArrowUpRight size={14} />
                  </button>
                  {id === x.id && <span className="qa-tag hold">当前</span>}
                </td>
                <td>{x.planned ? x.plan.done + ' / ' + x.plan.total : '未排期'}</td>
                <td>
                  {x.next ? (
                    <>
                      <b>{x.next.label}</b>
                      <div>
                        <small>
                          {x.next.owner || '待分派'} · {x.next.due}
                        </small>
                      </div>
                    </>
                  ) : (
                    '—'
                  )}
                </td>
                <td>
                  {x.plan.blocked} / {x.plan.late}
                </td>
                <td>{x.issues.pending}</td>
                <td>
                  <span className={'qa-tag ' + (x.issues.high || x.issues.overdue ? 'bad' : 'ok')}>
                    {x.issues.high} / {x.issues.overdue}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!result.length && <p className="qa-nothing">没有符合条件的项目</p>}
      </div>
      <small>
        同一问题可以同时属于高优先级和逾期问题，数量不可相加。各项目的内容和客户信息仍在项目内查看。
      </small>
    </div>
  )
}

export default function ScheduleDesk({
  project,
  actor,
  board,
  start,
  close,
  refresh,
  switchProject,
  goto,
}: Props) {
  const { today } = board
  const [plan, baseline] = useState(board.plan)
  const [mode, setMode] = useState(start === 'portfolio' ? 'portfolio' : !plan.version ? 'draft' : 'plan')
  const [items, set] = useState(plan.items)
  const [viewed, see] = useState<Version>(plan)
  const [index, select] = useState(
    Math.max(
      0,
      plan.items.findIndex((r) => r.id === start),
    ),
  )
  const [begin, from] = useState(today)
  const [end, until] = useState(plus(today, 34))
  const [reason, because] = useState('')
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const [portfolio, show] = useState<Account[]>([])
  const [changes, history] = useState<Version[]>([])
  const access = useAccess()
  const can = access.can('schedule')
  const changed = JSON.stringify(items) !== JSON.stringify(plan.items) || !!reason.trim()
  const editing = mode === 'plan' && viewed.version === plan.version && can
  const s = items[index]
  const fact = s && board.activity[s.id]
  const editingChange = editing && changed
  const call = <T,>(op: string, data: object = {}) => schedule<T>(project, op, { actor, ...data })
  async function run(fn: () => Promise<void>) {
    wait(true)
    fail('')
    try {
      await fn()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  useEffect(() => {
    if (mode === 'portfolio') void run(async () => show(await call<Account[]>('portfolio')))
  }, [project, mode])
  function leave() {
    if (busy) return
    if (editingChange && !window.confirm('实施计划尚未保存，离开将放弃当前编辑。')) return
    close()
  }
  function pick(n: number) {
    select(n)
    fail('')
  }
  function update(k: keyof Stage, value: string) {
    set(items.map((r, n) => (n === index ? { ...r, [k]: value } : r)))
    fail('')
  }
  const bind = (k: keyof Stage) => ({
    value: s[k],
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) =>
      update(k, e.target.value),
  })
  function draft() {
    void run(async () => {
      const result = await call<Stage[]>('draft', { start: begin, end })
      set(result)
      setMode('plan')
      because('首次排期')
      see(plan)
      pick(0)
    })
  }
  function save() {
    void run(async () => {
      const result = await call<Board>('save', { version: plan.version, items, reason })
      baseline(result.plan)
      refresh(result)
      set(result.plan.items)
      see(result.plan)
      because('')
    })
  }
  function versions() {
    void run(async () => {
      history(await call<Version[]>('history'))
      setMode('history')
    })
  }
  function selectVersion(version: number) {
    void run(async () => {
      const r = await call<Plan>('detail', { version })
      set(r.items)
      see(r)
      setMode('plan')
      pick(0)
    })
  }
  const footer =
    mode === 'plan' ? (
      <>
        {plan.version > 0 && (
          <>
            <button className="secondary" disabled={busy || editingChange} onClick={versions}>
              <History size={15} />
              版本记录
            </button>
            <button
              className="secondary"
              disabled={busy || !access.can('internal') || editingChange}
              onClick={() => void run(() => downloadPlan(project, viewed.version))}
            >
              <Download size={14} />
              导出 V{viewed.version}
            </button>
          </>
        )}
        {viewed.version !== plan.version ? (
          <button className="primary" onClick={() => selectVersion(plan.version)}>
            返回当前版
          </button>
        ) : editing ? (
          <button className="primary" disabled={busy || !changed || !reason.trim()} onClick={save}>
            {busy ? <Spinner /> : <Save size={15} />}保存计划 V{plan.version + 1}
          </button>
        ) : null}
        <button className="secondary" onClick={leave} disabled={busy}>
          完成
        </button>
      </>
    ) : mode === 'history' ? (
      <button className="primary" onClick={() => setMode('plan')}>
        返回计划
      </button>
    ) : mode === 'draft' && can ? (
      <button className="primary" disabled={busy || !begin || !end} onClick={draft}>
        <Milestone size={16} />
        生成计划初稿
      </button>
    ) : undefined
  return (
    <Overlay
      title={mode === 'portfolio' ? '多项目概览' : mode === 'history' ? '计划版本记录' : '项目实施计划'}
      size={'qa-wizard sc-window ' + (mode === 'draft' ? 'qa-suggest' : '')}
      footer={footer}
      onClose={leave}
    >
      <div className="qa qa-stack sc-dialog">
        {busy && mode !== 'plan' && <Spinner />}
        {mode === 'portfolio' ? (
          <Portfolio
            data={portfolio}
            id={project}
            visit={(key) => {
              close()
              if (project !== key) switchProject(key)
            }}
          />
        ) : mode === 'history' ? (
          <div className="qa-scroll">
            <table>
              <thead>
                <tr>
                  <th>版本</th>
                  <th>归档时间</th>
                  <th>编制人</th>
                  <th>变更原因</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {changes.map((v) => (
                  <tr key={v.version}>
                    <td>V{v.version}</td>
                    <td>{formatTime(v.created)}</td>
                    <td>{v.actor}</td>
                    <td>{v.reason}</td>
                    <td>
                      <button className="link" disabled={busy} onClick={() => selectVersion(v.version)}>
                        查看 V{v.version}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : mode === 'draft' ? (
          <>
            <div className="qa-intro">
              <div className="qa-symbol">
                <CalendarRange size={23} />
              </div>
              <div>
                <h2>{can ? '安排七个实施阶段' : '当前项目还未排期'}</h2>
                <p>
                  {can
                    ? '先给出预计起止日期，系统按日历天生成可调整的并行计划。日期和交付目标需要项目组确认，保存后生效。'
                    : '请由项目负责人登记项目日期、里程碑和责任人。'}
                </p>
              </div>
            </div>
            {can && (
              <div className="sc-pair">
                <label>
                  项目开始日
                  <input type="date" value={begin} onChange={(e) => from(e.target.value)} />
                </label>
                <label>
                  计划完成日
                  <input type="date" value={end} onChange={(e) => until(e.target.value)} />
                </label>
              </div>
            )}
          </>
        ) : (
          <>
            <div className="qa-bar">
              <div>
                {viewed.version ? (
                  <>
                    <b>
                      V{viewed.version} · {viewed.actor}
                    </b>
                    　
                    <small>
                      {formatTime(viewed.created)} · {viewed.reason}
                    </small>
                  </>
                ) : (
                  <b>计划初稿 · 尚未归档</b>
                )}
              </div>
              <div className="qa-line">
                <span className="qa-tag">推进中</span>
                <span className="qa-tag ok">已完成</span>
                <span className="qa-tag bad">受阻或逾期</span>
              </div>
            </div>
            <div className="sc-layout">
              <div>
                <Timeline items={items} today={today} index={index} select={pick} />
                <p className="sc-caption">
                  竖线表示今天。选择阶段查看目标或调整计划。阶段完成情况由项目组登记。
                </p>
              </div>
              {s && (
                <fieldset className="sc-form" disabled={!editing || busy}>
                  <div className="qa-bar">
                    <h2>{phases[index]}</h2>
                    {editing && index < 6 && (
                      <button type="button" className="link" onClick={() => pick(index + 1)}>
                        下一阶段
                        <ChevronRight size={13} />
                      </button>
                    )}
                  </div>
                  <div className="sc-pair">
                    <label>
                      责任人
                      <input {...bind('owner')} maxLength={40} placeholder="人员或工作组" />
                    </label>
                    <label>
                      阶段状态
                      <select {...bind('status')}>
                        {progress.map((v) => (
                          <option key={v}>{v}</option>
                        ))}
                      </select>
                    </label>
                    <label>
                      计划开始
                      <input type="date" {...bind('start')} />
                    </label>
                    <label>
                      计划完成
                      <input type="date" {...bind('due')} />
                    </label>
                  </div>
                  <label>
                    交付目标
                    <textarea rows={2} maxLength={180} {...bind('criterion')} />
                  </label>
                  <label>
                    情况与依据
                    <textarea
                      rows={3}
                      maxLength={400}
                      {...bind('note')}
                      placeholder="记录完成依据、受阻原因或不适用理由"
                    />
                  </label>
                  <div className="qa-note">
                    <CloudCog size={16} />
                    当前活动　{fact?.text || '暂无专项活动记录'}
                  </div>
                </fieldset>
              )}
            </div>
            {board.plan.version > plan.version && (
              <div className="qa-warn">
                项目计划已更新至 V{board.plan.version}
                。为避免覆盖他人修改，请核对当前编辑，重新打开计划后再保存。
              </div>
            )}
            {editing && (
              <label>
                本次变更说明
                <input
                  value={reason}
                  maxLength={240}
                  onChange={(e) => because(e.target.value)}
                  placeholder="说明调整原因及相关决定"
                />
              </label>
            )}
            {!editingChange && (
              <div className="qa-bar">
                <small>
                  {viewed.version !== plan.version
                    ? '历史版本仅供查阅。'
                    : '计划和任务状态分别记录，进展按实际来源核实。'}
                </small>
                <button
                  className="link"
                  disabled={busy}
                  onClick={() => {
                    close()
                    goto(phases[index])
                  }}
                >
                  进入{phases[index]}
                  <ArrowUpRight size={14} />
                </button>
              </div>
            )}
          </>
        )}
        {error && (
          <div className="qa-warn" role="alert">
            {error}
          </div>
        )}
      </div>
    </Overlay>
  )
}
