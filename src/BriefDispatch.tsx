import { useEffect, useRef, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  Archive,
  Ban,
  Check,
  Download,
  FolderOutput,
  GitBranch,
  RefreshCw,
  Search,
  UsersRound,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import type { Call } from './meeting'
import { workbook } from './trial'
import {
  date,
  dueDay,
  fmt,
  sum,
  unresolved,
  type Header,
  type Page,
  type Subjects,
  type Plan,
  type Pool,
  type PoolItem,
  type Recorded,
} from './brief-dispatch'
import './dispatch.css'
import BriefCarry from './BriefCarry'

type Run = (f: () => Promise<void>) => void
type Props = {
  project: string
  call: Call
  initial?: Recorded
  day: string
  dirty: boolean
  close: () => void
  open: (id: string) => void
  receive: () => void
}

function Pages({
  page,
  n,
  load,
  busy,
}: {
  page: Page<unknown>
  n: number
  load: (i: number) => void
  busy: boolean
}) {
  if (!page.more && !page.offset) return null
  return (
    <div className="bs-page">
      <button
        aria-label="分岗上一页"
        className="icon-btn"
        disabled={busy || !page.offset}
        onClick={() => load(Math.max(0, page.offset - n))}
      >
        <ArrowLeft size={14} />
      </button>
      {page.offset + 1}–{page.offset + page.items.length}
      <button
        aria-label="分岗下一页"
        className="icon-btn"
        disabled={busy || !page.more}
        onClick={() => load(page.offset + n)}
      >
        <ArrowRight size={14} />
      </button>
    </div>
  )
}
function SubjectList({ selected, role }: { selected?: Subjects | null; role?: string }) {
  if (!selected) return null
  const items = Object.entries(selected).filter(([, k]) => !role || k.role === role)
  if (!items.length) return null
  return (
    <details className="bd-subject">
      <summary>核对 {items.length} 个字段</summary>
      {items.map(([key, c]) => (
        <div key={key}>
          <b>
            {key} · {c.label}
          </b>
          <small>
            {c.field} · 目标第 {c.line} 行
          </small>
          <small>
            {c.reason} · {c.role}
          </small>
        </div>
      ))}
    </details>
  )
}
function Review({ plan }: { plan: Plan }) {
  const roles = Object.keys(plan.counts)
  return (
    <>
      <div className="bd-head">
        <div>
          <small>
            核对发放范围 · {plan.demo ? '演练' : '项目'} · {plan.scopeName}
          </small>
          <h3>{plan.title}</h3>
          <p>
            回收负责人　{plan.owner}　　截止日　{plan.due}
          </p>
        </div>
        <strong>
          {plan.scenes} 场 · {fmt(plan.total)} 题
        </strong>
      </div>
      {plan.follow && (
        <div className="bs-problems">
          补访来自批次 #{plan.follow.id.slice(0, 10)} · {plan.follow.role}
          。仅保留原范围内仍待跟进的题，原批次继续有效。
          {plan.follow.skipped.length > 0 && (
            <details>
              <summary>范围变动已排除 {plan.follow.skipped.length} 场</summary>
              {plan.follow.skipped.map((s) => (
                <span key={s.code}>
                  {s.code} · {s.reason}　
                </span>
              ))}
            </details>
          )}
        </div>
      )}
      <div className="mt-scroll bs-grid bd-grid">
        <table className="mt-table">
          <thead>
            <tr>
              <th>场次</th>
              <th>提纲与版本</th>
              {roles.map((r) => (
                <th key={r}>
                  {r}
                  <small>共 {fmt(plan.counts[r])} 题</small>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {plan.members.map((m) => (
              <tr key={m.id}>
                <td>{m.code}</td>
                <td>
                  <b>{m.title}</b>
                  <small>
                    {m.table} · R{m.revision}
                  </small>
                  <SubjectList selected={m.selected} />
                </td>
                {roles.map((r) => (
                  <td key={r}>{m.entries[r]?.length || '—'}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="bs-description">
        每个岗位一份
        Excel。只列该岗位的问题和核验提示，不带历史答复、候选源字段或其他岗位的问题。冻结后可下载，由项目组核实接收范围并自行分发。
      </p>
    </>
  )
}

function Tracking({
  ticket,
  run,
  busy,
  open,
  download,
  cancel,
  allow,
  dirty,
  follow,
}: {
  dirty: boolean
  follow: (args: object) => void
  ticket: Recorded
  run: Run
  busy: boolean
  open: (id: string) => void
  download: (role: string) => Promise<void>
  cancel: (reason: string) => void
  allow: boolean
}) {
  const { can } = useAccess()
  const [role, choose] = useState('')
  const [mode, filter] = useState('')
  const [again, prepare] = useState(false)
  const [title, edit] = useState(() => ticket.record.title.slice(0, 73) + ' · 补访')
  const [owner, assign] = useState(ticket.record.owner)
  const [day, setDay] = useState(() => dueDay(ticket.today))
  const [part, request] = useState('open')
  const [stop, stopping] = useState(false)
  const [why, reason] = useState('')
  const { record: r, members, roles, stopped } = ticket
  const blocked = !!stopped || Object.values(roles).some((v) => v.held)
  const rows = members.flatMap((m) => {
    const list = Object.entries(m.roles)
      .filter(([k]) => !role || role === k)
      .map(([, v]) => v)
    if (!list.length) return []
    const blank = sum(list.map((v) => v.blank || 0)),
      need = sum(list.map((v) => v.need || 0))
    const resolved = sum(list.map((v) => v.resolved || 0)),
      unlinked = sum(list.map((v) => v.unlinked || 0))
    const total = sum(list.map((v) => v.total))
    if (
      (mode === 'blank' && !blank) ||
      (mode === 'need' && !need) ||
      (mode === 'hold' && !m.hold) ||
      (mode === 'ready' && resolved !== total)
    )
      return []
    return [{ ...m, blank, need, resolved, unlinked, total }]
  })
  const due = !stopped && ticket.today > r.due && Object.values(roles).some((v) => unresolved(v) > 0)
  return (
    <>
      <div className="bd-head">
        <div>
          <small>
            {r.demo ? '演练' : '项目'} · {r.scopeName} · {date(r.created)} 由 {r.actor} 冻结　#
            {r.id.slice(0, 10)}
          </small>
          <h3>{r.title}</h3>
          {ticket.follow && (
            <small>
              补访自 #{ticket.follow.id.slice(0, 10)} · {ticket.follow.role}
            </small>
          )}
          <p>
            {r.owner} 负责回收　
            <span className={due ? 'bs-hot' : ''}>
              {r.due} 截止{due ? ' · 已逾期' : ''}
            </span>
            　{r.scenes} 场 · {fmt(r.total)} 题
          </p>
        </div>
        {can('internal') && !stopped && (
          <button
            className="secondary"
            disabled={busy || blocked || dirty}
            onClick={() => run(() => download('全部岗位'))}
          >
            <Download size={16} />
            全部岗位 ZIP
          </button>
        )}
      </div>
      {ticket.review && (
        <div className="bt-issued">
          <b>
            单项补访 · {ticket.review.name}　{ticket.review.field}　V{ticket.review.version}
          </b>
          <p>{ticket.review.prompt}</p>
          <small>
            本批有 {ticket.review.prior}{' '}
            题曾有答复。进度只统计从本批采纳且仍有效的答复。原样重复提交不计。再次补访请回到答复核查。
          </small>
        </div>
      )}
      {stopped && (
        <div className="bs-problems">
          已停发 · {date(stopped.created)}　{stopped.actor}　{stopped.reason}
          。已采纳答复保留，停止导出和后续回收。
        </div>
      )}
      <div className="bd-roles">
        {Object.entries(roles).map(([k, v]) => (
          <section key={k} className={role === k ? 'picked' : ''}>
            <button className="bd-k" aria-pressed={role === k} onClick={() => choose(role === k ? '' : k)}>
              <span>
                <b>{k}</b>
                <small>{v.scenes} 场</small>
              </span>
              <strong>
                {fmt(v.resolved || 0)} <small>/ {fmt(v.total)} 已答复</small>
              </strong>
              <span className="bd-meter">
                <i style={{ width: (100 * (v.resolved || 0)) / v.total + '%' }} />
                <i style={{ width: (100 * (v.need || 0)) / v.total + '%' }} />
              </span>
              <small>
                未答 {fmt(v.blank || 0)}　需补证 {fmt(v.need || 0)}
                {v.unlinked ? '　待核 ' + v.unlinked : ''}
              </small>
            </button>
            {can('internal') && !stopped && (
              <button
                className="link"
                disabled={busy || !!v.held || dirty}
                onClick={() => run(() => download(k))}
              >
                <Download size={14} />
                {v.held ? '范围有变，请重编' : '下载' + k + '表'}
              </button>
            )}
          </section>
        ))}
      </div>

      <div className="bs-tools">
        <select aria-label="查看岗位" value={role} onChange={(e) => choose(e.target.value)}>
          <option value="">全部岗位</option>
          {Object.keys(roles).map((k) => (
            <option key={k}>{k}</option>
          ))}
        </select>
        <select aria-label="跟进范围" value={mode} onChange={(e) => filter(e.target.value)}>
          <option value="">全部场次</option>
          <option value="blank">有未答</option>
          <option value="need">需补证</option>
          <option value="ready">全部已答</option>
          <option value="hold">范围有变</option>
        </select>
        <span>
          {rows.length} 场 ·{' '}
          {ticket.review ? '按本批有效答复统计。' : '统计同题的当前状态，包含其他渠道登记的答复。'}
        </span>
        {allow && !ticket.review && !stopped && !again && !stop && (
          <button
            className="secondary"
            disabled={
              busy ||
              dirty ||
              !members.some(
                (m) =>
                  !m.hold &&
                  Object.entries(m.roles).some(([k, v]) => (!role || role === k) && unresolved(v) > 0),
              )
            }
            onClick={() => {
              prepare(true)
              request(mode === 'blank' || mode === 'need' ? mode : 'open')
            }}
          >
            按岗位补访 <ArrowRight size={14} />
          </button>
        )}
      </div>
      {again && !stopped && (
        <div className="bd-again">
          <div className="bd-setup">
            <label>
              补访批次
              <input maxLength={80} value={title} onChange={(e) => edit(e.target.value)} />
            </label>
            <label>
              补访负责人
              <input maxLength={40} value={owner} onChange={(e) => assign(e.target.value)} />
            </label>
            <label>
              补访截止日
              <input type="date" min={ticket.today} value={day} onChange={(e) => setDay(e.target.value)} />
            </label>
          </div>
          <div className="bs-tools">
            <b>{role || '全部岗位'}</b>
            <select aria-label="补访题目" value={part} onChange={(e) => request(e.target.value)}>
              <option value="open">未答与需补证</option>
              <option value="need">仅需补证</option>
              <option value="blank">仅未答</option>
            </select>
            <span>覆盖所选岗位的原批次范围，不受下表场次筛选限制。</span>
            <button className="link" onClick={() => prepare(false)} disabled={busy}>
              取消
            </button>
            <button
              className="primary"
              disabled={busy || dirty || !title.trim() || !owner.trim() || !day || day < ticket.today}
              onClick={() =>
                follow({ title, owner, due: day, role: role || '全部岗位', follow: r.id, mode: part })
              }
            >
              预检补访范围
            </button>
          </div>
        </div>
      )}
      {!rows.length ? (
        <div className="bs-empty">当前条件下没有场次</div>
      ) : (
        <div className="mt-scroll bs-grid bd-grid">
          <table className="mt-table">
            <thead>
              <tr>
                <th>场次</th>
                <th>提纲与目标表</th>
                <th>冻结 → 当前</th>
                <th>已答 / 总题数</th>
                <th>未答</th>
                <th>需补证</th>
                <th>跟进状态</th>
                <th>提纲</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((m) => (
                <tr key={m.id}>
                  <td>{m.code}</td>
                  <td>
                    <b>{m.title}</b>
                    <small>
                      {m.table}
                      {m.question ? ' · ' + m.code + '-' + m.question : ''}
                    </small>
                    <SubjectList selected={m.selected} role={role} />
                  </td>
                  <td>
                    R{m.revision} → R{m.version}
                  </td>
                  <td>
                    {m.resolved} / {m.total}
                  </td>
                  <td>{m.blank}</td>
                  <td className={m.need ? 'bs-hot' : ''}>{m.need}</td>
                  <td className={m.hold ? 'bs-hot' : ''}>
                    {m.hold || (m.need ? '核对依据' : m.blank ? '待答复' : '已答齐')}
                    {m.unlinked > 0 && <small>{m.unlinked} 题暂停统计</small>}
                  </td>
                  <td>
                    <button className="link" disabled={busy} onClick={() => open(m.latest)}>
                      打开 <ArrowRight size={13} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="bs-tools">
        <span>
          批次摘要　<code>{r.digest}</code>
        </span>
        {allow && !stopped && !stop && !again && (
          <button className="link bs-hot" disabled={busy} onClick={() => stopping(true)}>
            <Ban size={14} />
            停止发放
          </button>
        )}
      </div>
      {stop && !stopped && (
        <div className="bd-stop">
          <p>停发后，该批已发出的文件将不能回收，已采纳答复保留。此操作无法撤销。</p>
          <div>
            <input
              aria-label="停发原因"
              maxLength={200}
              placeholder="记录停发原因，至少 4 字"
              value={why}
              onChange={(e) => reason(e.target.value)}
            />
            <button className="secondary" disabled={busy} onClick={() => stopping(false)}>
              取消
            </button>
            <button
              className="secondary bs-hot"
              disabled={busy || why.trim().length < 4}
              onClick={() => cancel(why)}
            >
              确认停发
            </button>
          </div>
        </div>
      )}
    </>
  )
}

export function BriefDispatch({ project, call, day, dirty, close, open, receive, initial }: Props) {
  const { can } = useAccess()
  const allow = can('analysis')
  const [busy, lock] = useState(false)
  const [error, fail] = useState('')
  const [carrying, carry] = useState(false)
  const [ticket, show] = useState<Recorded | undefined>(initial)
  const [history, archive] = useState<Page<Header>>()
  const [pool, loaded] = useState<Pool>()
  const [roles, setRoles] = useState<string[]>([])
  const [mode, setMode] = useState('open')
  const [demo, setDemo] = useState(false)
  const [ids, select] = useState<string[]>([])
  const [q, search] = useState('')
  const [title, name] = useState('')
  const [owner, assign] = useState('')
  const [due, setDue] = useState(() => dueDay(day))
  const [plan, preview] = useState<Plan>()
  const [ack, confirm] = useState(false)
  const [round, remember] = useState<object>()
  const sequence = useRef(0)
  const run: Run = async (fn) => {
    if (busy) return
    fail('')
    lock(true)
    try {
      await fn()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      lock(false)
    }
  }
  function refreshPool(i = 0, needle = q, nextMode = mode) {
    run(async () => {
      const res = await call<Pool>('briefPool', { q: needle, offset: i, subject: nextMode })
      loaded(res)
      setMode(nextMode)
      if (!roles.length) setRoles(res.roles)
      if (!res.items.some((v) => !v.demo) && res.items.some((v) => v.demo)) setDemo(true)
      else if (!res.items.some((v) => v.demo)) setDemo(false)
      select([])
      preview(undefined)
      archive(undefined)
      show(undefined)
    })
  }
  function log(i = 0) {
    run(async () => {
      archive(await call<Page<Header>>('briefDispatches', { offset: i }))
      show(undefined)
      preview(undefined)
    })
  }
  function detail(id: string) {
    run(async () => show(await call<Recorded>('briefDispatch', { id })))
  }
  useEffect(() => {
    if (initial) return
    const n = ++sequence.current
    lock(true)
    const init = async () => {
      if (allow) {
        const res = await call<Pool>('briefPool')
        if (sequence.current !== n) return
        loaded(res)
        setRoles(res.roles)
        setDemo(res.items.length > 0 && res.items.every((v) => v.demo))
      } else {
        const res = await call<Page<Header>>('briefDispatches')
        if (sequence.current === n) archive(res)
      }
    }
    void init()
      .catch((e) => {
        if (sequence.current === n) fail(e.message)
      })
      .finally(() => {
        if (sequence.current === n) lock(false)
      })
    return () => {
      sequence.current++
    }
  }, [call, allow, initial])
  const focused = mode !== 'open' && mode !== 'all'
  const entries = (s: PoolItem) => (focused ? s.matched : mode === 'all' ? s.roles : s.pending)
  const count = (s: PoolItem) => sum(roles.map((k) => entries(s)[k] || 0))
  const rows = pool?.items.filter((s) => s.demo === demo) || []
  const available = rows.filter((s) => !s.hold && count(s) > 0)
  const chosen = available.filter((s) => ids.includes(s.id))
  const total = sum(chosen.map(count))
  const active = chosen.length ? chosen : rows.filter((s) => !s.hold)
  const pendingCount = sum(active.flatMap((s) => roles.map((k) => s.pending[k] || 0)))
  const payload = { ids: chosen.map((x) => x.id), title, owner, due, mode, roles }
  const follow = (args: object) =>
    run(async () => {
      const p = await call<Plan>('briefDispatchPlan', args)
      remember(args)
      preview(p)
      confirm(false)
    })
  const submit = () =>
    run(async () => {
      if (!plan) {
        preview(await call<Plan>('briefDispatchPlan', payload))
        confirm(false)
      } else {
        show(
          await call<Recorded>('briefDispatchSave', {
            ...(plan.follow ? round : payload),
            token: plan.token,
            confirmed: ack,
          }),
        )
        preview(undefined)
        select([])
        name('')
      }
    })
  const download = async (role: string) => {
    if (!ticket) return
    const { id, digest } = ticket.record
    await workbook(
      project,
      'briefDispatchFile',
      { id, digest, role },
      '访谈分发-' + id.slice(0, 10) + '-' + role,
    )
  }
  const cancel = (reason: string) =>
    run(async () => {
      if (ticket)
        show(
          await call<Recorded>('briefDispatchStop', {
            id: ticket.record.id,
            token: ticket.record.digest,
            reason,
            confirmed: true,
          }),
        )
    })
  const editing = !!pool && !ticket && !history && !plan
  if (allow && carrying)
    return (
      <BriefCarry
        {...{ call, open, close, receive, dirty }}
        back={() => {
          carry(false)
          refreshPool()
        }}
      />
    )

  return (
    <Overlay
      size="bf-window bs-popup bd-popup"
      title={
        <>
          <FolderOutput size={19} />
          分岗发放 <small>每岗一册 · 逐场留痕</small>
          {busy && <Spinner />}
        </>
      }
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          {error && (
            <div role="alert" className="bs-error">
              {error}
            </div>
          )}
          {dirty && <div className="bs-error">工作簿有未保存修改。发放和回收前请先保存并核对提纲。</div>}
          {editing && (
            <span className={total > 6000 ? 'bs-hot' : 'bs-description'}>
              已选 {chosen.length} 场 · {fmt(total)} / 6,000 题
            </span>
          )}
          {plan && (
            <label className="mt-check">
              <input type="checkbox" checked={ack} onChange={(e) => confirm(e.target.checked)} />
              已核对岗位和场次，冻结范围供内部发放
            </label>
          )}
          <span className="bs-spacer" />
          <button className="secondary" disabled={busy} onClick={close}>
            关闭
          </button>
          {plan && (
            <button
              className="secondary"
              disabled={busy}
              onClick={() => {
                preview(undefined)
                fail('')
              }}
            >
              <ArrowLeft size={15} />
              修改范围
            </button>
          )}
          {editing && (
            <button
              className="primary"
              disabled={
                busy || dirty || !total || total > 6000 || !title.trim() || !owner.trim() || !due || due < day
              }
              onClick={submit}
            >
              预检发放范围 <ArrowRight size={15} />
            </button>
          )}
          {plan && (
            <button className="primary" disabled={busy || !ack || dirty} onClick={submit}>
              <Check size={15} />
              冻结分发批次
            </button>
          )}
          {ticket && !plan && !ticket.stopped && allow && (
            <button className="primary" disabled={busy || dirty} onClick={receive}>
              进入答复回收 <ArrowRight size={15} />
            </button>
          )}
        </>
      }
    >
      <div className="bs-wrap">
        {!plan && (
          <div className="bs-nav">
            {allow && (
              <button disabled={busy} aria-pressed={editing} onClick={() => refreshPool()}>
                <UsersRound size={16} />
                编排场次
              </button>
            )}
            <button
              aria-pressed={!!history || !!ticket}
              disabled={busy}
              onClick={() => log(history?.offset || 0)}
            >
              <Archive size={16} />
              分发记录
            </button>
            {allow && (
              <button disabled={busy || dirty} onClick={() => carry(true)}>
                <GitBranch size={16} />
                批量衔接
              </button>
            )}
            <span className="bs-spacer" />
            {ticket && (
              <button className="link" disabled={busy} onClick={() => detail(ticket.record.id)}>
                <RefreshCw size={14} />
                刷新进度
              </button>
            )}
          </div>
        )}
        {plan ? (
          <Review plan={plan} />
        ) : ticket ? (
          <Tracking
            key={ticket.record.id}
            {...{ ticket, run, busy, open, download, cancel, allow, dirty, follow }}
          />
        ) : history ? (
          <>
            <div className="bs-tools">
              冻结只登记发放范围，未代发文件。打开批次可核实当前进展、导出或停发。
              <Pages page={history} n={30} load={log} busy={busy} />
            </div>
            {!history.items.length ? (
              <div className="bs-empty">
                <b>还没有分发记录</b>从会前提纲选取场次，按岗位汇集未答问题。
              </div>
            ) : (
              <div className="mt-scroll bs-grid bd-grid">
                <table className="mt-table">
                  <thead>
                    <tr>
                      <th>批次名称</th>
                      <th>范围</th>
                      <th>回收人</th>
                      <th>截止日</th>
                      <th>登记</th>
                      <th>状态</th>
                      <th>跟进</th>
                    </tr>
                  </thead>
                  <tbody>
                    {history.items.map((r) => (
                      <tr key={r.id}>
                        <td>
                          <b>{r.title}</b>
                          <small>
                            {r.demo ? '演练' : '项目'} · {r.scopeName} · #{r.id.slice(0, 10)}
                          </small>
                        </td>
                        <td>
                          {r.scenes} 场 · {fmt(r.total)} 题
                        </td>
                        <td>{r.owner}</td>
                        <td>{r.due}</td>
                        <td>
                          {r.actor}
                          <small>{date(r.created)}</small>
                        </td>
                        <td>{r.stopped ? '已停发' : '已冻结'}</td>
                        <td>
                          <button className="link" disabled={busy} onClick={() => detail(r.id)}>
                            查看进度 <ArrowRight size={14} />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        ) : (
          pool && (
            <>
              <div className="bd-setup">
                <label>
                  分发批次名称
                  <input
                    placeholder="例　贷款主题 · 第一轮"
                    maxLength={80}
                    value={title}
                    onChange={(e) => name(e.target.value)}
                  />
                </label>
                <label>
                  回收负责人
                  <input
                    placeholder="回收与核实责任人"
                    maxLength={40}
                    value={owner}
                    onChange={(e) => assign(e.target.value)}
                  />
                </label>
                <label>
                  回收截止日
                  <input type="date" min={day} value={due} onChange={(e) => setDue(e.target.value)} />
                </label>
              </div>
              <div className="bd-pick">
                {pool.roles.map((k) => (
                  <label className="mt-check" key={k}>
                    <input
                      type="checkbox"
                      checked={roles.includes(k)}
                      onChange={(e) =>
                        setRoles(e.target.checked ? [...roles, k] : roles.filter((r) => r !== k))
                      }
                    />
                    {k}
                    <small>{fmt(sum(chosen.map((s) => (roles.includes(k) ? entries(s)[k] || 0 : 0))))}</small>
                  </label>
                ))}
                <select
                  aria-label="问题范围"
                  disabled={busy}
                  value={mode}
                  onChange={(e) => refreshPool(0, q, e.target.value)}
                >
                  <option value="open">仅未答与需补证</option>
                  <option value="all">全部问题</option>
                  <optgroup label="按 IT-Mapping 空缺">
                    {Object.entries(pool.gaps).map(([k, label]) => (
                      <option key={k} value={k}>
                        {label}
                      </option>
                    ))}
                  </optgroup>
                  <optgroup label="按待核实的字段主题">
                    {Object.entries(pool.tags).map(([k, label]) => (
                      <option key={k} value={k}>
                        {label}
                      </option>
                    ))}
                  </optgroup>
                </select>
              </div>
              {focused && (
                <div className="bd-footprint" role="status">
                  <b>
                    {chosen.length ? '已选场次' : '本页可发场次'} · {fmt(pendingCount)} 道待答中选出{' '}
                    {fmt(sum(active.map(count)))} 道
                  </b>
                  <span>
                    {pool.gaps[mode]
                      ? '按最新工作簿中加工逻辑留空的字段匹配，未关联场景不参与。'
                      : '按提纲内的字段标签匹配，同一字段可有多个标签。'}
                    只保留未答或需补证的原题。切换范围后请重选场次。
                  </span>
                </div>
              )}
              <div className="bs-tools">
                <label className="bs-find">
                  <Search size={15} />
                  <input
                    value={q}
                    maxLength={100}
                    placeholder="访谈标题、目标表或编制人"
                    aria-label="搜索分发场次"
                    onChange={(e) => search(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') refreshPool()
                    }}
                  />
                </label>
                <button className="secondary" disabled={busy} onClick={() => refreshPool()}>
                  查询
                </button>
                <select
                  aria-label="提纲性质"
                  value={demo ? 'demo' : 'real'}
                  onChange={(e) => {
                    setDemo(e.target.value === 'demo')
                    select([])
                  }}
                >
                  <option value="real">项目提纲</option>
                  <option value="demo">演练提纲</option>
                </select>
                <button
                  className="link"
                  disabled={busy || !available.length}
                  onClick={() => select(available.map((s) => s.id))}
                >
                  选择可发 {available.length} 场
                </button>
                <button className="link" disabled={busy || !ids.length} onClick={() => select([])}>
                  清空
                </button>
                <Pages page={pool} n={200} load={refreshPool} busy={busy} />
              </div>
              {!rows.length ? (
                <div className="bs-empty">
                  <b>没有符合范围的提纲</b>可切换项目和演练、查询其他名称，或先在访谈统筹、会前提纲中建档。
                </div>
              ) : (
                <div className="mt-scroll bs-grid bd-grid">
                  <table className="mt-table">
                    <thead>
                      <tr>
                        <th>选择</th>
                        <th>访谈提纲</th>
                        <th>计划访谈日</th>
                        {pool.roles.map((k) => (
                          <th key={k}>{k}</th>
                        ))}
                        <th>可发题数</th>
                      </tr>
                    </thead>
                    <tbody>
                      {rows.map((s) => {
                        const ok = !!count(s) && !s.hold
                        return (
                          <tr key={s.id} className={ok && ids.includes(s.id) ? 'bd-current' : ''}>
                            <td>
                              <input
                                aria-label={'选择 ' + s.title}
                                type="checkbox"
                                checked={ok && ids.includes(s.id)}
                                disabled={busy || !ok}
                                onChange={(e) =>
                                  select(e.target.checked ? [...ids, s.id] : ids.filter((k) => k !== s.id))
                                }
                              />
                            </td>
                            <td>
                              <b>{s.title}</b>
                              <small>
                                {s.tab} · R{s.revision} · {s.actor}
                              </small>
                            </td>
                            <td>{s.day}</td>
                            {pool.roles.map((k) => (
                              <td key={k} className={roles.includes(k) ? '' : 'bd-muted'}>
                                {entries(s)[k] || '—'}
                              </td>
                            ))}
                            <td>
                              {s.hold ? (
                                <span className="bs-hot">{s.hold}</span>
                              ) : count(s) ? (
                                <b>{count(s)}</b>
                              ) : (
                                <small>无待发题</small>
                              )}
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              )}
              <span className="bs-description">
                仅列每份提纲的最新版。每批最多 200
                场，查询和翻页会清空所选场次。每岗生成独立工作簿，回传时按场次和题号核对。
              </span>
            </>
          )
        )}
      </div>
    </Overlay>
  )
}
