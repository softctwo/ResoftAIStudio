import BlendCheck, { type CheckedBlend } from './BlendCheck'
import { FlaskConical } from 'lucide-react'
import { useState } from 'react'
import { ArrowRight, Check, ChevronLeft, GitMerge, CircleAlert } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { askInterview } from './interview'
import type { ExpertProps } from './ExpertDecision'
import {
  proof,
  label,
  routes,
  type BlendHint,
  type ScopeDecision,
  type BlendPolicies,
  type BlendTerms,
  type Branch,
  type ReviewState,
} from './proposals'
import './blend-review.css'
import { RecipeView } from './RecipeView'

type Props = ExpertProps & {
  model: boolean
  branch: Branch
  expert: string
  identify: (actor: string) => void
  after: () => void
  close: () => void
  initial?: string
}
type Topic = BlendHint['topics'][number]
type Selection = { option: string; direction: string; unit: string; skip: boolean; exclude: string }
type Plan = { enabled: boolean; unit: string; picks: Record<string, Selection> }
const amounts = ['分', '元', '千元', '万元', '亿元']
const describe = (s: Selection) => (s.direction === '加' ? '+' : s.direction === '减' ? '−' : '±')
function initialPlan(t: Topic, scope?: ScopeDecision, from?: BlendTerms): Plan {
  const prev = from || scope?.fields[t.id]?.assembly
  const picks = Object.fromEntries(
    t.routes.map((r) => {
      const existing = prev?.terms.find((v) => v.source === r.id)
      const skipped = prev?.skipped.find((v) => v.source === r.id)
      const only = r.choices.length === 1 && r.choices[0].valid ? r.choices[0] : null
      const counting = t.op === '计数'
      return [
        r.id,
        {
          option: existing?.option || only?.id || '',
          unit: existing?.unit || (counting ? '笔' : only?.unit || ''),
          direction: existing?.direction || '',
          skip: !!skipped,
          exclude: skipped?.exclude || '',
        },
      ]
    }),
  )
  return {
    picks,
    unit: prev?.terms[0].targetUnit || t.unit,
    enabled: !!prev || (!scope?.fields[t.id] && !t.blocked.length),
  }
}

