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
import { SampleCitation, type Quoted } from './CandidateSample'
import './expert-decision.css'

export type Mode =
  | '核对主键'
  | '组合评审'
  | '本场评审'
  | '评审记录'
  | '转入新版'
  | '字段评审'
  | '直取清单'
  | '补访清单'
export type ExpertProps = {
  actor: string
  project: string
  draft: Proposal
  adopted: (id: string) => void
  update: (draft: Proposal) => void
}
type Args = ExpertProps & {
  quote?: Quoted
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
export function keySet(d: Proposal, b: Branch) {
  const cols = d.targets.filter((t) => ['Y', '1', '是'].includes(t.key.toUpperCase()))
  if (cols.length < 2 || cols.length > 8 || cols.length !== b.main.keys.length) return []
  const decisions = d.review.scopes[b.id]?.fields || {}
  const choices = cols.map((t) => {
    const row = b.rows.find((r) => r.id === t.id)!
    const options = row.options.filter(
      (v) => v.route === '主表' && v.column.key === 'Y' && ['直取', '日期转换'].includes(v.rule),
    )
    return { t, options: row.status === '验收分歧' || decisions[t.id] ? [] : options }
  })
  return choices.every((k) => k.options.length) &&
    b.main.keys.every((key) => choices.some((c) => c.options.some((v) => v.column.field === key)))
    ? choices
    : []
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
                {a.assembly?.terms.map((t) => (
                  <small key={t.alias}>
                    {branch.related.find((s) => s.id === t.source)?.system} · {t.alias}　
                    {t.column || '唯一流水'}　{t.op} · {t.direction}　{t.unit} → {t.targetUnit}
                  </small>
                ))}
                {a.assembly?.skipped.map((t) => (
                  <small key={t.alias}>
                    排除 {t.alias} · {t.exclude}
                  </small>
                ))}
                {a.layout?.lanes.map((l) => (
                  <small key={l.alias}>
                    {l.alias} · {l.where || '全量'} · 未命中{l.missing} · 选外{l.extra} ·{' '}
                    {l.identity.join('、')} {l.group}
                  </small>
                ))}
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
  const [linked, link] = useState(false)
  const [verdict, decide] = useState(''),
    [pick, select] = useState('')
  const [where, filter] = useState(scope?.where || ''),
    [all, full] = useState(false)
  const [note, edit] = useState(''),
    [proofText, cite] = useState(''),
    [sure, check] = useState(false)
  const [slot, fill] = useState(''),
    [plan, preview] = useState<Adoption>()
  const compound = mode === '核对主键'
  const keys = compound ? keySet(draft, b) : []
  const [bindings, bind] = useState<Record<string, string>>({})
  const selectedKeys = keys.map(
    ({ t, options }) => options.find((v) => v.id === bindings[t.id])?.column.field,
  )
  const validKeys =
    selectedKeys.length > 1 && !!selectedKeys.every(Boolean) && new Set(selectedKeys).size === keys.length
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
        (!!verdict || batch || (compound && validKeys)) &&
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
          bindings: compound ? bindings : undefined,
          decision: compound
            ? '核对主键'
            : mode === '直取清单'
              ? '批量直取'
              : mode === '补访清单'
                ? '剩余补访'
                : verdict,
          option: pick,
          probe:
            field && linked && verdict === '采纳' && props.quote
              ? { id: props.quote.probe.id, digest: props.quote.probe.digest }
              : undefined,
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
                    {s.assembly && (
                      <p>
                        组合取值 · {s.assembly.sources} 路来源，{s.assembly.fields} 项字段，{s.assembly.terms}{' '}
                        项组成，排除 {s.assembly.excluded} 项 · {s.assembly.duplicates}
                      </p>
                    )}
                    {s.reference && (
                      <details className="prv-note">
                        <summary>
                          组合参考核对　{s.reference.matched} 项一致 · {s.reference.changed} 项调整 ·{' '}
                          {s.reference.pending} 项待核 · {s.reference.uncovered} 项未覆盖
                        </summary>
                        {s.reference.fields.map((c) => (
                          <p key={c.field}>
                            {c.column}　{c.state}　{c.changes.join('、')}
                            {c.disputed && ' · 历史取法有分歧'}
                          </p>
                        ))}
                        <small>所选参考指纹　{s.reference.recipe}</small>
                      </details>
                    )}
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
            {compound ? (
              <>
                <p>
                  目标表按 {keys.length}{' '}
                  列区分一条记录。请逐列核实前导零、日期和粒度，全部对应后可共用一份访谈凭据。
                </p>
                {keys.map(({ t, options }) => (
                  <div className="ed-keyrow" key={t.id}>
                    <div>
                      <b>{t.name || t.field}</b>
                      <small>
                        {t.field} · {t.type}
                      </small>
                    </div>
                    <div>
                      {options.map((o) => (
                        <label key={o.id}>
                          <input
                            aria-label={'主键 ' + t.field + ' 对应 ' + o.column.field}
                            type="checkbox"
                            checked={bindings[t.id] === o.id}
                            onChange={(e) => bind({ ...bindings, [t.id]: e.target.checked ? o.id : '' })}
                          />
                          <span>
                            {o.column.field} · {o.column.name}
                            <small>
                              {o.column.type} · {o.rule} · 字典第 {o.column.line} 行
                            </small>
                            {o.risks.length > 0 && <small className="pa-warn">{o.risks.join(' · ')}</small>}
                          </span>
                        </label>
                      ))}
                    </div>
                  </div>
                ))}
                <small>
                  已核实 {selectedKeys.filter(Boolean).length} / {keys.length}{' '}
                  列。需完整覆盖主表主键，各列只用一次。
                </small>
              </>
            ) : !batch ? (
              <div role="group" aria-label="评审结论" className="ed-decisions">
                {(field ? ['采纳', '补访', '退回'] : ['纳入', '排除', '退回']).map((k) => (
                  <button
                    className={verdict === k ? 'primary' : 'secondary'}
                    aria-pressed={verdict === k}
                    key={k}
                    onClick={() => {
                      link(false)
                      decide(k)
                    }}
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
                    onChange={() => {
                      link(false)
                      select(o.id)
                    }}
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
            {field && props.quote && verdict === '采纳' && (
              <SampleCitation quote={props.quote} option={pick} checked={linked} onChange={link} />
            )}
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
                {b.prior?.recipe && (
                  <small>
                    验收参考主表条件　{b.prior.recipe.lanes[0].where || '全量'} · 请独立核实本项目边界。
                    {b.prior.recipe.lanes[0].where && b.prior.recipe.lanes[0].where !== b.blend?.where && (
                      <button
                        className="link"
                        onClick={() => {
                          filter(b.prior!.recipe!.lanes[0].where)
                          full(false)
                        }}
                      >
                        带入参考条件
                      </button>
                    )}
                  </small>
                )}
                {!!b.blend?.where && b.blend.where !== where && (
                  <button
                    className="link"
                    onClick={() => {
                      filter(b.blend!.where)
                      full(false)
                    }}
                  >
                    采用建议时点　{b.blend.where}
                  </button>
                )}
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
