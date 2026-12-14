import { useEffect, useState } from 'react'
import { Check, ChevronRight } from 'lucide-react'
import { useAccess } from './Access'
import { formatTime } from './domain'
import { Overlay, Spinner } from './common'
import { askInterview } from './interview'
import {
  proof,
  badge,
  routes,
  type Proposal,
  type Adoption,
  type ReviewState,
  type Decision,
  type Branch,
  type Option,
} from './proposals'
import './expert-decision.css'

export type Mode = '本场评审' | '评审记录' | '转入新版' | '字段评审' | '直取清单' | '补访清单'
export type ExpertProps = {
  actor: string
  project: string
  draft: Proposal
  adopted: (id: string) => void
  update: (draft: Proposal) => void
}
type Args = ExpertProps & {
  branch: Branch
  index: number
  mode: Mode
  expert: string
  identify: (actor: string) => void
  close: () => void
  after: () => void
}
type Change = { revision: number; created: number; actor: string; scene: string; actions: Decision[] }
function eligible(v: Option) {
  return (
    v.rule &&
    ['直取', '分转元', '日期转换'].includes(v.rule) &&
    (v.route === '主表' || (v.route === '关联' && v.join.length > 0))
  )
}
export function remaining(d: Proposal, b: Branch, plain = false) {
  const fields = d.review.scopes[b.id]?.fields || {}
  return b.rows.filter(
    (r) =>
      !(r.id in fields) &&
      (!plain ||
        (r.status === '直接候选' &&
          r.total === 1 &&
          r.options[0]?.id === r.proposed &&
          r.options[0].route === '主表' &&
          !r.options[0].risks.length &&
          r.options[0].rule === '直取')),
  )
}
export function Log({ v }: { v: Decision }) {
  return (
    <div className="ed-log">
      <b>
        {v.decision} · {v.actor}
      </b>
      　{formatTime(v.created)}
      <p>{v.note}</p>
      <small>凭据　{v.evidence}</small>
    </div>
  )
}
function Events({ draft, project }: { draft: Proposal; project: string }) {
  const [rows, show] = useState<Change[]>([]),
    [busy, wait] = useState(false),
    [error, fail] = useState('')
  async function more() {
    wait(true)
    fail('')
    try {
      const v = await askInterview<{ events: Change[] }>(project, 'agentHistory', {
        ...proof(draft),
        after: rows.length,
      })
      show([...rows, ...v.events])
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  useEffect(() => {
    void more()
  }, [])
  return (
    <>
      <p>按提交顺序保留评审原文。场景范围变动会使该场原有字段结论失效。</p>
      {draft.review.applied && (
        <div className="ed-log">
          {draft.review.applied.actor} 已转入 V{draft.review.applied.version}，保留{' '}
          {draft.review.applied.follow} 项补访。
          {draft.review.applied.scenes.map((v) => (
            <p key={v.id}>
              {v.id}　{v.system} / {v.table}
            </p>
          ))}
        </div>
      )}
      {rows.map((v) => (
        <article className="ed-event" key={v.revision}>
          <strong>
            第 {v.revision} 次　{draft.branches.find((b) => b.id === v.scene)?.main.system}　{v.actor}
          </strong>
          <small>{formatTime(v.created)}</small>
          {v.actions.map((a) => {
            const branch = draft.branches.find((b) => b.id === v.scene)!
            const opt = branch.rows.find((r) => r.id === a.field)?.options.find((o) => o.id === a.option)
            return (
              <div key={a.field}>
                {a.field ? draft.targets.find((t) => t.id === a.field)?.field : '场景'}　{a.decision}　
                {a.where}
                {opt && opt.table + '.' + opt.column.field + ' · ' + opt.rule}
              </div>
            )
          })}
          <p>{v.actions[0].note}</p>
          <small>依据　{v.actions[0].evidence}</small>
        </article>
      ))}
      {error && <p role="alert">{error}</p>}
      {rows.length < draft.review.revision && (
        <button className="secondary" disabled={busy} onClick={more}>
          {busy ? <Spinner /> : '继续读取记录'}
        </button>
      )}
      {!busy && !error && !rows.length && <p>尚未提交专家意见。</p>}
    </>
  )
}

export default function ExpertDecision(props: Args) {
  const { draft, project, branch: b, index, mode, close, expert, identify } = props
  const { team, name } = useAccess()
  const state = draft.review,
    scope = state.scopes[b.id]
  const field = mode === '字段评审',
    scene = mode === '本场评审',
    apply = mode === '转入新版',
    history = mode === '评审记录'
  const target = draft.targets[index],
    row = b.rows[index]
  const current = field ? scope?.fields[row.id] : scene ? scope : undefined
  const [busy, wait] = useState(false),
    [error, fail] = useState('')
  const [verdict, decide] = useState(''),
    [pick, select] = useState('')
  const [where, filter] = useState(scope?.where || ''),
    [all, full] = useState(false)
  const [note, edit] = useState(''),
    [proofText, cite] = useState(''),
    [sure, check] = useState(false)
  const [slot, fill] = useState(''),
    [plan, preview] = useState<Adoption>()
  const batch = mode === '直取清单' || mode === '补访清单'
  const items = batch ? remaining(draft, b, mode === '直取清单') : []
  const vacant = draft.existing.filter((s) => !s.filled && !s.where)
  const first = draft.branches.find((k) => state.scopes[k.id]?.decision === '纳入')
  const reset = scene && !!Object.keys(scope?.fields || {}).length
  const args = { ...proof(draft), revision: state.revision, actor: props.actor }
  useEffect(() => {
    if (!apply) return
    let active = true
    preview(undefined)
    fail('')
    wait(true)
    check(false)
    askInterview<Adoption>(project, 'agentPreview', { ...args, slot })
      .then((v) => {
        if (active) preview(v)
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
      .finally(() => {
        if (active) wait(false)
      })
    return () => {
      active = false
    }
  }, [slot])
  const allow =
    !busy &&
    !!note.trim() &&
    (apply
      ? !!plan && sure
      : (team || !!expert.trim()) &&
        !!proofText.trim() &&
        (!!verdict || batch) &&
        ((!reset && !batch) || sure) &&
        (verdict !== '纳入' || !!where.trim() || all) &&
        (verdict !== '采纳' || !!pick))
  async function submit() {
    if (!allow) return
    fail('')
    wait(true)
    try {
      if (apply && plan) {
        const result = await askInterview<Adoption>(project, 'agentApply', {
          ...args,
          slot,
          token: plan.token,
          reason: note,
          confirm: sure,
        })
        props.adopted(result.scenes[0].id)
      } else {
        const review = await askInterview<ReviewState>(project, 'agentReview', {
          ...args,
          expert,
          scene: b.id,
          field: field ? target.id : '',
          decision: mode === '直取清单' ? '批量直取' : mode === '补访清单' ? '剩余补访' : verdict,
          option: pick,
          note,
          evidence: proofText,
          where,
          allRows: all,
          fields: items.map((v) => v.id),
          reset: reset && sure,
        })
        props.update({ ...draft, review })
      }
      props.after()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <Overlay
      size="ed-panel"
      title={mode}
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        !history && (
          <>
            {error && (
              <span role="alert" className="ed-error">
                {error}
              </span>
            )}
            <button className="secondary" onClick={close} disabled={busy}>
              取消
            </button>
            <button className="primary" onClick={submit} disabled={!allow}>
              {busy ? <Spinner /> : <Check size={16} />}
              {apply ? '生成 V' + (draft.base + 1) : '保存评审'}
            </button>
          </>
        )
      }
    >
      <div className="ed-form">
        {history ? (
          <Events {...{ draft, project }} />
        ) : apply ? (
          <>
            <b>
              {draft.pins.table}　V{draft.base} <ChevronRight size={13} /> V{draft.base + 1}
            </b>
            <p>仅写入评审时指定的列和规则。未解决的字段留空，逐项创建访谈问题并阻止对应场景联调。</p>
            {!!vacant.length && first && (
              <label>
                第一路 {first.main.system} 的写入位置
                <select aria-label="场景写入位置" value={slot} onChange={(e) => fill(e.target.value)}>
                  <option value="">新增场景，保留现有场景</option>
                  {vacant.map((s) => (
                    <option key={s.id} value={s.id}>
                      填入空场景 {s.id} · {s.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {plan && (
              <>
                <div className="ed-log">
                  保留原场景 {plan.preserved} 个，登记源字段 {plan.columns} 个，采纳 {plan.accepted} 项，补访{' '}
                  {plan.follow} 项。
                </div>
                {plan.scenes.map((s) => (
                  <div className="ed-event" key={s.id}>
                    <strong>
                      {s.system} / {s.table}　{s.filled ? '填入' : '新增'} {s.id}
                    </strong>
                    <p>
                      {s.where || '已确认全量'}　采纳 {s.accepted}　补访 {s.follow}
                    </p>
                    <small>
                      {s.ready ? '通过场景设计检查，仍须联调' : '待补访，暂停联调'}　{s.warnings} 项提醒
                    </small>
                  </div>
                ))}
                {plan.preserved > 0 && (
                  <p className="pa-warn">
                    新旧场景可能有业务重叠。合并送测前请核对完整范围、主键重复和遗漏。
                  </p>
                )}
              </>
            )}
          </>
        ) : (
          <>
            <b>
              {badge(b.main)}
              {field && '　/ ' + target.field + ' ' + target.name}
            </b>
            {current && <Log v={current} />}
            {scene && (
              <>
                <p>
                  主键　{b.main.keys.join(' + ') || '尚未声明'}　{b.risks.join('、')}
                </p>
                <small>纳入后按本场范围逐字段评审。排除的场景不转入新版。退回会拦住整版，需重新确认。</small>
              </>
            )}
            {field && <p>{row.ask}</p>}
            {!batch ? (
              <div role="group" aria-label="评审结论" className="ed-decisions">
                {(field ? ['采纳', '补访', '退回'] : ['纳入', '排除', '退回']).map((k) => (
                  <button
                    className={verdict === k ? 'primary' : 'secondary'}
                    aria-pressed={verdict === k}
                    key={k}
                    onClick={() => decide(k)}
                    disabled={k === '采纳' && !row.options.some(eligible)}
                  >
                    {k}
                  </button>
                ))}
              </div>
            ) : (
              <>
                <p>
                  {mode === '直取清单'
                    ? '仅包含无风险提示、单一主表候选且非主键的直取列。'
                    : '以下未评字段将留空并逐项生成待确认问题，当前筛选不缩小此范围。'}
                </p>
                <div className="ed-list">
                  {items.map((r) => (
                    <div key={r.id}>
                      {draft.targets.find((t) => t.id === r.id)?.field}　{r.status}　
                      {mode === '直取清单' && r.options[0].column.field}
                    </div>
                  ))}
                </div>
              </>
            )}
            {field &&
              verdict === '采纳' &&
              row.options.map((o, i) => (
                <label className="ed-option" key={o.id}>
                  <input
                    type="radio"
                    disabled={!eligible(o)}
                    name="candidate"
                    value={o.id}
                    checked={pick === o.id}
                    onChange={() => select(o.id)}
                  />
                  <span>
                    候选 {i + 1}　{o.system} / {o.table}.{o.column.field}
                    <small>
                      {o.column.name}　{o.column.type}　{o.rule}　{o.route === '关联' && routes(o.join)}
                    </small>
                    <small>
                      {o.risks.join('、')}
                      {!eligible(o) && '　需补充设计'}
                    </small>
                  </span>
                </label>
              ))}
            {verdict === '纳入' && (
              <>
                <label>
                  主表过滤条件
                  <input
                    aria-label="主表过滤条件"
                    value={where}
                    onChange={(e) => {
                      filter(e.target.value)
                      full(false)
                    }}
                    placeholder="如 as_of = :date"
                    maxLength={1200}
                  />
                </label>
                {!where.trim() && (
                  <label className="ed-tick">
                    <input type="checkbox" checked={all} onChange={(e) => full(e.target.checked)} />
                    已核实整份输入均属于本场景
                  </label>
                )}
              </>
            )}
            {team ? (
              <small>评审专家　{name}</small>
            ) : (
              <>
                <label>
                  评审专家
                  <input
                    value={expert}
                    onChange={(e) => identify(e.target.value)}
                    maxLength={40}
                    placeholder="请由分析人之外的专家署名"
                  />
                </label>
                <small>本机署名未经身份认证。团队模式使用登录身份。</small>
              </>
            )}
          </>
        )}
        {!history && (
          <>
            <label>
              {apply ? '转版说明' : '口径与评审依据'}
              <input
                aria-label={apply ? '转版说明' : '口径与评审依据'}
                value={note}
                onChange={(e) => edit(e.target.value)}
                maxLength={apply ? 100 : 400}
                placeholder={apply ? '本次纳入范围及待办' : '说明适用范围、反例或需核实事项'}
              />
            </label>
            {!apply && (
              <label>
                凭据位置
                <input
                  value={proofText}
                  onChange={(e) => cite(e.target.value)}
                  maxLength={200}
                  placeholder="访谈编号、文档页码或验算记录"
                />
              </label>
            )}
            {(apply || reset || batch) && (
              <label className="ed-tick">
                <input type="checkbox" checked={sure} onChange={(e) => check(e.target.checked)} />
                {apply
                  ? '已核实保留范围、场景条件和补访项，生成独立新版'
                  : reset
                    ? '重置本场字段评审，原意见留在评审记录'
                    : '已逐项核对以上 ' + items.length + ' 个字段并确认处理'}
              </label>
            )}
          </>
        )}
      </div>
    </Overlay>
  )
}