function choose(
  name: string,
  value: string,
  set: (v: string) => void,
  list: string[],
  placeholder = '请选择',
) {
  return (
    <select aria-label={name} value={value} onChange={(e) => set(e.target.value)}>
      <option value="">{placeholder}</option>
      {list.map((v) => (
        <option key={v}>{v}</option>
      ))}
    </select>
  )
}
export default function BlendReview({
  draft,
  actor,
  model,
  project,
  expert,
  branch,
  identify,
  initial,
  after,
  close,
  update,
}: Props) {
  const { team, name, can } = useAccess()
  const state = draft.review,
    scope = state.scopes[branch.id],
    hint = branch.blend!
  const { topics, lanes } = hint
  const title = (id: string) => label(draft.targets.find((t) => t.id === id)!)
  const source = (id: string) => branch.related.find((k) => k.id === id)!
  const lane = (id: string) => lanes.find((l) => l.id === id)!
  const [step, page] = useState(0),
    [index, focus] = useState(
      Math.max(
        0,
        topics.findIndex((t) => t.id === initial),
      ),
    )
  const [plans, savePlans] = useState<Record<string, Plan>>(() =>
    Object.fromEntries(topics.map((t) => [t.id, initialPlan(t, scope)])),
  )
  const [configs, saveConfigs] = useState<Record<string, BlendPolicies>>(() =>
    Object.fromEntries(
      lanes.map((l) => {
        const r = scope?.layout?.lanes.find((s) => s.source === l.id)
        return [
          l.id,
          {
            where: r?.where ?? l.where,
            missing: r?.missing || '',
            extra: r?.extra || '',
            allRows: r?.where === '',
          },
        ]
      }),
    ),
  )
  const [dup, saveDup] = useState(scope?.layout?.duplicates || ''),
    [evidence, cite] = useState(''),
    [note, write] = useState('')
  const [confirmed, check] = useState(false),
    [replace, reset] = useState(false)
  const [busy, wait] = useState(false),
    [error, fail] = useState('')
  const [probe, open] = useState(false),
    [quote, attach] = useState<CheckedBlend>(),
    [linked, link] = useState(false)
  function detach() {
    attach(undefined)
    link(false)
    check(false)
  }
  function plan(v: Record<string, Plan>) {
    detach()
    savePlans(v)
  }
  function setConfigs(v: Record<string, BlendPolicies>) {
    detach()
    saveConfigs(v)
  }
  function decide(v: string) {
    detach()
    saveDup(v)
  }
  function useResult(value: CheckedBlend) {
    const choice = value.selection
    const next = Object.fromEntries(
      topics.map((t) => {
        const pick = choice.fields[t.id]
        const p = initialPlan(t, scope, pick)
        return [t.id, { ...p, enabled: !!pick }]
      }),
    )
    const settings = { ...configs }
    for (const s of choice.lanes)
      settings[s.source] = { where: s.where, missing: s.missing, extra: s.extra, allRows: s.where === '' }
    saveConfigs(settings)
    saveDup(choice.duplicates)
    savePlans(next)
    attach(value)
    link(false)
    reset(false)
    adopt(false)
    write('')
    cite('')
    focus(
      Math.max(
        0,
        topics.findIndex((t) => next[t.id].enabled),
      ),
    )
    goto(0)
    open(false)
  }
  const topic = topics[index],
    cur = plans[topic.id]
  const chosen = topics.filter((t) => plans[t.id].enabled)
  const overwrites = chosen.filter((t) => scope?.fields[t.id])
  const attrs = branch.rows.flatMap((r) => {
    const v = scope?.fields[r.id]
    const pick = r.options.find((c) => c.id === v?.option)
    return pick?.route === '关联' && !chosen.some((t) => t.id === r.id) ? [pick.source] : []
  })
  const active = lanes.filter(
    (l) =>
      attrs.includes(l.id) || chosen.some((t) => plans[t.id].picks[l.id] && !plans[t.id].picks[l.id].skip),
  )
  const detail = active.filter((l) => l.role === '明细')
  const duplicates = detail.length === 1 ? '单路' : dup === '单路' ? '' : dup
  const revise = (changes: Partial<Plan>) => plan({ ...plans, [topic.id]: { ...cur, ...changes } })
  const adjust = (id: string, change: Partial<Selection>) =>
    revise({ picks: { ...cur.picks, [id]: { ...cur.picks[id], ...change } } })
  const policy = (id: string, changes: Partial<BlendPolicies>) =>
    setConfigs({ ...configs, [id]: { ...configs[id], ...changes } })
  const included = (t: Topic) => t.routes.filter((r) => !plans[t.id].picks[r.id].skip)
  const trouble = (t: Topic) => {
    if (!plans[t.id].enabled) return ''
    if (t.blocked.length) return t.blocked[0]
    if (!included(t).length || included(t).length > 16) return '需选择 1 至 16 路'
    if (!plans[t.id].unit) return '请选择目标单位'
    for (const r of t.routes) {
      const p = plans[t.id].picks[r.id],
        l = lane(r.id)
      if (p.skip) {
        if (!p.exclude.trim()) return l.alias + ' 缺少排除依据'
        continue
      }
      if (l.blocked.length) return l.alias + ' ' + l.blocked[0]
      if (t.op !== '计数' && !p.option) return l.alias + ' 需选金额列'
      if (!p.unit || !p.direction) return l.alias + ' 需核对单位和方向'
    }
    return ''
  }
  const count = chosen.reduce((sum, t) => sum + included(t).length, 0)
  const fieldError = chosen.find((t) => trouble(t))
  const missing = active.find((l) => {
    const c = configs[l.id]
    return !c.missing || !c.extra || (!c.where.trim() && !c.allRows)
  })
  const pending = hint.keys.filter((fid) => scope?.fields[fid]?.decision !== '采纳')
  const issue = !chosen.length
    ? '请至少选择一个目标字段'
    : fieldError
      ? title(fieldError.id) + ' · ' + trouble(fieldError)
      : count > 256
        ? '单场最多 256 项组成'
        : active.length > 23
          ? '非主表来源最多选择 23 路'
          : ''
  const policyError = missing
    ? source(missing.id).system + ' 的来源策略尚未确认'
    : !duplicates
      ? '请确认跨系统编号范围'
      : ''
  const blocked =
    !draft.current || state.applied
      ? '原稿仅供查阅'
      : !can('accept')
        ? '本账号可查看建议，采纳需专家权限'
        : scope?.decision !== '纳入'
          ? '请先评审本场范围并纳入'
          : pending.length
            ? '请先核定主键　' + pending.map(title).join('、')
            : ''
  const allow =
    !blocked &&
    !issue &&
    !policyError &&
    confirmed &&
    (team || expert.trim()) &&
    note.trim() &&
    evidence.trim() &&
    (!overwrites.length || replace)
  function goto(n: number) {
    page(n)
    check(false)
    fail('')
  }
  function assembly() {
    const fields = Object.fromEntries(
      chosen.map((t) => {
        const plan = plans[t.id]
        return [
          t.id,
          {
            unit: plan.unit,
            picks: Object.fromEntries(
              t.routes.map((r) => {
                const { exclude, skip, ...pick } = plan.picks[r.id]
                return [r.id, skip ? { exclude } : pick]
              }),
            ),
          },
        ]
      }),
    )
    return { duplicates, fields, lanes: Object.fromEntries(active.map((l) => [l.id, configs[l.id]])) }
  }
  async function submit() {
    if (!allow || busy) return
    wait(true)
    fail('')
    try {
      const review = await askInterview<ReviewState>(project, 'agentReview', {
        ...proof(draft),
        revision: state.revision,
        scene: branch.id,
        expert,
        decision: '组合采纳',
        note,
        evidence,
        assembly: { confirm: confirmed, replace, ...assembly() },
        assemblyCheck: quote && linked ? { id: quote.id, digest: quote.digest } : undefined,
      })
      update({ ...draft, review })
      after()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const template = branch.prior?.recipe
  const [used, adopt] = useState(false)
  function applyTemplate() {
    if (!template || used || scope?.layout || !draft.current || state.applied) return
    const next = structuredClone(plans)
    const settings = structuredClone(configs)
    for (const target of template.fields) {
      const row = next[target.field]
      if (!row || scope?.fields[target.field]) continue
      row.enabled = true
      row.unit = target.unit
      for (const [id, c] of Object.entries(target.picks)) {
        row.picks[id] = { option: c.option, direction: c.direction, unit: c.unit, skip: false, exclude: '' }
      }
    }
    for (const lane of template.lanes) {
      if (lane.role === '主表') continue
      settings[lane.id] = {
        where: lane.where,
        missing: lane.missing === '按零' ? '' : lane.missing,
        extra: lane.extra,
        allRows: false,
      }
    }
    if (!template.fields.some((v) => v.pending.length)) decide(template.duplicates)
    plan(next)
    setConfigs(settings)
    check(false)
    fail('')
    adopt(true)
  }
  const status = step === 0 ? issue : step === 1 ? policyError : blocked || issue || policyError
  const reason =
    !draft.current || state.applied
      ? '原稿仅供查阅'
      : scope?.decision !== '纳入'
        ? '请先核实本场范围'
        : pending.length
          ? '请先核实目标主键'
          : issue || policyError
  return (
    <>
      <Overlay
        title={
          <>
            <GitMerge size={18} />
            组合评审 · {draft.pins.label || draft.pins.table}
          </>
        }
        size="mbr-dialog"
        onClose={() => {
          if (!busy) close()
        }}
        footer={
          <>
            <span role={error ? 'alert' : undefined} className={status || error ? 'mbr-alert' : ''}>
              {error ||
                status ||
                chosen.length + ' 个字段 · ' + count + ' 项组成 · ' + (1 + active.length) + ' 路来源'}
            </span>
            <button className="secondary" disabled={busy} onClick={() => open(true)}>
              <FlaskConical size={15} />
              组合核验
            </button>
            {step === 0 ? (
              <button className="secondary" onClick={close}>
                返回初稿
              </button>
            ) : (
              <button className="secondary" disabled={busy} onClick={() => goto(step - 1)}>
                <ChevronLeft size={16} />
                上一步
              </button>
            )}
            {step < 2 ? (
              <button className="primary" disabled={!!status} onClick={() => goto(step + 1)}>
                {step === 0 ? '核对来源' : '复核提交'}
                <ArrowRight size={15} />
              </button>
            ) : (
              <button className="primary" disabled={!allow || busy} onClick={submit}>
                {busy ? <Spinner /> : <Check size={16} />}保存组合评审
              </button>
            )}
          </>
        }
      >
        <div key={step} className="mbr-view">
          <div className="mbr-steps">
            {['字段取法', '来源约束', '评审结论'].map((s, i) => (
              <button
                className={step === i ? 'here' : ''}
                key={s}
                disabled={busy || i > step}
                onClick={() => goto(i)}
              >
                0{i + 1}　{s}
              </button>
            ))}
            <small>
              {branch.main.system} / {branch.main.table}　{scope?.where || '请核实主表范围'}
            </small>
          </div>
          {template && (
            <div className="prv-note">
              <div className="pt-actions">
                <b>
                  {branch.prior?.product} · {template.count} 个项目采用相同组合
                </b>
                {!step && !used && !scope?.layout && draft.current && !state.applied && (
                  <button className="secondary" onClick={applyTemplate}>
                    预填验收组合
                  </button>
                )}
                {used && <span>已填入未评审字段 · 仍需核实</span>}
              </div>
              <small>缺行按零、整表取数及额外来源均需本项目自行确认。预填不会保存或替代已评审项。</small>
              {scope?.decision === '纳入' && scope.where !== template.lanes[0].where && (
                <strong className="mbr-alert">本项目主表条件与参考不一致，请核实差别。</strong>
              )}
              <details>
                <summary>查看各路取法和缺失策略</summary>
                <RecipeView value={template} disputed={branch.prior?.disputed} />
              </details>
            </div>
          )}
          {quote && (
            <div className="bck-citation">
              <b>
                已带入核验方案 {quote.id.slice(0, 12)} · {quote.config.day} · {quote.result.paired} 组 ·{' '}
                {quote.actor}
              </b>
              <small>仍需逐路复核。修改字段取法或来源约束将取消关联。</small>
              {step === 2 && (
                <label className="mbr-check">
                  <input type="checkbox" checked={linked} onChange={(e) => link(e.target.checked)} />
                  引用本次独立核验及分路依据
                </label>
              )}
            </div>
          )}
          {blocked && (
            <div className="mbr-alert">
              <CircleAlert size={15} />
              {blocked}。{step === 0 && '可先浏览建议。'}
            </div>
          )}
          {draft.helpers > draft.usedHelpers && (
            <div className="mbr-alert">
              本次仅分析 {draft.usedHelpers} / {draft.helpers} 张辅助表，请在评审前另行核实其余来源。
            </div>
          )}

          {step === 0 && (
            <div className="mbr-grid">
              <nav aria-label="组合目标">
                {topics.map((t, i) => (
                  <button className={i === index ? 'here' : ''} key={t.id} onClick={() => focus(i)}>
                    <strong>{title(t.id)}</strong>
                    <small>
                      {t.op} · {included(t).length} 路 ·{' '}
                      {!plans[t.id].enabled ? '本次跳过' : trouble(t) ? '待核实' : '已选择'}
                    </small>
                  </button>
                ))}
              </nav>
              <section>
                <div className="mbr-line">
                  <label className="mbr-check">
                    <input
                      type="checkbox"
                      aria-label="本轮评审该字段"
                      checked={cur.enabled}
                      disabled={!!scope?.fields[topic.id]?.assembly}
                      onChange={(e) => revise({ enabled: e.target.checked })}
                    />
                    <strong>{title(topic.id)}</strong>
                  </label>
                  {topic.unit ? (
                    <span>目标单位　{topic.unit}</span>
                  ) : (
                    choose('目标单位', cur.unit, (v) => revise({ unit: v }), amounts, '选择目标单位')
                  )}
                  <button
                    className="link"
                    disabled={!cur.enabled}
                    onClick={() =>
                      revise({
                        picks: Object.fromEntries(
                          Object.entries(cur.picks).map(([k, p]) => [
                            k,
                            { ...p, direction: p.skip ? p.direction : '加' },
                          ]),
                        ),
                      })
                    }
                  >
                    所选各路均加总
                  </button>
                </div>
                <div className="mbr-formula">
                  <span>{draft.targets.find((v) => v.id === topic.id)?.field} =</span>
                  {included(topic).map((r) => {
                    const p = cur.picks[r.id],
                      col = r.choices.find((v) => v.id === p.option)?.column.field
                    return (
                      <b key={r.id}>
                        {describe(p)} {topic.op === '计数' ? 'COUNT' : 'SUM'}({lane(r.id).alias}
                        {topic.op === '计数' ? '' : '.' + (col || '待选')})
                        {p.unit && p.unit !== cur.unit ? ' · ' + p.unit + ' → ' + (cur.unit || '待定') : ''}
                      </b>
                    )
                  })}
                </div>
                <p>
                  {topic.op === '计数'
                    ? '按各路声明的唯一流水行计数。先确认一行代表一笔，避免将分期计划或镜像重复计入。'
                    : '每路先按主表粒度独立汇总，再统一单位。请核对币种、冲销及金额方向。'}
                </p>
                {!!topic.blocked.length && <p className="mbr-alert">{topic.blocked.join(' · ')}</p>}
                {topic.routes.map((r) => {
                  const s = source(r.id),
                    l = lane(r.id),
                    p = cur.picks[r.id],
                    opt = r.choices.find((v) => v.id === p.option)
                  return (
                    <article key={r.id} className={'mbr-pick ' + (p.skip ? 'off' : '')}>
                      <div>
                        <b>
                          {l.alias}　{s.system}
                        </b>
                        <small>
                          {s.table} · V{s.version}
                        </small>
                      </div>
                      {p.skip ? (
                        <input
                          aria-label={l.alias + ' 排除依据'}
                          placeholder="说明本字段排除该路的依据"
                          value={p.exclude}
                          maxLength={180}
                          onChange={(e) => adjust(r.id, { exclude: e.target.value })}
                        />
                      ) : (
                        <div className="mbr-select">
                          <div>
                            {topic.op === '计数' ? (
                              <>
                                <b>按唯一流水计数</b>
                                <small>{l.identity.map((v) => v.field).join(' · ') || '缺少主键'}</small>
                              </>
                            ) : (
                              <>
                                {r.choices.length === 1 ? (
                                  <b>{r.choices[0].column.field}</b>
                                ) : (
                                  <select
                                    aria-label={l.alias + ' 金额列'}
                                    value={p.option}
                                    onChange={(e) => {
                                      const choice = r.choices.find((v) => v.id === e.target.value)
                                      adjust(r.id, { option: e.target.value, unit: choice?.unit || '' })
                                    }}
                                  >
                                    <option value="">选择金额列</option>
                                    {r.choices.map((v) => (
                                      <option key={v.id} value={v.id} disabled={!v.valid}>
                                        {v.column.field} · {v.column.name}
                                      </option>
                                    ))}
                                  </select>
                                )}
                                {opt?.risks.some((v) => /同名异义|类型不同|码表/.test(v)) && (
                                  <small className="mbr-alert">
                                    {opt.risks.filter((v) => /同名异义|类型不同|码表/.test(v)).join(' · ')}
                                  </small>
                                )}
                                {opt ? (
                                  <small>
                                    {opt.column.name} · {opt.column.type} · 字典第 {opt.column.line} 行
                                  </small>
                                ) : (
                                  <small className="mbr-alert">
                                    {r.choices.length === 1 ? '单位或列类型不支持' : '同路多列，请核实定义'}
                                  </small>
                                )}
                              </>
                            )}
                          </div>
                          {!opt?.unit && topic.op !== '计数' ? (
                            choose(
                              l.alias + ' 来源单位',
                              p.unit,
                              (v) => adjust(r.id, { unit: v }),
                              amounts,
                              '来源单位',
                            )
                          ) : (
                            <b>
                              {p.unit} → {cur.unit || '待核'}
                            </b>
                          )}
                          {choose(
                            l.alias + ' 方向',
                            p.direction,
                            (v) => adjust(r.id, { direction: v }),
                            ['加', '减'],
                            '方向',
                          )}
                        </div>
                      )}
                      <label className="mbr-check">
                        <input
                          type="checkbox"
                          aria-label={'排除 ' + s.system}
                          checked={p.skip}
                          onChange={(e) => adjust(r.id, { skip: e.target.checked })}
                        />
                        排除
                      </label>
                      {!!l.blocked.length && <small className="mbr-alert">{l.blocked.join(' · ')}</small>}
                    </article>
                  )
                })}
                {!cur.enabled && (
                  <small>本次不变更该项。已采纳的组合字段需要一同复核，若要取消请先在初稿中转为补访。</small>
                )}
              </section>
            </div>
          )}
          {step === 1 && (
            <>
              <div className="mbr-line">
                <b>逐路核对唯一键和日期过滤</b>
                {detail.length > 1 &&
                  choose('跨系统编号范围', duplicates, decide, ['全局唯一', '独立编号'], '跨系统编号范围')}
              </div>
              <p>
                {duplicates === '全局唯一'
                  ? '相同业务键跨系统重复时拦截。请确认各路编号语义、顺序与类型一致。'
                  : duplicates === '独立编号'
                    ? '仅在各路内部查重。请记录系统间互斥依据，防止镜像重复计入。'
                    : '全局唯一会跨路查重。各系统独立编号时，请先确认业务范围互斥。'}{' '}
                按零仅适用于没有明细，金额为空仍会拦截。
              </p>
              {active.map((l) => {
                const cfg = configs[l.id],
                  s = source(l.id),
                  d = l.role === '明细'
                return (
                  <article className="mbr-lane" key={l.id}>
                    <div>
                      <b>
                        {l.alias}　{s.system}　{s.table} · {l.role}
                      </b>
                      <small>
                        {d ? '分组' : '关联'}　{routes(s.join)}
                      </small>
                      {!!l.dimensions?.currency?.length && (
                        <small className="mbr-alert">限定单一币种　{l.dimensions.currency.join(' · ')}</small>
                      )}
                      {!!l.dimensions?.period?.length && (
                        <small className="mbr-alert">需限定本期　{l.dimensions.period.join(' · ')}</small>
                      )}
                      {d && (
                        <small title={l.identity.map((v) => v.name + ' ' + v.type).join(' / ')}>
                          防重　{l.identity.map((v) => v.field).join(' · ')}
                        </small>
                      )}
                    </div>
                    <div className="mbr-policy">
                      <label>
                        过滤条件
                        <input
                          aria-label={l.alias + ' 过滤条件'}
                          value={cfg.where}
                          placeholder="核实来源范围"
                          maxLength={1200}
                          onChange={(e) => policy(l.id, { where: e.target.value, allRows: false })}
                        />
                      </label>
                      <label>
                        未命中
                        {choose(
                          l.alias + ' 未命中',
                          cfg.missing,
                          (v) => policy(l.id, { missing: v }),
                          d ? ['拒绝', '留空', '按零'] : ['拒绝', '留空'],
                        )}
                      </label>
                      <label>
                        选外记录
                        {choose(l.alias + ' 选外记录', cfg.extra, (v) => policy(l.id, { extra: v }), [
                          '拒绝',
                          '登记',
                        ])}
                      </label>
                      {!cfg.where.trim() && (
                        <label className="mbr-check">
                          <input
                            type="checkbox"
                            checked={!!cfg.allRows}
                            onChange={(e) => policy(l.id, { allRows: e.target.checked })}
                          />
                          确认该路全量参与
                        </label>
                      )}
                    </div>
                  </article>
                )
              })}
              {detail.length > 1 && (
                <button
                  className="link"
                  disabled={!configs[detail[0].id].missing || !configs[detail[0].id].extra}
                  onClick={() => {
                    const { missing, extra } = configs[detail[0].id]
                    setConfigs({
                      ...configs,
                      ...Object.fromEntries(detail.map((l) => [l.id, { ...configs[l.id], missing, extra }])),
                    })
                  }}
                >
                  把 {detail[0].alias} 的未命中和选外处理应用到其余明细
                </button>
              )}
            </>
          )}

          {step === 2 && (
            <>
              <div className="mbr-summary">
                <b>
                  {duplicates}　·　{active.length} 路非主表来源
                </b>
                {chosen.map((t) => (
                  <div key={t.id}>
                    <b>
                      {title(t.id)} · {t.op}（{plans[t.id].unit}）
                    </b>
                    <div>
                      {t.routes.map((r) => {
                        const p = plans[t.id].picks[r.id]
                        return (
                          <span key={r.id}>
                            {source(r.id).system}　
                            {p.skip
                              ? '排除 · ' + p.exclude
                              : describe(p) +
                                ' ' +
                                (r.choices.find((v) => v.id === p.option)?.column.field || '唯一流水') +
                                '（' +
                                p.unit +
                                '）'}
                          </span>
                        )
                      })}
                    </div>
                  </div>
                ))}
              </div>
              <div className="mbr-meta">
                <label>
                  评审专家
                  <input
                    aria-label="组合评审专家"
                    disabled={team}
                    value={team ? name : expert}
                    placeholder="由分析人之外的专家评审"
                    onChange={(e) => identify(e.target.value)}
                    maxLength={40}
                  />
                </label>
                <label>
                  凭据位置
                  <input
                    aria-label="组合评审凭据"
                    placeholder="访谈编号、范围确认单或签字页"
                    value={evidence}
                    onChange={(e) => cite(e.target.value)}
                    maxLength={200}
                  />
                </label>
              </div>
              <label>
                口径与核实依据
                <input
                  aria-label="组合评审意见"
                  value={note}
                  onChange={(e) => write(e.target.value)}
                  maxLength={400}
                  placeholder="说明时点、币种、单位、流水编号范围、缺失及选外处理的依据"
                />
              </label>
              {!!overwrites.length && (
                <label className="mbr-check">
                  <input type="checkbox" checked={replace} onChange={(e) => reset(e.target.checked)} />
                  已复核并替换 {overwrites.length} 项原评审结论，历史意见保留
                </label>
              )}
              <label className="mbr-check">
                <input type="checkbox" checked={confirmed} onChange={(e) => check(e.target.checked)} />
                已逐路核对计量口径、覆盖范围、主键及跨系统重复风险，确认以上意见。转版仍须预览。
              </label>
            </>
          )}
        </div>
      </Overlay>
      {probe && (
        <BlendCheck
          {...{ actor, model, draft, project, reason, useResult }}
          scene={branch.id}
          assembly={assembly()}
          close={() => open(false)}
        />
      )}
    </>
  )
}
