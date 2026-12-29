import { useEffect, useState } from 'react'
import { ArrowUpRight, ClipboardCheck, FileWarning, RotateCcw, ShieldCheck } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { formatTime, type Ticket } from './domain'
import { useAccess } from './Access'
import { CLOSE_TEAM, standaloneCloseBlocked } from './issueClose'
import { PopulationReview } from './PopulationScope'
import { QualityWizard } from './QualityWizard'
import { qa, downloadQa, type Config, type PopulationStats } from './quality'
import './quality.css'
import './scope-return.css'

type Card = {
  id: string
  revision: number
  name: string
  sheet: string
  created: number
  actor: string
  sha: string
  digest: string
  total: number
  included: number
  problems: number
}
type Check = {
  id: string
  name: string
  sheet: string
  actor: string
  created: number
  state: string
  step: string
  revision: number
  input: string
  sha: string
  issues?: number
  total?: number
  included?: number
  outside?: number
}
type Signature = {
  actor: string
  id: string
  created: number
  decision: string
  basis: string
  category: string
  note: string
  proof: string
  run: string
}
export type ScopeInfo = {
  ticket: Ticket
  selected: {
    id: string
    parent: string
    revision: number
    actor: string
    created: number
    note: string
    owner: string
    due: string
    config: Config
    stats: PopulationStats
    proof: string
  }
  cards: Card[]
  runs: Check[]
  history: Signature[]
  active: boolean
  independent: boolean
  decision: string
  verified: string
  token: string
}
type Props = {
  project: string
  actor: string
  ticket: string
  close: () => void
  changed: () => void
  open: (id: string) => void
}
const display = (n?: number) => n?.toLocaleString('zh-CN') ?? '—'
const label = (name: string, sheet: string) => name + (sheet ? ' / ' + sheet : '')

function Evidence({
  info: d,
  open,
  pick,
}: {
  info: ScopeInfo
  open: (id: string) => void
  pick: (v: number) => void
}) {
  const t = d.ticket
  const { config: c, stats, revision, actor, note, created, proof } = d.selected
  const last = d.cards.length
  const record = d.cards[revision - 1]
  return (
    <>
      <div className="qr-heading">
        <div>
          <strong>{c.plan.name}</strong>
          <small>
            退回 {last} 次　·　{t.owner}　·　期限 {t.due || '未指定'}　·　{t.id.slice(0, 8).toUpperCase()}
          </small>
        </div>
        <span className={'qa-tag ' + (t.status === '已关闭' ? '' : 'watch')}>
          {d.verified && t.status === '待复测' ? '待核验' : t.status}
        </span>
      </div>
      {d.runs
        .slice()
        .reverse()
        .map((r) => (
          <div key={r.id} className={'qr-round ' + (r.state === 'ready' ? 'qr-pass' : '')}>
            <div className="qa-bar">
              <strong>{r.state === 'ready' ? '重送范围符合' : '已提交重送 · ' + r.step}</strong>
              <small>
                {r.actor}　{formatTime(r.created)}
              </small>
              {r.state === 'ready' && (
                <button className="link" onClick={() => open(r.id)}>
                  打开测试结果 <ArrowUpRight size={13} />
                </button>
              )}
            </div>
            <div>
              {label(r.name, r.sheet)}　<code title={r.input}>{r.input.slice(0, 16)}</code>
            </div>
            {r.state === 'ready' && (
              <div>
                实际参检 {display(r.included)} / {display(r.total)} 行　·　范围外 {display(r.outside)}{' '}
                行　·　规则检出 {display(r.issues)} 项异常，单独处理
              </div>
            )}
          </div>
        ))}
      <section className="qr-trace">
        <div className="qa-bar">
          <strong>退回依据</strong>
          <select aria-label="查看退回轮次" value={revision} onChange={(e) => pick(Number(e.target.value))}>
            {d.cards.map((v) => (
              <option value={v.revision} key={v.id}>
                第 {v.revision} 次 · {formatTime(v.created)} · {v.problems} 项原因
              </option>
            ))}
          </select>
        </div>
        <div className="qr-line">
          <FileWarning size={16} />
          <b>{label(c.name, c.source.sheet)}</b>
          <small>　表头第 {c.source.header} 行</small>
        </div>
        <div>
          {actor}　·　{formatTime(created)}　·　{note}
        </div>
        <details>
          <summary>原始材料、规则和摘要</summary>
          <dl>
            <dt>原责任人</dt>
            <dd>
              {d.selected.owner}　·　期限 {d.selected.due || '未指定'}
            </dd>
            <dt>检查口径</dt>
            <dd>
              {c.plan.scope || '未另填范围说明'}　·　{c.plan.rules.length} 条规则　·　业务键{' '}
              {c.plan.keys.join(' + ') || '未设置'}
            </dd>
            {c.book && (
              <>
                <dt>发文依据</dt>
                <dd>
                  {c.book.reference}　·　R{c.book.revision}　·　{c.book.day}
                </dd>
              </>
            )}
            <dt>材料 SHA-256</dt>
            <dd>{record.sha}</dd>
            <dt>预检 SHA-256</dt>
            <dd>{proof}</dd>
            <dt>退回 SHA-256</dt>
            <dd>{record.digest}</dd>
          </dl>
        </details>
        <PopulationReview key={revision} returned={revision} report={stats} value={c.plan.population} />
      </section>
    </>
  )
}

