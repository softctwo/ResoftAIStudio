import { SourceNotice } from './SourceNotice'
import { useEffect, useState, type FormEvent } from 'react'
import {
  ArrowRight,
  Check,
  ChevronLeft,
  ChevronRight,
  ClipboardCheck,
  Copy,
  FileLock2,
  History,
  KeyRound,
  LockKeyhole,
  LogOut,
  Plus,
  RefreshCw,
  Search,
  Shield,
  ShieldCheck,
  UsersRound,
} from 'lucide-react'
import { type State, api, formatTime } from './domain'
import { useAccess, requireLogin } from './Access'
import { Overlay, Spinner } from './common'
import './team.css'

type Member = {
  id: string
  name: string
  created: number
  version: number
  grants: Record<string, string>
  enabled: number
  admin: number
}
type Status = {
  team: boolean
  roles: Record<string, string>
  actions: Record<string, string>
  rights: Record<string, string[]>
  members: Member[]
  audit: boolean
}
type EventRow = {
  seq: number
  created: number
  member: string
  actor: string
  project: string
  action: string
  subject: string
  outcome: string
}
type Response = { members: Member[]; token?: string; id?: string }
type TeamProps = { state: State; message: (s: string) => void }
const memberApi = <T,>(state: State, op: string, extra: object = {}) =>
  api<T>('team', { project: state.project, op, ...extra })

// Team pages share an HttpOnly session. Broadcast changes without sending identities or tokens.
const sessions = typeof BroadcastChannel === 'function' ? new BroadcastChannel('regpilot-session') : null
sessions?.addEventListener('message', (event) => {
  if (event.data === 'signed-out') requireLogin()
  if (event.data === 'signed-in') location.reload()
})
export async function logout() {
  await api('session', { op: 'logout' })
  sessions?.postMessage('signed-out')
  window.location.reload()
}

export function TeamLogin({ library = false }: { library?: boolean } = {}) {
  const [token, change] = useState('')
  const [error, fail] = useState('')
  const [pending, wait] = useState(false)
  async function enter(e: FormEvent) {
    e.preventDefault()
    if (!token.trim() || pending) return
    wait(true)
    fail('')
    try {
      await api('session', { op: 'login', token: token.trim() })
      change('')
      sessions?.postMessage('signed-in')
      window.location.reload()
    } catch (e) {
      fail((e as Error).message)
      wait(false)
    }
  }
  return (
    <div className="team-login">
      <form onSubmit={enter}>
        <div className="team-logo">
          <img src="/mark.svg" alt="" />
          RegPilot
        </div>
        <h1>{library ? '登录专业知识库' : '登录团队工作台'}</h1>
        <p>使用团队管理员分配的个人访问凭证，进入已授权的项目。</p>
        <label className="field">
          <strong>成员访问凭证</strong>
          <input
            autoComplete="off"
            value={token}
            required
            type="password"
            maxLength={128}
            onChange={(e) => change(e.target.value)}
            placeholder="粘贴个人访问凭证"
          />
        </label>
        {error && (
          <div className="form-error" role="alert">
            {error}
          </div>
        )}
        <button className="primary" disabled={pending || !token.trim()}>
          {pending ? <Spinner /> : <ArrowRight size={16} />}登录
        </button>
        <small>
          <ShieldCheck size={15} />
          浏览器会话最多 8 小时，凭证不会保存到本地偏好。
        </small>
        <small>桌面远程模式请检查个人凭证与服务地址，更新连接配置后重新启动。</small>
        <SourceNotice style="rp-notice-login" />
      </form>
    </div>
  )
}

