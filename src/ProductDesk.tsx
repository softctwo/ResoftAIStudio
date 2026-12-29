import { useEffect, useState } from 'react'
import {
  ArrowRight,
  ArrowUpRight,
  Check,
  ChevronRight,
  CircleCheck,
  ClipboardList,
  Download,
  GitBranch,
  Link2,
  MessageSquareText,
  Plus,
  RefreshCw,
  Search,
  UsersRound,
} from 'lucide-react'
import { useAccess } from './Access'
import { api, formatTime, saveBlob, today, type State, type Ticket } from './domain'
import type { Publish } from './Knowledge'
import { Overlay, Spinner } from './common'
import { collab, memberName, ReviewQueue, Versions } from './Sharing'
import { batchApi, type BatchHead } from './batch'
import './product.css'
import {
  Coverage,
  PolicyEditor,
  TrialDialog,
  TrialRecord,
  TrialDownload,
  type Round,
  type Trial,
} from './ProductAcceptance'

type EventRow = {
  version: number
  state: string
  previous: string
  owner: string
  priority: string
  release: string
  due: string
  note: string
  created: number
}
type Reply = {
  trial: Trial | null
  cycle: number
  actor: string
  state: string
  note: string
  created: number
  kind: string
  ref: string
}
import { ReuseTrial, type Exercise } from './ReuseTrial'
export type Item = {
  exercise?: Exercise
  round: Round
  id: string
  version: number
  title: string
  area: string
  status: string
  owner: string
  priority: string
  due: string
  release: string
  context: string
  solution: string
  acceptance: string
  own: boolean
  projects: number
  evidence: number
  cycle: number
  involved: boolean
  investigations?: import('./Knowledge').PrivateStudy[]
  tickets: string[]
  response: string
  feedbackVersion: number
  comments: Reply[]
  failed: number
  passed: number
  events: EventRow[]
  next: string[]
  updated: number
}
type Pool = { items: Item[]; stages: string[]; owners: string[] }
type Props = {
  investigate: (id: string) => void
  initial?: string
  state: State
  edit: (item: Publish) => void
  message: (s: string) => void
  source: (t: Ticket) => void
  open: (id: string) => void
  batch: (id: string) => void
  cases: () => void
}
export type FormProps = {
  state: State
  item: Item
  options: Pool
  op: string
  cancel: () => void
  saved: () => void
}
const tags = ['P0', 'P1', 'P2', 'P3']
const phaseColor = ['#768bab', '#5486d6', '#1764ed', '#c2852c', '#139574']
function Priority({ p }: { p: string }) {
  return <span className={'pd-priority ' + p}>{p}</span>
}
function ProjectIssues({
  project,
  select,
  value,
}: {
  project: string
  select: (id: string) => void
  value: string
}) {
  const [q, search] = useState('')
  const [list, load] = useState<Ticket[]>([])
  const [error, fail] = useState('')
  const [page, go] = useState(1)
  const [pages, limit] = useState(1)
  useEffect(() => {
    let active = true
    const timer = window.setTimeout(
      () =>
        api<{ items: Ticket[]; total: number }>('case-list', { project, q, page })
          .then((res) => {
            if (active) {
              load(res.items)
              limit(Math.ceil(res.total / 25))
              fail('')
            }
          })
          .catch((e) => {
            if (active) fail(e.message)
          }),
      160,
    )
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [project, q, page])
  return (
    <div className="pd-issue-picker">
      <div className="bw-actions">
        <label className="bc-search">
          <Search size={15} />
          <input
            value={q}
            maxLength={200}
            onChange={(e) => {
              search(e.target.value)
              go(1)
            }}
            placeholder="搜索本项目问题"
          />
        </label>
        {pages > 1 && (
          <div className="rp-buttons">
            <button disabled={page === 1} onClick={() => go(page - 1)}>
              上页
            </button>
            {page} / {pages}
            <button disabled={page >= pages} onClick={() => go(page + 1)}>
              下页
            </button>
          </div>
        )}
      </div>
      {error && <small>{error}</small>}
      <div>
        {list.map((t) => (
          <button
            key={t.id}
            onClick={() => select(t.id === value ? '' : t.id)}
            className={value === t.id ? 'selected' : ''}
          >
            <span>
              {t.title}
              <small>
                {t.category} · {t.status} · {t.owner}
              </small>
            </span>
            {value === t.id && <Check size={16} />}
          </button>
        ))}
      </div>
      {value && <small>已选问题 · {value.slice(0, 8).toUpperCase()}</small>}
    </div>
  )
}

function Action(props: FormProps) {
  return props.op === 'feedback' && props.item.round.policy === 'proof' ? (
    <TrialDialog {...props} />
  ) : (
    <ProjectForm {...props} />
  )
}
function ProjectForm({ state, item, options, op, cancel, saved }: FormProps) {
  const [policy, choosePolicy] = useState(
    item.round.policy === 'proof' ? 'proof' : item.projects > 1 ? 'all' : 'any',
  )
  const [lines, updateLines] = useState(
    item.round.criteria.length
      ? item.round.criteria.map((c) => c.title).join('\n')
      : item.acceptance
          .split(/[。\n]+/)
          .map((t) => t.trim())
          .filter(Boolean)
          .join('\n'),
  )
  const access = useAccess()
  const [priority, rank] = useState(item.priority)
  const [status, move] = useState(
    item.status === '待验收' && !item.round.ready ? '研发中' : item.next.at(-1) || item.status,
  )
  const [owner, assign] = useState(item.owner)
  const [release, plan] = useState(item.release)
  const [due, schedule] = useState(item.due)
  const [note, write] = useState('')
  const [confirmed, ack] = useState(false)
  const [ticket, link] = useState('')
  const [actor, who] = useState(access.name || memberName())
  const [evidence, select] = useState('')
  const [result, answer] = useState('')
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const [runs, set] = useState<BatchHead[]>([])
  const isMove = op === 'move',
    feedback = op === 'feedback'
  const title = isMove ? '推进研发' : feedback ? '登记项目回访' : '登记项目影响'
  useEffect(() => {
    if (feedback)
      batchApi<{ items: BatchHead[] }>(state.project, 'index')
        .then((r) => set(r.items.filter((b) => b.state === 'ready')))
        .catch((e) => fail(e.message))
  }, [state.project, feedback])
  async function save() {
    wait(true)
    fail('')
    try {
      const [kind, ref] = evidence.split('/')
      await collab(state.project, op, {
        id: item.id,
        version: item.version,
        ...(isMove
          ? {
              priority,
              status,
              owner,
              release,
              due,
              note,
              confirmed,
              ...(status === '待验收'
                ? {
                    policy,
                    criteria:
                      policy === 'proof'
                        ? lines
                            .split('\n')
                            .map((s) => s.trim())
                            .filter(Boolean)
                        : [],
                  }
                : {}),
              ...(status === '已验收' ? { roundStamp: item.round.stamp } : {}),
            }
          : feedback
            ? {
                state: result,
                feedbackVersion: item.feedbackVersion,
                note,
                actor,
                kind: kind || '',
                ref: ref || '',
              }
            : { ticket }),
      })
      saved()
    } catch (e) {
      fail((e as Error).message)
      wait(false)
    }
  }
  return (
    <Overlay
      size="wide"
      title={title}
      onClose={() => {
        if (!busy) cancel()
      }}
      footer={
        <>
          <button className="secondary" disabled={busy} onClick={cancel}>
            取消
          </button>
          <button
            className="primary"
            disabled={
              busy ||
              (isMove && (!confirmed || (status === '已验收' && !item.round.ready))) ||
              (!isMove && !feedback && item.involved && !ticket)
            }
            onClick={save}
          >
            {busy ? <Spinner /> : <Check size={15} />}
            {isMove ? '保存进度' : feedback ? '提交回访' : '确认登记'}
          </button>
        </>
      }
    >
      <div className="bw bc-form">
        <div>
          <strong>{item.title}</strong>
          <small>
            {item.status} · {item.release || '未定版本'} · {item.projects} 个项目涉及
          </small>
        </div>
        {isMove ? (
          <>
            <div className="pd-half">
              <label>
                目标状态
                <select value={status} onChange={(e) => move(e.target.value)}>
                  {[...item.next, ...(['待验收', '已验收'].includes(item.status) ? [] : [item.status])].map(
                    (v) => (
                      <option key={v} disabled={v === '已验收' && !item.round.ready}>
                        {v}
                      </option>
                    ),
                  )}
                </select>
              </label>
              <label>
                优先级
                <select value={priority} onChange={(e) => rank(e.target.value)}>
                  {tags.map((v) => (
                    <option key={v}>{v}</option>
                  ))}
                </select>
              </label>
              <label>
                负责组
                <select value={owner} onChange={(e) => assign(e.target.value)}>
                  {options.owners.map((v) => (
                    <option key={v}>{v}</option>
                  ))}
                </select>
              </label>
              <label>
                目标版本
                <input
                  disabled={status === '已验收'}
                  value={release}
                  maxLength={60}
                  onChange={(e) => plan(e.target.value)}
                  placeholder="如 2.8.0"
                />
              </label>
              <label>
                计划完成日期
                <input type="date" value={due} onChange={(e) => schedule(e.target.value)} />
              </label>
            </div>
            {status === '待验收' && (
              <PolicyEditor value={policy} change={choosePolicy} lines={lines} set={updateLines} />
            )}
            {item.status === '待验收' && (
              <div className="bw-note">
                第 {item.cycle} 轮 · {item.round.label} · 通过 {item.passed} / {item.round.scope}，未通过{' '}
                {item.failed}，待重验 {item.round.stale}，未反馈 {item.round.pending}。
                {item.round.ready ? '已满足回访条件。' : '尚未满足验收条件。'}退回研发后再次提验将重新计数。
              </div>
            )}
            <label>
              变更依据
              <textarea
                rows={3}
                maxLength={500}
                value={note}
                onChange={(e) => write(e.target.value)}
                placeholder="记录排期、实现范围或验收决定。请勿包含客户名称和实际数据。"
              />
            </label>
            <label className="bw-check">
              <input type="checkbox" checked={confirmed} onChange={(e) => ack(e.target.checked)} />
              已确认进度与变更说明可在公司内共享
            </label>
          </>
        ) : feedback ? (
          <>
            <div className="bw-note">
              <ClipboardList size={15} />
              回访说明、经办人与项目证据仅对本项目可见。公司需求池按项目汇总本轮最新结果。
            </div>
            <div className="pd-half">
              <label>
                本轮结果
                <select
                  value={result}
                  onChange={(e) => {
                    answer(e.target.value)
                    select('')
                  }}
                >
                  <option value="">选择回访结论</option>
                  <option>通过</option>
                  <option>未通过</option>
                </select>
              </label>
              <label>
                经办人
                <input
                  maxLength={40}
                  disabled={access.team}
                  value={actor}
                  onChange={(e) => who(e.target.value)}
                />
              </label>
            </div>
            <label>
              关联本项目的验证证据
              <select value={evidence} onChange={(e) => select(e.target.value)}>
                <option value="">在回访说明中记录外部依据</option>
                {runs.map((b) => (
                  <option key={b.id} value={'batch/' + b.id}>
                    批次 · {b.name} V{b.revision}
                  </option>
                ))}
                {state.tasks
                  .filter(
                    (t) =>
                      !['ssh', 'deploy', 'package', 'weekly', 'delivery'].includes(t.kind) &&
                      (t.status === 'done' || (result === '未通过' && t.status === 'waiting')),
                  )
                  .map((t) => (
                    <option key={t.id} value={'task/' + t.id}>
                      任务 · {t.title}
                    </option>
                  ))}
              </select>
            </label>
            <label>
              回访说明
              <textarea
                value={note}
                onChange={(e) => write(e.target.value)}
                maxLength={1200}
                rows={4}
                placeholder="记录实测环境、步骤、结果和证据编号"
              />
            </label>
          </>
        ) : (
          <>
            <div className="bw-note">
              <Link2 size={15} />
              登记当前项目也受此需求影响。
              {item.involved ? '已登记的项目需追加本项目问题。' : '可以只登记项目，也可以关联一项原始问题。'}
              其他项目只看到汇总数量。
            </div>
            <ProjectIssues project={state.project} value={ticket} select={link} />
          </>
        )}
        {error && (
          <div className="bw-error" role="alert">
            {error}
          </div>
        )}
      </div>
    </Overlay>
  )
}

function ItemView({
  investigate,
  item,
  state,
  action,
  source,
  open,
  batch,
  message,
  edit,
}: Props & { item: Item; action: (v: string) => void }) {
  const access = useAccess()
  async function showTicket(id: string) {
    try {
      source(await api<Ticket>('case-detail', { project: state.project, id }))
    } catch (e) {
      message((e as Error).message)
    }
  }
  return (
    <section className="card pd-detail">
      <div className="pd-item-bar">
        <small>
          REQ-{item.id.slice(0, 8).toUpperCase()}　V{item.version}
        </small>
        <Priority p={item.priority} />
      </div>
      <h2>{item.title}</h2>
      <div className="pd-item-bar">
        <span className="bc-badge">{item.status}</span>
        <small>
          {item.owner}　{item.release || '未定版本'}
        </small>
      </div>
      <div className="pd-score">
        <div>
          <b>{item.projects}</b>
          <small>涉及项目</small>
        </div>
        <div>
          <b>{item.evidence}</b>
          <small>关联问题</small>
        </div>
        <div>
          <b>
            {item.passed} / {item.round.scope}
          </b>
          <small>本轮通过</small>
        </div>
      </div>
      <div className="rp-buttons">
        {access.can('product') && (
          <button className="primary" onClick={() => action('move')}>
            <GitBranch size={15} />
            {item.status === '已验收' ? '重新打开' : '推进研发'}
          </button>
        )}
        {item.status === '待验收' && item.involved && access.can('issue') && (
          <button className="secondary" onClick={() => action('feedback')}>
            <MessageSquareText size={15} />
            {item.response ? '更新回访' : '项目回访'}
          </button>
        )}
        {access.can('share') && (
          <button className="secondary" onClick={() => action('signal')}>
            <Link2 size={14} />
            {item.involved ? '追加问题' : '本项目也涉及'}
          </button>
        )}
      </div>
      {item.cycle > 0 && <Coverage item={item} />}
      {item.failed > 0 && !item.round.closed && (
        <div className="pd-warning">{item.failed} 个项目回访未通过，需退回研发或复测确认。</div>
      )}
      <div className="pd-section">
        <h3>业务场景</h3>
        <p>{item.context}</p>
        <h3>需求说明</h3>
        <p>{item.solution}</p>
        <h3>验收标准</h3>
        <p>{item.acceptance}</p>
        {item.exercise && (
          <ReuseTrial
            key={[state.project, item.id, item.version].join('.')}
            project={state.project}
            link={{ id: item.id, version: item.version, adopted: false, exercise: item.exercise }}
          />
        )}
      </div>
      <div className="rp-buttons">
        {item.own && item.status === '待评估' && access.can('share') && (
          <button
            className="secondary"
            onClick={() =>
              edit({
                id: item.id,
                version: item.version,
                kind: '产品需求',
                area: item.area,
                title: item.title,
                context: item.context,
                solution: item.solution,
                acceptance: item.acceptance,
              })
            }
          >
            编辑说明
          </button>
        )}
        <Versions state={state} item={item} />
      </div>
      {(item.involved || item.comments.length > 0) && (
        <div className="pd-section">
          <h3>本项目证据</h3>
          {!!item.comments.length && access.can('internal') && (
            <TrialDownload project={state.project} item={item} />
          )}
          {!!item.investigations?.length && (
            <div className="pd-buttons">
              {item.investigations.map((v) => (
                <button className="link" key={v.report + v.cause} onClick={() => investigate(v.report)}>
                  本项目调查 · {v.cause} R{v.revision} · {v.method}至 V{v.edition} <ArrowUpRight size={13} />
                </button>
              ))}
            </div>
          )}
          {!!item.tickets.length && (
            <div className="rp-buttons">
              {item.tickets.map((id) => (
                <button className="link" key={id} onClick={() => showTicket(id)}>
                  问题 {id.slice(0, 8).toUpperCase()}
                  <ArrowUpRight size={13} />
                </button>
              ))}
            </div>
          )}
          {!item.tickets.length && !item.investigations?.length && !item.comments.length && (
            <small>本项目已登记影响，暂无关联问题。</small>
          )}
          {item.comments.map((r, i) => (
            <div className="pd-event" key={i}>
              <b>
                第 {r.cycle} 轮 · {r.state}
              </b>
              <small>
                {r.actor} · {formatTime(r.created)}
              </small>
              <p>{r.note}</p>
              {r.trial && <TrialRecord trial={r.trial} />}
              {r.ref && (
                <button className="link" onClick={() => (r.kind === 'batch' ? batch(r.ref) : open(r.ref))}>
                  查看验证证据
                  <ChevronRight size={13} />
                </button>
              )}
            </div>
          ))}
        </div>
      )}
      {item.events.length > 0 && (
        <div className="pd-section">
          <h3>变更记录</h3>
          {item.events.map((e) => (
            <div key={e.version} className="pd-event">
              <b>
                {e.previous} <ArrowRight size={13} /> {e.state}
              </b>
              <small>
                V{e.version} · {e.owner} · {e.release || '未排期'} · {formatTime(e.created)}
              </small>
              <p>{e.note}</p>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}

export function ProductDesk(props: Props) {
  const { state, edit, message, cases } = props
  const access = useAccess()
  const [pool, load] = useState<Pool>()
  const [error, fail] = useState('')
  const [q, search] = useState('')
  const [stage, choose] = useState('')
  const [mine, limit] = useState(false)
  const [acceptance, focus] = useState('')
  const [sort, order] = useState('优先级')
  const [key, set] = useState(props.initial || '')
  const [modal, show] = useState('')
  const [busy, wait] = useState(false)
  const reload = async () => {
    try {
      load(await collab<Pool>(state.project, 'products'))
      fail('')
    } catch (e) {
      fail((e as Error).message)
    }
  }
  useEffect(() => {
    void reload()
  }, [state.project])
  async function download() {
    wait(true)
    try {
      const file = await collab<{ encoded: string }>(state.project, 'export')
      saveBlob(
        new Blob([Uint8Array.from(atob(file.encoded), (x) => x.charCodeAt(0))], {
          type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        }),
        '监管产品迭代清单-' + today() + '.xlsx',
      )
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const rows = (pool?.items || []).filter(
    (r) =>
      (!stage || r.status === stage) &&
      (!mine || r.involved) &&
      (!acceptance ||
        (r.status === '待验收' &&
          (acceptance === '待我回访'
            ? r.involved && r.response !== '通过'
            : acceptance === '可验收'
              ? r.round.ready
              : acceptance === '待重验'
                ? r.round.stale > 0
                : r.failed > 0))) &&
      [r.title, r.area, r.solution, r.context, r.release, r.owner, 'REQ-' + r.id.slice(0, 8)]
        .join(' ')
        .toLowerCase()
        .includes(q.toLowerCase().trim()),
  )
  if (sort === '项目覆盖') rows.sort((a, b) => b.projects - a.projects || b.evidence - a.evidence)
  if (sort === '最近变更') rows.sort((a, b) => b.updated - a.updated)
  if (sort === '计划完成') rows.sort((a, b) => (a.due || '9999').localeCompare(b.due || '9999'))
  const selected = rows.find((r) => r.id === key) || rows[0]
  return (
    <div className="pd bc">
      <div className="rp-title">
        <div>
          <h1>产品需求池</h1>
          <small>按共性需求合并项目反馈，跟踪排期、研发版本与验收回访。</small>
        </div>
        <div className="rp-buttons">
          <ReviewQueue state={state} edit={edit} reload={reload} />
          {access.can('product') && (
            <button className="secondary" disabled={busy || !pool?.items.length} onClick={download}>
              {busy ? <Spinner /> : <Download size={15} />}导出清单
            </button>
          )}
          {access.can('share') && (
            <button className="primary" onClick={() => edit({ kind: '产品需求' })}>
              <Plus size={15} />
              登记需求
            </button>
          )}
        </div>
      </div>
      {error && <div className="bw-error">{error}</div>}
      {!pool && !error && <Spinner />}
      {pool && (
        <>
          <div className="card pd-stages">
            {pool.stages.map((name, i) => (
              <button
                key={name}
                className={name === stage ? 'selected' : ''}
                onClick={() => choose(stage === name ? '' : name)}
              >
                <i style={{ background: phaseColor[i] }} />
                <span>{name}</span>
                <b>{pool.items.filter((r) => r.status === name).length}</b>
                {i === 4 ? <CircleCheck size={16} /> : <ChevronRight size={15} />}
              </button>
            ))}
          </div>
          <div className="bc-filters">
            <label className="bc-search">
              <Search size={15} />
              <input
                value={q}
                onChange={(e) => search(e.target.value)}
                placeholder="搜索模块、需求、版本或组"
              />
            </label>
            <select aria-label="需求排序" value={sort} onChange={(e) => order(e.target.value)}>
              {['优先级', '项目覆盖', '计划完成', '最近变更'].map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
            <label className="bw-check">
              <input type="checkbox" checked={mine} onChange={(e) => limit(e.target.checked)} />
              本项目涉及
            </label>
            <select aria-label="验收筛选" value={acceptance} onChange={(e) => focus(e.target.value)}>
              <option value="">全部验收进度</option>
              {['待我回访', '可验收', '待重验', '未通过'].map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
            {(stage || mine || q || acceptance) && (
              <button
                className="link"
                onClick={() => {
                  search('')
                  choose('')
                  limit(false)
                  focus('')
                }}
              >
                重置
              </button>
            )}
            <div className="bc-tools">
              <span>共 {rows.length} 个需求</span>
              <button title="刷新" onClick={reload}>
                <RefreshCw size={15} />
              </button>
            </div>
          </div>
          {selected ? (
            <div className="pd-layout">
              <div className="card pd-list">
                <table>
                  <thead>
                    <tr>
                      <th>产品需求 / 模块</th>
                      <th>优先级</th>
                      <th>阶段</th>
                      <th>影响范围</th>
                      <th>目标版本 / 日期</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((v) => (
                      <tr
                        key={v.id}
                        onClick={() => set(v.id)}
                        className={v.id === selected.id ? 'selected' : ''}
                      >
                        <td>
                          <button onClick={() => set(v.id)}>{v.title}</button>
                          <small>
                            {v.area} · {v.owner}
                          </small>
                        </td>
                        <td>
                          <Priority p={v.priority} />
                        </td>
                        <td>
                          <span
                            className={
                              'bc-badge ' +
                              (v.status === '已验收' ? 'ok' : v.status === '待评估' ? 'muted' : '')
                            }
                          >
                            {v.status}
                          </span>
                        </td>
                        <td>
                          <b>{v.projects} 个项目</b>
                          <small>
                            {v.status === '待验收'
                              ? '通过 ' + v.passed + ' / ' + v.round.scope
                              : v.evidence + ' 个问题'}
                          </small>
                        </td>
                        <td>
                          {v.release || '待排期'}
                          <small
                            className={v.due && v.due < today() && v.status !== '已验收' ? 'bc-delta' : ''}
                          >
                            {v.due || '—'}
                          </small>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <ItemView key={selected.id} item={selected} {...props} action={show} />
            </div>
          ) : (
            <div className="card pd-zero">
              <UsersRound size={30} />
              <h2>{pool.items.length ? '未找到符合条件的需求' : '从项目问题开始整理共性需求'}</h2>
              <p>在问题台账选择「转为产品需求」，生成场景草稿并查找相似需求，原始问题保留在项目内。</p>
              <button className="secondary" onClick={cases}>
                打开问题台账
                <ArrowRight size={15} />
              </button>
            </div>
          )}
          {selected && modal && (
            <Action
              state={state}
              op={modal}
              item={selected}
              options={pool}
              cancel={() => show('')}
              saved={() => {
                show('')
                void reload()
                choose('')
                focus('')
                set(selected.id)
                message('需求记录已更新')
              }}
            />
          )}
        </>
      )}
    </div>
  )
}
