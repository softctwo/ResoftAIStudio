import { useState } from 'react'
import { ArrowRight, Check, FileSpreadsheet, FlaskConical, Play, ScanLine } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { amount, count, keyLabel } from './batch'
import { file, source, type Study, type Call, type Proof } from './deltas'
import { Contributions, type TrialLeg, type TrialRow } from './TrialContributions'
import './source-trial.css'

type Candidate = {
  field: string
  name: string
  type: string
  line: number
  action?: 'column' | 'direction'
  unit?: string
}
type Term = {
  alias: string
  part: number
  direction: string
  source: string
  system: string
  table: string
  where: string
  op: string
  identity: string[]
  rule: string
  unit: string
  targetUnit: string
  rejected: Record<string, number>
  candidates: Candidate[]
}
type Branch = {
  id: string
  scene: string
  name: string
  components?: Term[]
  line: number
  source: string
  table: string
  system: string
  target: string
  label: string
  where: string
  rule: string
  owner: string
  candidates: Candidate[]
  count: number
  eligible: number
  rows: { ref: string }[]
}
type Choices = {
  groups: Branch[]
  version: number
  token: string
  name: string
  date: string
  unit: string
  tolerance: string
  demo: boolean
  skipped: Record<string, number>
}
type Trial = {
  stamp: string
  counts: Record<string, number>
  excluded: number
  advice: string
  rows: TrialRow[]
  component?: TrialLeg
}
type Props = { x: Study; call: Call; project: string; updateProof: (p: Proof) => void }

