import { useEffect, useState } from 'react'
import {
  ArrowRight,
  BookOpenCheck,
  Check,
  ChevronRight,
  ClipboardList,
  GitCompareArrows,
  History,
  Inbox,
  Link2,
  RotateCcw,
  ShieldCheck,
  Sparkles,
} from 'lucide-react'
import type { Publish } from './Knowledge'
import { api, formatTime, type State } from './domain'
import { DataGrid } from './DataGrid'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import './sharing.css'

export const collab = <T,>(project: string, op: string, data: object = {}) =>
  api<T>('collaboration', { ...data, project, op })
export const memberName = () => localStorage.getItem('displayName') || '陈明'
type ReviewItem = {
  id: string
  created: number
  creator: string
  author: string
  state: string
  draft: Publish
  exchange?: { revision: number; digest: string; authenticated: boolean }
  comment: string
  reviewed: number
  reviewer: string
}
type Candidate = {
  id: string
  title: string
  version: number
  context: string
  status: string
  score: number
}
type Revision = { version: number; updated: number; data: Publish }
type Actions = { initial?: string; state: State; reload: () => void; edit: (v: Publish) => void }

export function Propose({
  state,
  draft,
  apply,
  linked,
}: {
  state: State
  draft: Publish
  apply: (item: Publish) => void
  linked: () => void
}) {
  const [pending, set] = useState('')
  const [error, fail] = useState('')
  const [selected, pick] = useState<Candidate>()
  const [related, list] = useState<Candidate[]>([])
  const access = useAccess()
  useEffect(() => {
    if (!draft.title?.trim()) {
      list([])
      return
    }
    let active = true
    const timer = window.setTimeout(
      () =>
        collab<Candidate[]>(state.project, 'related', {
          id: draft.id,
          kind: draft.kind,
          title: draft.title,
          area: draft.area,
        })
          .then((items) => {
            if (active) list(items)
          })
          .catch((e) => {
            if (active) fail(e.message)
          }),
      350,
    )
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [state.project, draft.id, draft.title, draft.area, draft.kind])
  async function extract() {
    fail('')
    set('draft')
    try {
      apply(await collab<Publish>(state.project, 'extract', { kind: draft.kind, ticket: draft.ticket }))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      set('')
    }
  }
  async function merge(c: Candidate) {
    set(c.id)
    fail('')
    try {
      await collab(state.project, 'signal', { id: c.id, version: c.version, ticket: draft.ticket })
      linked()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      set('')
    }
  }
  const suggest = !!draft.ticket && !draft.id && !draft.diagnosisId && draft.kind !== '测试规则'
  return (
    <>
      {suggest && (
        <div className="sh-propose">
          <div>
            <b>从问题提炼共性场景</b>
            <small>仅采用分类与核对类型生成模板。请补充脱敏后的真实复现条件与验收依据。</small>
          </div>
          <button className="secondary" disabled={!!pending} onClick={extract}>
            {pending === 'draft' ? <Spinner /> : <Sparkles size={15} />}生成草稿
          </button>
        </div>
      )}
      {related.length > 0 && (
        <div className="sh-related">
          <b>已发布的相似条目</b>
          {related.map((c) => (
            <div key={c.id}>
              <button className="link" onClick={() => pick(selected?.id === c.id ? undefined : c)}>
                <ChevronRight size={13} />
                {c.title} · {c.status}
              </button>
              {selected?.id === c.id && (
                <div>
                  <p>{c.context}</p>
                  {draft.kind === '产品需求' && access.can('share') && !draft.id && !draft.diagnosisId && (
                    <button className="secondary" disabled={!!pending} onClick={() => merge(c)}>
                      <Link2 size={14} />
                      {draft.ticket ? '将本问题并入此需求' : '登记本项目影响'}
                    </button>
                  )}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
      {error && <div className="form-error">{error}</div>}
    </>
  )
}

export function ReviewQueue({ state, edit, reload, initial }: Actions) {
  const access = useAccess()
  const [data, set] = useState<ReviewItem[]>([])
  const [visible, show] = useState(!!initial)
  const [all, history] = useState(false)
  const [selected, choose] = useState(initial || '')
  const [note, write] = useState('')
  const [error, fail] = useState('')
  const [confirm, ack] = useState(false)
  const [busy, wait] = useState(false)
  const [actor, who] = useState(access.name || memberName())
  const pending = data.filter((x) => x.state === '待复核')
  const rows = all ? data : pending
  const target = rows.find((r) => r.id === selected) || rows[0]
  const mine = target?.creator === (access.member || actor)
  const canReview = target?.state === '待复核' && !mine && access.can('publish')
  const canWithdraw = target?.state === '待复核' && mine && access.can('share')
  async function load() {
    try {
      set(await collab<ReviewItem[]>(state.project, 'inbox'))
      fail('')
    } catch (e) {
      fail((e as Error).message)
    }
  }
  useEffect(() => {
    void load()
  }, [state.project, visible])
  function reset(id = '') {
    choose(id)
    write('')
    fail('')
    ack(false)
  }
  async function action(decision: string) {
    wait(true)
    fail('')
    try {
      await collab(state.project, decision === '撤回' ? 'withdraw' : 'resolve', {
        id: target.id,
        actor,
        comment: note,
        decision,
        confirmed: confirm,
      })
      reset()
      await load()
      reload()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <>
      <button className="secondary" onClick={() => show(true)}>
        <Inbox size={15} />
        共享复核{pending.length > 0 ? ' · ' + pending.length : ''}
      </button>
      {visible && (
        <Overlay
          size="results"
          title={
            <>
              <ShieldCheck size={19} />
              共享复核
            </>
          }
          onClose={() => {
            if (!busy) show(false)
          }}
          footer={
            <>
              {error && <div className="bw-error">{error}</div>}
              <button className="secondary" disabled={busy} onClick={() => show(false)}>
                关闭
              </button>
              {target?.state === '已退回' && access.can('share') && (
                <button
                  className="primary"
                  onClick={() => {
                    show(false)
                    edit({ ...target.draft, id: target.draft.id || undefined })
                  }}
                >
                  <RotateCcw size={15} />
                  修改后重提
                </button>
              )}
              {canWithdraw && (
                <button disabled={busy} className="secondary" onClick={() => action('撤回')}>
                  撤回提报
                </button>
              )}
              {canReview && (
                <>
                  <button
                    className="secondary"
                    disabled={busy || !note.trim()}
                    onClick={() => action('退回')}
                  >
                    退回修改
                  </button>
                  <button
                    className="primary"
                    disabled={busy || !confirm || !note.trim()}
                    onClick={() => action('发布')}
                  >
                    <BookOpenCheck size={15} />
                    复核发布
                  </button>
                </>
              )}
            </>
          }
        >
          <div className="bw">
            <div className="bw-actions">
              <div className="bc-mode">
                <button
                  className={!all ? 'active' : ''}
                  onClick={() => {
                    history(false)
                    reset()
                  }}
                >
                  待复核 {pending.length}
                </button>
                <button
                  className={all ? 'active' : ''}
                  onClick={() => {
                    history(true)
                    reset()
                  }}
                >
                  <History size={14} />
                  全部记录
                </button>
              </div>
              <label>
                当前署名
                <input
                  disabled={access.team}
                  value={actor}
                  onChange={(e) => who(e.target.value)}
                  maxLength={40}
                />
              </label>
            </div>
            <p className="tm-info">
              仅当前项目成员可查看提报。复核发布后，其他项目组可查阅脱敏正文，不可查看来源问题及复核意见。
            </p>
            {target ? (
              <div className="sh-queue">
                <div className="sh-items">
                  {rows.map((r) => (
                    <button
                      className={r.id === target.id ? 'active' : ''}
                      key={r.id}
                      onClick={() => reset(r.id)}
                    >
                      <small>
                        {r.draft.kind} · {r.state}
                      </small>
                      <strong>{r.draft.title}</strong>
                      <small>
                        {r.author} · {formatTime(r.created)}
                      </small>
                    </button>
                  ))}
                </div>
                <article className="sh-review" key={target.id}>
                  <h2>{target.draft.title}</h2>
                  <small>
                    {target.draft.area} · {target.author} 提报
                  </small>
                  {target.exchange && (
                    <p className="qa-note">
                      离线接收 V{target.exchange.revision} ·{' '}
                      {target.exchange.authenticated ? '组织密钥已校验' : '仅有摘要，请另行核实来源'} · 摘要{' '}
                      {target.exchange.digest.slice(0, 12)}。请核实内容可在公司范围内共享。
                    </p>
                  )}
                  <h3>适用场景</h3>
                  {target.draft.investigation && (
                    <p>
                      来源调查 {target.draft.investigation.id.slice(0, 8).toUpperCase()} · R
                      {target.draft.investigation.version} · {target.draft.investigation.cause}
                      。仅本项目可见。请确认下列合成示例的适用边界。
                    </p>
                  )}
                  {target.draft.diagnosisId && (
                    <p>
                      来源复盘 V{target.draft.diagnosisVersion} · 关联 {target.draft.diagnosisCount}{' '}
                      条问题，发布前将重新检查来源版本。
                    </p>
                  )}
                  <p>{target.draft.context}</p>
                  <h3>{target.draft.kind === '产品需求' ? '研发需求' : '处理方案'}</h3>
                  <p>{target.draft.solution}</p>
                  <h3>验收标准</h3>
                  <p>{target.draft.acceptance}</p>
                  {target.draft.rules && <DataGrid value={target.draft.rules} label="规则包" />}
                  {canReview ? (
                    <div className="bc-form">
                      <label>
                        复核意见
                        <textarea
                          rows={2}
                          maxLength={1000}
                          value={note}
                          onChange={(e) => write(e.target.value)}
                          placeholder="核实适用边界、脱敏情况和验收依据"
                        />
                      </label>
                      <label className="bw-check">
                        <input type="checkbox" checked={confirm} onChange={(e) => ack(e.target.checked)} />
                        已核实内容可在公司内部共享
                      </label>
                    </div>
                  ) : target.state === '待复核' ? (
                    <div className="bw-note">等待其他有权限的成员复核。</div>
                  ) : (
                    <>
                      <h3>
                        {target.state} · {target.reviewer}
                      </h3>
                      <small>{formatTime(target.reviewed)}</small>
                      <p>{target.comment}</p>
                    </>
                  )}
                </article>
              </div>
            ) : (
              <div className="bc-empty-cell">
                <ClipboardList size={25} />
                当前没有{all ? '提报记录' : '待复核的提报'}
              </div>
            )}
          </div>
        </Overlay>
      )}
    </>
  )
}

export function Versions({ state, item }: { state: State; item: Publish }) {
  const [visible, show] = useState(false)
  const [versions, load] = useState<Revision[]>([])
  const [index, choose] = useState(1)
  const [error, fail] = useState('')
  const latest = versions[0],
    base = versions[index]
  async function open() {
    show(true)
    choose(1)
    fail('')
    try {
      load(await collab<Revision[]>(state.project, 'versions', { id: item.id, version: item.version }))
    } catch (e) {
      fail((e as Error).message)
    }
  }
  const fields = [
    ['title', '标题'],
    ['context', '场景'],
    ['area', '模块'],
    ['solution', '方案'],
    ['acceptance', '验收'],
    ['rules', '规则'],
    ['status', '状态'],
    ['release', '版本计划'],
  ] as const
  if ((item.version || 0) <= 1) return null
  return (
    <>
      <button className="secondary" onClick={open}>
        <GitCompareArrows size={14} />
        版本对比
      </button>
      {visible && (
        <Overlay title="共享版本对比" size="results" onClose={() => show(false)}>
          {error ? (
            <div className="form-error">{error}</div>
          ) : !latest ? (
            <Spinner />
          ) : !base ? (
            <small>未留存早期版本的完整正文，可查看条目变更记录。</small>
          ) : (
            <div className="bw">
              <div className="sh-version">
                <select
                  aria-label="选择较早版本"
                  value={index}
                  onChange={(e) => choose(Number(e.target.value))}
                >
                  {versions.slice(1).map((r, i) => (
                    <option key={r.version} value={i + 1}>
                      V{r.version} · {formatTime(r.updated)}
                    </option>
                  ))}
                </select>
                <ArrowRight size={16} />
                <b>
                  最新 V{latest.version} · {formatTime(latest.updated)}
                </b>
              </div>
              {fields
                .filter(([k]) => base.data[k] !== latest.data[k])
                .map(([k, title]) => (
                  <div className="sh-diff" key={k}>
                    <strong>{title}</strong>
                    <p>{base.data[k] || '—'}</p>
                    <p>{latest.data[k] || '—'}</p>
                  </div>
                ))}
              {fields.every(([k]) => base.data[k] === latest.data[k]) && (
                <small>
                  <Check size={14} /> 共享正文字段一致。
                </small>
              )}
            </div>
          )}
        </Overlay>
      )}
    </>
  )
}