function Resolve({
  info: d,
  project,
  actor,
  saved,
  busy,
  wait,
}: {
  info: ScopeInfo
  project: string
  actor: string
  saved: (v: ScopeInfo) => void
  busy: boolean
  wait: (v: boolean) => void
}) {
  const access = useAccess()
  const [basis, record] = useState('')
  const [note, write] = useState('')
  const [category, set] = useState(d.ticket.category)
  const [agreed, confirm] = useState(false)
  const [error, fail] = useState('')
  const withdraw = !d.verified
  if (!d.decision || !access.can('accept')) return null
  if (standaloneCloseBlocked(access.team, project)) return <div className="qa-note">{CLOSE_TEAM}</div>
  if (!d.independent)
    return <div className="qa-note">请由未参与登记和重送、有复核签收权限的其他成员核验。</div>
  const allowed = agreed && !!actor.trim() && basis.trim().length >= 2 && note.trim().length >= 8 && !busy
  async function sign() {
    if (!allowed) return
    wait(true)
    fail('')
    try {
      saved(
        await qa<ScopeInfo>(project, 'scopeResolve', {
          id: d.ticket.id,
          token: d.token,
          decision: d.decision,
          category,
          actor,
          note,
          basis,
          withdraw,
          confirmed: true,
        }),
      )
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <details className="qr-sign" open={!withdraw}>
      <summary>{withdraw ? '原送测范围有误，核验撤回审批' : '核验重送范围并关单'}</summary>
      <p>
        {withdraw
          ? '原约定确已作废时使用。撤回后保留退回记录，不计为送测通过。修订口径请另建计划。'
          : '只关闭送测范围问题。业务规则异常、逐笔复测和最终报送结论均须分别处理。'}
      </p>
      <div className="qr-fields">
        <label>
          最终归因
          <select value={category} onChange={(e) => set(e.target.value)}>
            {['数据问题', '口径问题', '实施问题', '产品问题'].map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
        </label>
        <label>
          {withdraw ? '撤回审批编号' : '核验依据编号'}
          <input maxLength={160} value={basis} onChange={(e) => record(e.target.value)} />
        </label>
        <label>
          核验结论
          <input
            maxLength={800}
            value={note}
            placeholder="至少 8 字，记录核实结果和后续安排"
            onChange={(e) => write(e.target.value)}
          />
        </label>
      </div>
      <div className="qa-bar">
        <label className="qa-consent">
          <input type="checkbox" checked={agreed} onChange={(e) => confirm(e.target.checked)} />
          {withdraw
            ? '已核实审批记录，同意撤回原约定，不标记送测通过'
            : '已核对重送底稿和完整范围，业务异常另行处理'}
        </label>
        <button className="secondary" onClick={sign} disabled={!allowed}>
          {busy ? <Spinner /> : <ShieldCheck size={15} />}
          {withdraw ? '确认撤回约定' : '确认范围已核实'}
        </button>
      </div>
      <small>
        核验人　{actor}　·　{access.team ? '以登录账号核实独立性' : '单机仅记录当前署名，不校验账号独立性'}
      </small>
      {error && (
        <div role="alert" className="form-error">
          {error}
        </div>
      )}
    </details>
  )
}

export default function ScopeRecord({ project, ticket, actor, close, open, changed }: Props) {
  const access = useAccess()
  const [info, set] = useState<ScopeInfo>()
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const [revision, pick] = useState<number>()
  const [retry, start] = useState(false)
  const [version, refresh] = useState(0)
  const [pack, showPack] = useState(false)
  const [consent, allow] = useState(false)
  const [packError, report] = useState('')
  async function download() {
    if (!info || !consent || busy) return
    wait(true)
    report('')
    try {
      await downloadQa(project, 'scopePack', ticket, false, {
        revision: info.selected.revision,
        token: info.token,
      })
      showPack(false)
    } catch (e) {
      report((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const reload = () => {
    refresh((v) => v + 1)
    pick(undefined)
    set(undefined)
  }
  useEffect(() => {
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined
    async function get() {
      try {
        const value = await qa<ScopeInfo>(project, 'scopeDetail', { id: ticket, revision })
        if (cancelled) return
        set(value)
        fail('')
        if (value.active) timer = setTimeout(get, 1800)
      } catch (e) {
        if (!cancelled) {
          fail((e as Error).message)
          set(undefined)
        }
      }
    }
    void get()
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [project, ticket, revision, version])
  const latest = !!info && info.selected.revision === info.cards.length
  if (retry && info)
    return (
      <QualityWizard
        project={project}
        actor={actor}
        kind={info.selected.config.plan.kind}
        start={{ retry: info }}
        close={() => {
          start(false)
          reload()
        }}
        registered={() => {
          start(false)
          reload()
          changed()
        }}
        done={(key) => {
          start(false)
          changed()
          open(key)
        }}
      />
    )
  return (
    <Overlay
      size="qr-dialog"
      title={
        <>
          <ClipboardCheck size={19} />
          送测退回单
        </>
      }
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          <button className="link" onClick={reload} disabled={busy}>
            <RotateCcw size={14} /> {latest ? '刷新' : '查看最新记录'}
          </button>
          {info && !info.active && access.can('internal') && (
            <button
              className="link"
              disabled={busy}
              onClick={() => {
                allow(false)
                report('')
                showPack(true)
              }}
            >
              内部退回底稿
            </button>
          )}
          <div style={{ flex: 1 }} />
          <button className="secondary" disabled={busy} onClick={close}>
            返回
          </button>
          {latest && info?.verified && info.decision && info.independent && access.can('accept') && (
            <button
              className="primary"
              disabled={busy}
              onClick={(e) => {
                const form = e.currentTarget
                  .closest('dialog')
                  ?.querySelector<HTMLDetailsElement>('details.qr-sign')
                if (form) {
                  form.open = true
                  form.scrollIntoView({ block: 'nearest' })
                  form.querySelector('select')?.focus({ preventScroll: true })
                }
              }}
            >
              去核验
            </button>
          )}
          {info && info.decision && !info.verified && access.can('batch') && (
            <button className="primary" disabled={!latest || busy} onClick={() => start(true)}>
              按原范围重送
            </button>
          )}
        </>
      }
    >
      {info && pack && (
        <Overlay
          title="导出退回核对底稿"
          onClose={() => {
            if (!busy) showPack(false)
          }}
          footer={
            <>
              <button className="secondary" disabled={busy} onClick={() => showPack(false)}>
                取消
              </button>
              <button className="primary" disabled={busy || !consent} onClick={download}>
                {busy ? <Spinner /> : null}下载退回 ZIP
              </button>
            </>
          }
        >
          <div className="qa qa-stack">
            <strong>
              第 {info.selected.revision} 次退回 · {info.selected.config.name}
            </strong>
            <p>
              核对单和行号明细针对所选轮次。工作簿包含项目范围代码、经办人、文件名、历次处理和核验依据。导出时会按原材料重新核实预检记录。
            </p>
            <label className="qa-consent">
              <input type="checkbox" checked={consent} onChange={(e) => allow(e.target.checked)} />
              仅用于已授权的项目内部核实，按项目要求保管
            </label>
            {packError && (
              <div className="form-error" role="alert">
                {packError}
              </div>
            )}
          </div>
        </Overlay>
      )}
      <div className="qa qa-stack qr-work">
        {error ? (
          <div role="alert" className="form-error">
            {error}
          </div>
        ) : !info ? (
          <Spinner />
        ) : (
          <>
            <Evidence
              info={info}
              open={open}
              pick={(v) => {
                if (!busy) {
                  set(undefined)
                  pick(v)
                }
              }}
            />
            {!!info.history.length && (
              <div className="qr-history">
                <strong>核验记录</strong>
                {info.history.map((s) => (
                  <section key={s.id}>
                    <b>
                      {s.decision} · {s.category}
                    </b>
                    <small>
                      {formatTime(s.created)}　{s.actor}　·　{s.basis}
                    </small>
                    <p>{s.note}</p>
                    {s.proof && <small>底稿 SHA-256　{s.proof}</small>}
                  </section>
                ))}
              </div>
            )}
            {latest ? (
              <Resolve
                key={info.token}
                project={project}
                actor={actor}
                info={info}
                saved={(d) => {
                  set(d)
                  changed()
                }}
                busy={busy}
                wait={wait}
              />
            ) : (
              <p>正在查看历史轮次。重送和关单请返回最新记录。</p>
            )}
          </>
        )}
      </div>
    </Overlay>
  )
}