function Readout({ data }: { data: Trial }) {
  const c = data.counts
  const missing = c.unverifiedChanged + c.outsideChanged
  const [details, display] = useState(false)
  const leg = data.component
  const [filter, set] = useState('')
  const rows = data.rows.filter((r) => !filter || r.status === filter)
  const canAsk =
    !!c.fixed && !c.regressed && !c.still && !missing && !leg?.offsetGroups && !leg?.otherMembersChanged
  return (
    <>
      <div className={canAsk ? 'st-advice st-good' : 'st-advice'}>
        <div>
          {canAsk ? <Check size={17} /> : <ScanLine size={17} />}
          <strong>{data.advice}</strong>
        </div>
        <small>
          重跑 {count(c.total)} 笔，沿用原条件过滤 {count(data.excluded)}{' '}
          笔。其他目标列、业务键和源行均已核对。
        </small>
      </div>
      <div className="st-counts">
        {[
          ['全场景变动', c.changed],
          ['消除偏离', c.fixed],
          ['保持相符', c.held],
          ['仍有偏离', c.still],
          ['新增偏离', c.regressed],
          ['缺证变动', missing],
        ].map(([k, v], i) => (
          <div key={k} className={i === 1 ? 'st-safe' : i > 2 && v ? 'st-risk' : ''}>
            <span>{k}</span>
            <b>{count(Number(v))}</b>
          </div>
        ))}
      </div>
      {leg && (
        <>
          <div className="st-switch">
            <button aria-pressed={!details} onClick={() => display(false)}>
              逐笔核验 · {data.rows.length}
            </button>
            <button aria-pressed={details} onClick={() => display(true)}>
              原行贡献 · {leg.memberCount}
            </button>
            <span className={leg.offsetGroups || leg.otherMembersChanged ? 'st-risk' : ''}>
              正负相抵 {leg.offsetGroups} 组 · 其他原行变动 {leg.otherMembersChanged} 行
            </span>
          </div>
        </>
      )}
      {details && leg ? (
        <Contributions rows={data.rows} c={leg} />
      ) : (
        <>
          <div className="dl-row st-tools">
            <strong>选中项 · 金额按币种列示，单位为元</strong>
            <select aria-label="按试算结果筛选" value={filter} onChange={(e) => set(e.target.value)}>
              <option value="">全部 {data.rows.length} 笔</option>
              {[...new Set(data.rows.map((v) => v.status))].map((k) => (
                <option key={k}>{k}</option>
              ))}
            </select>
          </div>
          <div className="mt-scroll st-compare">
            <table className="mt-table">
              <thead>
                <tr>
                  {[
                    '业务键 / 送测行',
                    leg ? '主表行 / 试算贡献（' + leg.targetUnit + '）' : '主表行 / 候选原值',
                    '本次',
                    '试算',
                    '独立复算',
                    '变动',
                    '原偏离 → 试算偏离',
                    '核验',
                  ].map((k) => (
                    <th key={k}>{k}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.ref}>
                    <td>
                      {keyLabel(r.key)}
                      <small>
                        {r.currency || '未标币种'} · 第 {r.line} 行
                      </small>
                    </td>
                    <td>
                      第 {r.origin} 行<small>{r.raw ?? '空值'}</small>
                    </td>
                    <td>{amount(r.current)}</td>
                    <td>
                      <b>{amount(r.trial)}</b>
                    </td>
                    <td>{r.reason ? '—' : amount(r.expected)}</td>
                    <td>{amount(r.movement)}</td>
                    <td>{r.reason ? '—' : amount(r.priorGap) + ' → ' + amount(r.trialGap)}</td>
                    <td>
                      <b
                        className={
                          r.status === '消除偏离' ? 'st-safe' : r.status === '保持相符' ? '' : 'st-risk'
                        }
                      >
                        {r.status}
                      </b>
                      <small>{r.reason || r.receipt}</small>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      <small>
        本场景选外 {count(c.outside)} 笔，金额变动 {count(c.outsideChanged)} 笔。选中项未获独立验证的变动{' '}
        {c.unverifiedChanged} 笔。金额相同但原文变化 {count(c.formatOnly)} 笔。
      </small>
      <small>
        金额相符只能作为补访线索。工作簿、联调产出和调查结论均未修改。核实标识 {data.stamp.slice(0, 12)}
      </small>
    </>
  )
}

export default function SourceTrial({ x, call, project, updateProof }: Props) {
  const { can } = useAccess()
  const [open, show] = useState(false)
  const [plan, set] = useState<Choices>()
  const [id, pick] = useState('')
  const [candidate, choose] = useState('')
  const [basis, describe] = useState('')
  const [confirmed, ack] = useState(false)
  const [result, save] = useState<Trial>()
  const [busy, lock] = useState(false)
  const [error, fail] = useState('')
  const [part, select] = useState(0)
  const branch = plan?.groups.find((g) => g.id === id)
  const leg = branch?.components?.find((g) => g.part === part)
  const group = branch && { ...branch, ...leg }
  const field = group?.candidates.find((c) => c.field === candidate)
  const options = { ...source(x), form: x.form }
  const args = {
    ...options,
    selected: id,
    candidate,
    basis,
    confirmed,
    part: leg?.part,
    unit: leg?.unit,
    token: plan?.token,
  }
  async function act(work: () => Promise<void>) {
    fail('')
    lock(true)
    try {
      await work()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      lock(false)
    }
  }
  function change(g?: Branch) {
    pick(g?.id || '')
    select(g?.components?.[0]?.part || 0)
    choose('')
    ack(false)
    describe('')
    save(undefined)
    fail('')
  }
  const launch = () =>
    act(async () => {
      set(undefined)
      change()
      show(true)
      const p = await call<Choices>('sourceChoices', options)
      set(p)
      change(p.groups.find((g) => g.eligible && (g.candidates.length || g.components?.length)) || p.groups[0])
    })
  const close = () => {
    if (!busy) show(false)
  }
  return (
    <>
      <button className="secondary" disabled={busy} onClick={launch}>
        <FlaskConical size={15} />
        取数字段试算
      </button>
      {open && (
        <Overlay
          size="dl-pop st-modal"
          title={
            <>
              <FlaskConical size={18} />
              取数字段试算 {busy && <Spinner />}
            </>
          }
          onClose={close}
          footer={
            <>
              {error && (
                <span role="alert" className="dl-risk">
                  {error}
                </span>
              )}
              <div className="dl-gap" />
              {result && (
                <button
                  className="secondary"
                  disabled={busy}
                  onClick={() => {
                    save(undefined)
                    ack(false)
                    fail('')
                  }}
                >
                  调整假设
                </button>
              )}
              <button className="secondary" disabled={busy} onClick={close}>
                返回复算
              </button>
              {result && !x.form.trialRef && (
                <button
                  className="primary"
                  disabled={busy}
                  onClick={() =>
                    act(async () => {
                      updateProof(await call<Proof>('sourceAttach', { ...args, result: result.stamp }))
                      show(false)
                    })
                  }
                >
                  纳入调查草稿
                </button>
              )}
              {result
                ? can('internal') && (
                    <button
                      className={x.form.trialRef ? 'primary' : 'secondary'}
                      disabled={busy}
                      onClick={() =>
                        act(() => file(project, 'sourceSheet', { ...args, result: result.stamp }))
                      }
                    >
                      <FileSpreadsheet size={15} />
                      导出补访核实单
                    </button>
                  )
                : group &&
                  !!group.eligible &&
                  !!group.candidates.length && (
                    <button
                      className="primary"
                      disabled={busy || !field || !confirmed || basis.trim().length < 5}
                      onClick={() => act(async () => save(await call<Trial>('sourceTrial', args)))}
                    >
                      <Play size={15} />
                      重跑本场景 {count(group.count)} 笔
                    </button>
                  )}
            </>
          }
        >
          <div className="dl-body st-body" aria-busy={busy}>
            {!plan && busy && <p>正在按原送测行核对联调快照和取数场景…</p>}
            {plan && (
              <>
                <div className="dl-row st-origin">
                  <strong>
                    {plan.demo ? '合成演练' : '项目沙箱'} · Mapping V{plan.version}
                  </strong>
                  <span>{plan.date}</span>
                  <span>{plan.name}</span>
                  <span>容差 {amount(plan.tolerance)} 元</span>
                </div>
                {Object.keys(plan.skipped).length > 0 && (
                  <small>
                    未进入试算的调查项　
                    {Object.entries(plan.skipped)
                      .map(([k, n]) => k + ' ' + n + ' 笔')
                      .join(' · ')}
                  </small>
                )}
                {!group && <p>当前选中项没有可试算的单列或组合金额。可从取数反查继续核实。</p>}
                {group && (
                  <>
                    {!result && (
                      <label className="st-line">
                        取数场景
                        <select
                          disabled={busy}
                          aria-label="试算场景"
                          value={id}
                          onChange={(e) => change(plan.groups.find((g) => g.id === e.target.value))}
                        >
                          {plan.groups.map((g) => (
                            <option key={g.id} value={g.id}>
                              {g.name} · {g.scene}　选中 {g.rows.length} 笔 / 可核实 {g.eligible} 笔 / 全场景{' '}
                              {count(g.count)} 笔
                            </option>
                          ))}
                        </select>
                      </label>
                    )}
                    {!result && branch?.components && (
                      <div className="st-pick">
                        <strong>选择试算的一路</strong>
                        <div>
                          {branch.components.map((v) => (
                            <button
                              disabled={busy}
                              aria-pressed={v.part === part}
                              key={v.part}
                              onClick={() => {
                                change(branch)
                                select(v.part)
                              }}
                            >
                              <small>
                                组成第 {v.part} 行 · {v.alias}
                              </small>
                              <b>
                                {v.system} · {v.op === '求和' ? '汇总后' : '单值'}
                                {v.direction === '加' ? '计入' : '扣减'}
                              </b>
                              <span>
                                {v.source} · {v.unit}
                              </span>
                            </button>
                          ))}
                        </div>
                      </div>
                    )}
                    <div className="st-track">
                      <div>
                        <small>
                          {group.system} / {group.table} · 原取数
                        </small>
                        <b>
                          {leg && leg.direction + ' '}
                          {group.source}
                        </b>
                      </div>
                      <ArrowRight size={16} />
                      <div>
                        <small>
                          {leg ? (field?.action === 'direction' ? '试换方向' : '试换列') : '候选'} ·{' '}
                          {field?.name || '同表数值列'}
                        </small>
                        <b>
                          {leg &&
                            field &&
                            (field.action === 'direction'
                              ? leg.direction === '加'
                                ? '减 '
                                : '加 '
                              : leg.direction + ' ')}
                          {field?.field || '待选择'}
                        </b>
                      </div>
                      <ArrowRight size={16} />
                      <div>
                        <small>
                          {group.label} · {group.rule}
                        </small>
                        <b>{group.target}</b>
                      </div>
                    </div>
                    <small>
                      {group.name} · 字段映射第 {group.line} 行 · {group.owner} ·
                      {leg && (
                        <>
                          组成第 {leg.part} 行 · {leg.alias} ·
                        </>
                      )}
                      {group.where || (leg ? '该路未加筛选' : '全部主表记录')}
                    </small>
                    {result ? (
                      <>
                        <Readout data={result} />
                        <small>
                          {x.form.trialRef
                            ? '当前草稿已附一份试算，须先解除才能替换。'
                            : '纳入调查后可编辑事实摘要。请保存调查草稿以留存复核，源数据和 Mapping 保持原样。'}
                        </small>
                      </>
                    ) : !group.eligible ? (
                      <p className="dl-risk">
                        该场景没有可验证的独立复算金额。请确认底数、台账和口径增减已逐项匹配，且底稿与联调源文件不同。
                      </p>
                    ) : !group.candidates.length ? (
                      <p>该主表字典没有其他数值型字段。请先核实源数据字典。</p>
                    ) : (
                      <>
                        <label className="st-line">
                          {leg ? '试算假设' : '试算字段'}
                          <select
                            aria-label="候选取数字段"
                            disabled={busy}
                            value={candidate}
                            onChange={(e) => {
                              choose(e.target.value)
                              ack(false)
                              fail('')
                            }}
                          >
                            <option value="">
                              {leg ? '只换一列，或仅反转原列的加减方向' : '从原版源字段目录选一列'}
                            </option>
                            {group.candidates.map((c) => (
                              <option key={c.field} value={c.field}>
                                {leg && c.action === 'direction'
                                  ? '仅反转方向 · ' +
                                    leg.direction +
                                    '改' +
                                    (leg.direction === '加' ? '减' : '加') +
                                    ' · '
                                  : leg
                                    ? '换列 · '
                                    : ''}
                                {c.field} · {c.name} · {c.type} · 目录第 {c.line} 行
                                {leg && c.action !== 'direction' && !c.unit ? ' · 单位待核实' : ''}
                              </option>
                            ))}
                          </select>
                        </label>
                        <label className="st-line">
                          试算依据
                          <input
                            aria-label="试算依据"
                            value={basis}
                            onChange={(e) => {
                              describe(e.target.value)
                              ack(false)
                            }}
                            disabled={busy}
                            maxLength={300}
                            placeholder="记录需要核实的实际业务含义、访谈线索或取数口径"
                          />
                        </label>
                        <small>
                          {leg
                            ? '仅变更选中的一项，按原快照复跑全场景，校验其他字段和原行贡献。'
                            : '只变更此场景的一个来源列，按原快照、关联条件和单位重跑全场景，同时检查选外变化。'}
                          未绑定过的字段须与原件表头同名。
                          {leg && Object.keys(leg.rejected).length > 0 && (
                            <>
                              已排除　
                              {Object.entries(leg.rejected)
                                .map(([k, v]) => k + ' ' + v + ' 列')
                                .join(' · ')}
                            </>
                          )}
                        </small>
                        <label className="mt-check">
                          <input
                            type="checkbox"
                            checked={confirmed}
                            disabled={busy || !field}
                            onChange={(e) => ack(e.target.checked)}
                          />
                          已获准在本项目沙箱读取所选列，并核实复算底稿来源独立
                          {leg && (
                            <>
                              ，该路原值单位为{leg.unit}，输出单位为{leg.targetUnit}
                            </>
                          )}
                        </label>
                      </>
                    )}
                    {busy && plan && <small role="status">正在核查原件与试算依据，请稍候…</small>}
                  </>
                )}
              </>
            )}
          </div>
        </Overlay>
      )}
    </>
  )
}