function RoleMatrix({ data }: { data: Status }) {
  const access = useAccess()
  return (
    <section className="card tm-panel">
      <div className="tm-head">
        <h2>项目角色权限</h2>
        <small>同一成员在不同项目可分配不同角色。团队管理员可管理所有项目。</small>
      </div>
      <div className="tm-scroll">
        <table className="tm-matrix">
          <thead>
            <tr>
              <th>操作</th>
              {Object.entries(data.roles).map(([k, title]) => (
                <th key={k} className={access.role === k ? 'here' : ''}>
                  {title}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {Object.entries(data.actions).map(([key, title]) => (
              <tr key={key}>
                <td>{title}</td>
                {Object.keys(data.roles).map((k) => (
                  <td key={k} className={access.role === k ? 'here' : ''}>
                    {data.rights[k].includes(key) ? (
                      <Check size={16} aria-label="有权限" />
                    ) : (
                      <span aria-label="无权限">—</span>
                    )}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <small className="tm-info">
        <FileLock2 size={15} />
        项目成员可查阅本项目任务输入、检测明细与成果。内部底稿权限用于整包导出。请只把成员加入其获准查阅的项目。
      </small>
    </section>
  )
}

function Events({ state }: { state: State }) {
  const access = useAccess()
  const [events, load] = useState<{ items: EventRow[]; total: number }>()
  const [page, go] = useState(1)
  const [query, set] = useState('')
  const [all, scope] = useState(!!access.admin)
  const [reload, bump] = useState(0)
  const [error, fail] = useState('')
  useEffect(() => {
    let active = true
    const timer = window.setTimeout(
      () => {
        memberApi<{ items: EventRow[]; total: number }>(state, 'events', { page, q: query, all })
          .then((v) => {
            if (active) {
              load(v)
              fail('')
            }
          })
          .catch((e) => {
            if (active) fail(e.message)
          })
      },
      query ? 180 : 0,
    )
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [state.project, page, query, all, reload])
  const pages = Math.max(1, Math.ceil((events?.total || 0) / 50))
  return (
    <section className="card tm-panel">
      <div className="tm-head">
        <h2>
          操作审计 <small>共 {events?.total ?? 0} 条</small>
        </h2>
        <div className="rp-buttons">
          {access.admin && (
            <select
              aria-label="审计范围"
              value={all ? 'all' : 'project'}
              onChange={(e) => {
                scope(e.target.value === 'all')
                go(1)
              }}
            >
              <option value="all">全团队</option>
              <option value="project">本项目</option>
            </select>
          )}
          <label className="bc-search">
            <Search size={15} />
            <input
              value={query}
              maxLength={100}
              onChange={(e) => {
                set(e.target.value)
                go(1)
              }}
              placeholder="查找成员、操作或编号"
            />
          </label>
          <button className="secondary" onClick={() => bump((n) => n + 1)}>
            <RefreshCw size={14} />
            刷新
          </button>
        </div>
      </div>
      {error ? (
        <div className="form-error">{error}</div>
      ) : !events ? (
        <Spinner />
      ) : (
        <>
          <div className="tm-scroll">
            <table>
              <thead>
                <tr>
                  <th>时间（北京时间）</th>
                  <th>操作人</th>
                  <th>项目</th>
                  <th>动作</th>
                  <th>关联编号</th>
                  <th>结果</th>
                </tr>
              </thead>
              <tbody>
                {events.items.map((event) => (
                  <tr key={event.seq}>
                    <td>{formatTime(event.created)}</td>
                    <td>{event.actor}</td>
                    <td>{state.projects.find((p) => p.id === event.project)?.name || '团队'}</td>
                    <td>{event.action}</td>
                    <td title={event.subject}>
                      <code>
                        {event.subject
                          .split(',')
                          .map((n) => n.slice(0, 8).toUpperCase())
                          .join(' · ') || '—'}
                      </code>
                    </td>
                    <td>
                      <span className={'bc-badge ' + (event.outcome === '成功' ? 'ok' : 'warn')}>
                        {event.outcome}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!events.total && (
            <div className="bc-empty-cell">
              <History size={22} />
              暂无操作记录
            </div>
          )}
          <div className="tm-foot">
            <small>记录关键操作的提交结果。异步任务结论请在任务中心或交付批次查看。</small>
            <div className="bc-pager">
              <button aria-label="上一页" onClick={() => go(page - 1)} disabled={page === 1}>
                <ChevronLeft size={15} />
              </button>
              {page} / {pages}
              <button aria-label="下一页" onClick={() => go(page + 1)} disabled={page === pages}>
                <ChevronRight size={15} />
              </button>
            </div>
          </div>
        </>
      )}
    </section>
  )
}

function EditMember({
  state,
  data,
  item,
  close,
  saved,
}: {
  state: State
  data: Status
  item?: Member
  close: () => void
  saved: (v: Response) => void
}) {
  const [name, write] = useState(item?.name || '')
  const [roles, grant] = useState<Record<string, string>>(item?.grants || { [state.project]: 'reader' })
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  async function save() {
    wait(true)
    try {
      saved(
        await memberApi<Response>(state, item ? 'grants' : 'add', {
          id: item?.id,
          version: item?.version,
          name,
          grants: Object.fromEntries(Object.entries(roles).filter(([, v]) => v)),
        }),
      )
    } catch (e) {
      fail((e as Error).message)
      wait(false)
    }
  }
  return (
    <Overlay
      title={item ? '调整项目权限' : '添加团队成员'}
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          <button className="secondary" onClick={close} disabled={busy}>
            取消
          </button>
          <button className="primary" disabled={busy || !name.trim()} onClick={save}>
            {busy ? <Spinner /> : <Check size={15} />}
            {item ? '保存权限' : '创建并生成凭证'}
          </button>
        </>
      }
    >
      <div className="bw bc-form">
        <label>
          成员姓名
          <input
            autoComplete="off"
            maxLength={32}
            value={name}
            disabled={!!item}
            placeholder="唯一姓名或内部员工编号"
            onChange={(e) => write(e.target.value)}
          />
        </label>
        <h3>项目角色</h3>
        {state.projects.map((p) => (
          <div key={p.id} className="tm-grant">
            <span>
              {p.name}
              {p.id === state.project && <small>当前项目</small>}
            </span>
            <select
              value={roles[p.id] || ''}
              aria-label={p.name + '角色'}
              onChange={(e) => grant({ ...roles, [p.id]: e.target.value })}
            >
              <option value="">无访问权限</option>
              {Object.entries(data.roles).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          </div>
        ))}
        <small>授权后可查看项目内客户资料，包括测试明细与原始任务材料。请逐项确认项目范围。</small>
        {error && <div className="form-error">{error}</div>}
      </div>
    </Overlay>
  )
}

function Secret({ value, close }: { value: string; close: () => void }) {
  const [copied, mark] = useState(false)
  const [ack, confirm] = useState(false)
  const [error, fail] = useState('')
  async function copy() {
    try {
      await navigator.clipboard.writeText(value)
      mark(true)
    } catch {
      fail('无法自动复制，请选中文本并手动复制。')
    }
  }
  return (
    <Overlay
      title="成员访问凭证"
      onClose={() => {
        if (ack) close()
      }}
      footer={
        <button className="primary" disabled={!ack} onClick={close}>
          完成
        </button>
      }
    >
      <div className="bw bc-form">
        <div className="bw-note">
          <LockKeyhole size={15} />
          凭证仅显示一次。请按团队认可的安全方式交给本人，切勿粘贴到代码、报告或问题台账。
        </div>
        <label>
          个人凭证
          <input value={value} readOnly autoComplete="off" onFocus={(e) => e.target.select()} />
        </label>
        <button className="secondary" onClick={copy}>
          {copied ? <Check size={14} /> : <Copy size={14} />}
          {copied ? '已复制' : '复制凭证'}
        </button>
        {error && <small>{error}</small>}
        <label className="bw-check">
          <input type="checkbox" checked={ack} onChange={(e) => confirm(e.target.checked)} />
          我已妥善保管本次凭证
        </label>
      </div>
    </Overlay>
  )
}

function Members({
  state,
  data,
  updated,
  message,
}: { data: Status; updated: (d: Status) => void } & TeamProps) {
  const [action, choose] = useState('')
  const [current, pick] = useState<Member>()
  const [search, query] = useState('')
  const [token, hold] = useState('')
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const close = () => {
    choose('')
    pick(undefined)
    fail('')
  }
  function saved(res: Response) {
    updated({ ...data, members: res.members })
    close()
    if (res.token) hold(res.token)
    else message('成员授权已更新')
  }
  async function execute() {
    if (!current) return
    wait(true)
    try {
      saved(await memberApi<Response>(state, action, { id: current.id, version: current.version }))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  function show(m: Member, op: string) {
    pick(m)
    choose(op)
  }
  const actions: Record<string, string> = { enable: '启用成员', disable: '停用成员', rotate: '重置凭证' }
  const list = data.members.filter((m) => m.name.toLowerCase().includes(search.toLowerCase().trim()))
  return (
    <section className="card tm-panel">
      <div className="tm-head">
        <h2>
          团队成员 <small>{data.members.filter((m) => m.enabled).length} 人已启用</small>
        </h2>
        <div className="rp-buttons">
          <label className="bc-search">
            <Search size={15} />
            <input placeholder="搜索成员" value={search} onChange={(e) => query(e.target.value)} />
          </label>
          <button className="primary" onClick={() => choose('add')}>
            <Plus size={15} />
            添加成员
          </button>
        </div>
      </div>
      <div className="tm-scroll">
        <table>
          <thead>
            <tr>
              <th>成员</th>
              <th>当前项目角色</th>
              <th>授权项目</th>
              <th>状态</th>
              <th>创建时间</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {list.map((m) => (
              <tr key={m.id}>
                <td>
                  <div className="tm-user">
                    <span>{m.name.charAt(0)}</span>
                    <div>
                      <b>{m.name}</b>
                      <small>{m.id.slice(0, 8).toUpperCase()}</small>
                    </div>
                  </div>
                </td>
                <td>{m.admin ? '团队管理员' : data.roles[m.grants[state.project]] || '无权限'}</td>
                <td>{m.admin ? '全部项目' : Object.keys(m.grants).length}</td>
                <td>
                  <span className={'bc-badge ' + (m.enabled ? 'ok' : 'muted')}>
                    {m.enabled ? '已启用' : '已停用'}
                  </span>
                </td>
                <td>{formatTime(m.created)}</td>
                <td>
                  {m.admin ? (
                    <small>通过服务端管理</small>
                  ) : (
                    <div className="rp-buttons">
                      <button className="link" onClick={() => show(m, 'edit')}>
                        项目授权
                      </button>
                      {!!m.enabled && (
                        <button className="link" onClick={() => show(m, 'rotate')}>
                          重置凭证
                        </button>
                      )}
                      <button className="link" onClick={() => show(m, m.enabled ? 'disable' : 'enable')}>
                        {m.enabled ? '停用' : '启用'}
                      </button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!list.length && <div className="bc-empty-cell">未找到成员</div>}
      {['add', 'edit'].includes(action) && (
        <EditMember state={state} data={data} item={current} close={close} saved={saved} />
      )}
      {token && <Secret value={token} close={() => hold('')} />}
      {actions[action] && current && (
        <Overlay
          title={actions[action]}
          onClose={close}
          footer={
            <>
              <button className="secondary" onClick={close}>
                取消
              </button>
              <button className="primary" disabled={busy} onClick={execute}>
                {busy ? <Spinner /> : <KeyRound size={15} />}确认{actions[action]}
              </button>
            </>
          }
        >
          <p>
            成员 {current.name} 的旧凭证和浏览器会话会立即失效。
            {action === 'disable' ? '已提交的后台任务将继续执行。' : '请安全保管新凭证。'}
          </p>
          {error && <div className="form-error">{error}</div>}
        </Overlay>
      )}
    </section>
  )
}

export function Team({ state, message }: TeamProps) {
  const session = useAccess()
  const [tab, choose] = useState(session.admin ? 'members' : 'roles')
  const [data, load] = useState<Status>()
  const [error, fail] = useState('')
  const refresh = () =>
    memberApi<Status>(state, 'status')
      .then((d) => {
        load(d)
        fail('')
      })
      .catch((e) => fail(e.message))
  useEffect(() => {
    void refresh()
  }, [state.project])
  return (
    <div className="tm bc">
      <div className="rp-title">
        <h1>团队与审计</h1>
        <div className="rp-buttons">
          <button className="secondary" onClick={refresh}>
            <RefreshCw size={15} />
            刷新
          </button>
          {session.browser && (
            <button className="secondary" onClick={() => logout().catch((e) => fail(e.message))}>
              <LogOut size={15} />
              退出登录
            </button>
          )}
        </div>
      </div>
      <div className="tm-identity card">
        <span>
          <ShieldCheck size={22} />
        </span>
        <div>
          <h2>{session.team ? session.name + ' · ' + session.label : '本地或共享工作区'}</h2>
          <small>
            {session.team
              ? '个人身份由服务端验证，权限按当前项目分配。'
              : '未启用个人身份验证。操作按工作区记录，署名由使用者填写。接入团队前请使用独立沙箱。'}
          </small>
        </div>
        <span className={'bc-badge ' + (session.team ? 'ok' : 'muted')}>
          {session.team ? '成员鉴权' : '共享身份'}
        </span>
      </div>
      {error && <div className="form-error">{error}</div>}
      {data && (
        <>
          <div className="bc-tabs">
            <div>
              {session.admin && (
                <button aria-pressed={tab === 'members'} onClick={() => choose('members')}>
                  <UsersRound size={15} />
                  成员管理
                </button>
              )}
              <button aria-pressed={tab === 'roles'} onClick={() => choose('roles')}>
                <Shield size={15} />
                权限矩阵
              </button>
              {data.audit && (
                <button aria-pressed={tab === 'audit'} onClick={() => choose('audit')}>
                  <ClipboardCheck size={15} />
                  操作审计
                </button>
              )}
            </div>
          </div>
          {tab === 'roles' && <RoleMatrix data={data} />}
          {tab === 'members' && session.admin && (
            <Members data={data} state={state} updated={load} message={message} />
          )}
          {tab === 'audit' && data.audit && <Events state={state} />}
        </>
      )}
    </div>
  )
}
