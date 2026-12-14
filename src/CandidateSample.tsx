import { useEffect, useRef, useState } from 'react'
import {
  CheckCircle2,
  Download,
  FileCheck2,
  FlaskConical,
  MessageSquareText,
  RefreshCw,
  ShieldCheck,
  Upload,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import { requireLogin, useAccess } from './Access'
import { formatTime, saveBlob } from './domain'
import { askInterview } from './interview'
import { uploadFile, type Material } from './batch'
import { number, proof, type Proposal, type Target } from './proposals'
import './candidate-sample.css'

type Choice = {
  option: string
  column: string
  rule: string
  unit: string
  reference: boolean
  proposed: boolean
}
type Part = {
  scene: string
  system: string
  table: string
  columns: ({ source: string; field: string } | null)[]
  candidates: Choice[]
  where: string
  reviewed: boolean
  blocked: string
}
type Scope = {
  available: boolean
  branches: Part[]
  revision: number
  keys: string[]
  dimensions: Target[]
  day: string
  currency: string
  target: Target
  field: string
  fields: Target[]
  unit: string
  history: { id: string; created: number }[]
}
type Example = { line: number; baseline?: number; other?: number; sibling?: string; reason?: string }
type Examples = Record<string, Example[]>
type Column = {
  option: string
  equal: number
  different: number
  invalid: number
  against: Record<string, { count: number; line: number; baseline: number }>
  examples: Examples
}
type Result = {
  scene: string
  total: number
  filtered: number
  invalid: number
  duplicate: number
  cross: number
  orphan: number
  comparable: number
  invalidBaseline: number
  examples: Examples
  status: string
  contrast: string
  columns: Column[]
}
export type FileTag = { id: string; name: string; sha: string; header: number; sheet: string }
export type Probe = {
  id: string
  digest: string
  demo: boolean
  current: boolean
  created: number
  actor: string
  plan: Scope
  field: string
  config: {
    revision: number
    role: string
    day: string
    basis: string
    currency: string
    bindings: Record<string, FileTag>
    baseline: FileTag
  }
  evidence: {
    baseline: Result
    branches: Result[]
    covered: boolean
    totals: { crossKeys: number; repeatKeys: number; repeatBaseline: number; currencyConflicts: number }
  }
}
export type Quoted = { probe: Probe; scene: string }
type Advice = { mode: string; items: { topic: string; n: number; ask: string }[] }
type Props = {
  draft: Proposal
  actor: string
  project: string
  model: boolean
  close: () => void
  cite: (q: Quoted) => void
}
export type Bound = FileTag & { sheets: Material['sheets'] }

async function pull(project: string, draft: Proposal, probe?: string) {
  const res = await fetch('/api/interviews', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      project,
      ...proof(draft),
      op: probe ? 'agentProbeFile' : 'agentProbePractice',
      probe,
    }),
  })
  if (res.status === 401) requireLogin()
  if (!res.ok) throw Error((await res.json()).error || '文件生成失败')
  if (!res.headers.get('Content-Type')?.includes(probe ? 'spreadsheetml' : 'zip'))
    throw Error('未收到有效文件')
  saveBlob(
    await res.blob(),
    probe ? 'RegPilot-Candidate-Proof-' + probe.slice(0, 10) + '.xlsx' : 'RegPilot-Candidate-Samples.zip',
  )
}

export function InputFile({
  title,
  tag,
  load,
  set,
  busy,
  children,
}: {
  title: string
  tag?: Bound
  load: (v: File) => void
  set: (v: Bound) => void
  busy: boolean
  children: React.ReactNode
}) {
  return (
    <div className="csp-file">
      <div>
        <b>{title}</b>
        {children}
      </div>
      <div className="csp-picker">
        {tag && (
          <span title={tag.sha}>
            <CheckCircle2 size={14} />
            {tag.name}
          </span>
        )}
        <label className="secondary csp-upload">
          <Upload size={14} />
          {tag ? '更换' : '选择样本'}
          <input
            type="file"
            aria-label={'上传' + title}
            disabled={busy}
            accept=".csv,.tsv,.txt,.dat,.xlsx"
            onChange={(e) => {
              const f = e.target.files?.[0]
              e.target.value = ''
              if (f) load(f)
            }}
          />
        </label>
        {tag && (
          <>
            {!!tag.sheets.length && (
              <select
                aria-label={title + '表页'}
                value={tag.sheet}
                onChange={(e) =>
                  set({
                    ...tag,
                    sheet: e.target.value,
                    header: tag.sheets.find((v) => v.name === e.target.value)?.header || 1,
                  })
                }
              >
                {tag.sheets.map((s) => (
                  <option key={s.name}>{s.name}</option>
                ))}
              </select>
            )}
            <label>
              表头{' '}
              <input
                type="number"
                aria-label={title + '表头行'}
                min={1}
                max={100}
                value={tag.header || ''}
                onChange={(e) => set({ ...tag, header: Number(e.target.value) })}
              />
            </label>
          </>
        )}
      </div>
    </div>
  )
}
const reasons: Record<string, string> = {
  范围待核: '仍有场景未确认范围，按全样本参与。请核实各场景边界后再试。',
  有区分证据: '有一列在所有有效配对上相符，且对每个备选都能找到区分行。仍需核实业务规则。',
  覆盖待核: '先排查重号、日期、币种或单侧记录，避免把局部吻合当作全量证据。',
  均有反例: '每一列都至少有一笔与凭据不符。核实凭据、换算与口径边界。',
  金额待核: '候选含空值或无效金额。请补齐有效样本再判断差异。',
  缺有效反例: '备选列缺少可比较的不同值，空值不能用来证明另一列正确。',
  样本无法区分: '请补充同一业务中候选金额不同的样本。',
  仅复现历史: '原报送也可能出错。请另找独立凭据验证。',
  单列相符: '只有一列可以直接比较。请核对取值范围与边界。',
  单位待核: '金额单位声明不全，本轮只能按候选取法核实数值。',
  无可核候选: '仅检查键覆盖。关联、加总或复杂加工请在联调中核验。',
  缺可比记录: '本场没有唯一且可与对照金额核实的记录。',
}
function ExamplesView({ values, map }: { values: Examples; map: Record<string, string> }) {
  return (
    <>
      {Object.entries(values).map(([name, rows]) => (
        <div key={name} className="csp-lines">
          <b>{name}</b>
          <span>
            {rows
              .map(
                (r) =>
                  '第 ' +
                  r.line +
                  ' 行' +
                  (r.baseline ? ' → 对照 ' + r.baseline + ' 行' : '') +
                  (r.other ? ' ↔ ' + (map[r.sibling || ''] || '') + ' 第 ' + r.other + ' 行' : '') +
                  (r.reason ? ' · ' + r.reason : ''),
              )
              .join('　/　')}
          </span>
        </div>
      ))}
    </>
  )
}
function Evidence({
  v,
  cite,
  allowed,
  draft,
}: {
  draft: Proposal
  v: Probe
  cite: Props['cite']
  allowed: boolean
}) {
  const data = v.evidence,
    ctrl = data.baseline,
    p = v.plan,
    s = data.totals
  const map = Object.fromEntries(p.branches.map((b) => [b.scene, b.system + ' / ' + b.table]))
  return (
    <>
      <div className="csp-lead">
        <div>
          <b>
            {p.target.name} · {p.target.field}
          </b>
          <small>
            {v.config.role}　{v.config.day}　{v.config.currency}　评审 R{v.config.revision}　{v.actor}　
            {v.demo ? '合成演练' : '项目材料'}
          </small>
        </div>
        <small title={v.digest}>
          核样 {v.id.slice(0, 12)}　{formatTime(v.created)}
        </small>
      </div>
      <div className="csp-kpis">
        <div>
          <small>可比 / 对照记录</small>
          <strong>
            {number(ctrl.comparable)} / {number(ctrl.total)}
          </strong>
        </div>
        <div>
          <small>跨分支重号键</small>
          <strong className={s.crossKeys ? 'csp-warn' : ''}>{number(s.crossKeys)}</strong>
        </div>
        <div>
          <small>分支内 / 对照重号键</small>
          <strong>
            {number(s.repeatKeys)} / {number(s.repeatBaseline)}
          </strong>
        </div>
        <div>
          <small>对照独有 / 异币配对</small>
          <strong>
            {number(ctrl.orphan)} / {number(s.currencyConflicts)}
          </strong>
        </div>
      </div>
      {!v.current && (
        <p className="csp-alert">原分析、场景或主键依据已变更，或本稿已转版。本次核样仅可回看。</p>
      )}
      {v.config.role === '历史报送' && (
        <p className="csp-alert">对照为原历史报送，只核实复现情况。须独立查证报送口径和调前数据。</p>
      )}
      {!data.covered && (
        <p className="csp-alert">
          存在未配对或不满足核验条件的记录，重号记录不强行配对。不能据此确定取数列。
        </p>
      )}
      <div className="csp-small">
        目标键　{p.keys.join(' + ')}　·　对照 {v.config.baseline.name}　·　{v.config.basis}
      </div>
      {!!Object.keys(ctrl.examples).length && (
        <div className="csp-notes">
          <ExamplesView values={ctrl.examples} map={map} />
        </div>
      )}
      {data.branches
        .map((r, i) => ({ r, b: p.branches[i] }))
        .sort((a, b) => b.r.columns.length - a.r.columns.length)
        .map(({ r, b }) => {
          const f = v.config.bindings[b.scene]
          const col = (id: string) => b.candidates.find((c) => c.option === id)
          return (
            <section className="csp-lane" key={b.scene}>
              <header>
                <b>{map[b.scene]}</b>
                <span className={'csp-badge ' + (r.status === '单列相符' || r.contrast ? 'csp-good' : '')}>
                  {r.status}
                </span>
                <small>
                  读入 {number(r.total)} · 过滤 {number(r.filtered)} · 可比 {number(r.comparable)} · 独有{' '}
                  {number(r.orphan)} · 键异常 {number(r.invalid)}
                </small>
                {allowed && v.current && b.candidates.length > 0 && (
                  <button className="link" onClick={() => cite({ probe: v, scene: b.scene })}>
                    {draft.review.scopes[b.scene]?.decision === '纳入' ? '带入字段评审' : '核实场景'}
                  </button>
                )}
              </header>
              {r.columns.length > 0 && (
                <div className="csp-scroll">
                  <table>
                    <thead>
                      <tr>
                        {['来源列', '取法', '相符', '不符', '无效', '区分证据'].map((h) => (
                          <th key={h}>{h}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {r.columns.map((c) => {
                        const x = col(c.option)!
                        return (
                          <tr key={c.option} className={c.option === r.contrast ? 'csp-best' : ''}>
                            <td>
                              <b>{x.column}</b>
                              {x.reference && <small>验收参考</small>}
                            </td>
                            <td>{x.rule}</td>
                            <td>{number(c.equal)}</td>
                            <td className={c.different ? 'csp-warn' : ''}>{number(c.different)}</td>
                            <td className={c.invalid ? 'csp-warn' : ''}>{number(c.invalid)}</td>
                            <td>
                              {Object.entries(c.against).map(([id, a]) => (
                                <span key={id}>
                                  本列相符、{col(id)?.column} 不符共 {number(a.count)} 笔<br />
                                  源第 {a.line} 行 → 对照第 {a.baseline} 行
                                </span>
                              ))}
                              {!Object.keys(c.against).length && '—'}
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              )}
              <footer>
                <span>{reasons[r.status]}</span>
                <details>
                  <summary>依据与行号</summary>
                  <div className="csp-notes">
                    <small>
                      {f.name} {f.sheet} · 表头 {f.header} 行 ·{' '}
                      {b.where || (b.reviewed ? '全表' : '范围待核')} · {f.sha.slice(0, 16)}
                    </small>
                    <ExamplesView values={r.examples} map={map} />
                    {r.columns.map((c) => (
                      <div key={c.option}>
                        <b>{col(c.option)?.column}</b>
                        <ExamplesView values={c.examples} map={map} />
                      </div>
                    ))}
                  </div>
                </details>
              </footer>
            </section>
          )
        })}
    </>
  )
}

export default function CandidateSample({ draft, project, actor, model, close, cite }: Props) {
  const { can } = useAccess()
  const root = useRef<HTMLDivElement>(null)
  const [plan, load] = useState<Scope>()
  const [field, pick] = useState('')
  const [probe, show] = useState<Probe>()
  const [advice, ask] = useState<Advice>()
  const [busy, wait] = useState('')
  const [error, warn] = useState('')
  const [day, date] = useState('')
  const [currency, ccy] = useState('')
  const [role, roleSet] = useState('独立凭据')
  const [basis, explain] = useState('')
  const [yes, agree] = useState(false)
  const [files, set] = useState<Record<string, Bound>>({})
  useEffect(() => {
    let live = true
    wait('正在核实候选与维度')
    warn('')
    askInterview<Scope>(project, 'agentProbePlan', { ...proof(draft), field })
      .then((v) => {
        if (live) load(v)
      })
      .catch((e) => {
        if (live) warn(e.message)
      })
      .finally(() => {
        if (live) wait('')
      })
    return () => {
      live = false
    }
  }, [field, draft, project])
  useEffect(() => {
    root.current?.closest('.dialog-body')?.scrollTo({ top: 0 })
  }, [probe, advice, field])
  const allowed = can('batch') && plan?.available
  const ready =
    allowed &&
    plan?.revision === draft.review.revision &&
    !!day &&
    !!basis.trim() &&
    !!(plan.currency || currency.match(/^[A-Z]{3}$/)) &&
    plan.branches.length > 0 &&
    plan.branches.every((v) => !v.blocked && files[v.scene]) &&
    !!files.baseline
  function change(key: string, tag: Bound) {
    set((v) => ({ ...v, [key]: tag }))
    agree(false)
  }
  async function action(label: string, fn: () => Promise<void>) {
    wait(label)
    warn('')
    try {
      await fn()
    } catch (e) {
      warn((e as Error).message)
    } finally {
      wait('')
    }
  }
  function upload(key: string, f: File) {
    set((all) => Object.fromEntries(Object.entries(all).filter(([k]) => k !== key)))
    agree(false)
    void action('登记材料', async () => {
      const d = await uploadFile(project, f, (n) => wait('上传 ' + n + '%'))
      change(key, {
        id: d.id,
        name: d.name,
        sha: d.sha,
        header: d.sheets[0]?.header || 1,
        sheet: d.sheets[0]?.name || '',
        sheets: d.sheets,
      })
    })
  }
  function display(answer?: Probe) {
    agree(false)
    show(answer)
    ask(undefined)
    warn('')
  }
  function process() {
    if (!plan) return
    void action('按完整业务键核对样本', async () => {
      const subset = (key: string) => {
        const { id, sha, sheet, header } = files[key]
        return { id, sha, sheet, header }
      }
      const result = await askInterview<Probe>(project, 'agentProbe', {
        ...proof(draft),
        revision: plan.revision,
        actor,
        day,
        currency,
        role,
        basis,
        confirmed: yes,
        field: plan.field,
        bindings: Object.fromEntries(plan.branches.map((b) => [b.scene, subset(b.scene)])),
        baseline: subset('baseline'),
      })
      display(result)
      load({
        ...plan,
        history: [
          { id: result.id, created: result.created },
          ...plan.history.filter((v) => v.id !== result.id),
        ].slice(0, 60),
      })
    })
  }
  function review(id: string) {
    if (!id) {
      display()
      return
    }
    void action('打开归档样本', async () =>
      display(await askInterview<Probe>(project, 'agentProbeRead', { ...proof(draft), probe: id })),
    )
  }
  function focus() {
    void action('核对追问方向', async () =>
      ask(
        await askInterview<Advice>(project, 'agentProbeModel', { ...proof(draft), probe: probe?.id, model }),
      ),
    )
  }
  function input(key: string, title: string, cols: string[], text: string) {
    return (
      <InputFile
        key={key}
        title={title}
        tag={files[key]}
        busy={!!busy}
        set={(v) => change(key, v)}
        load={(v) => upload(key, v)}
      >
        <small>{text}</small>
        <code>{[...new Set(cols)].join('　')}</code>
      </InputFile>
    )
  }
  return (
    <Overlay
      size="csp-overlay"
      title={
        <>
          <FlaskConical size={17} />
          样本核验{busy && <Spinner />}
        </>
      }
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          {busy && <span role="status">{busy}…</span>}
          {error && (
            <span role="alert" className="csp-error">
              {error}
            </span>
          )}
          <button className="secondary" onClick={close} disabled={!!busy}>
            返回初稿
          </button>
          {probe ? (
            <>
              {can('internal') && (
                <button
                  className="secondary"
                  disabled={!!busy}
                  onClick={() => action('导出', () => pull(project, draft, probe.id))}
                >
                  <Download size={14} />
                  下载核样底稿
                </button>
              )}
              {allowed && (
                <button className="secondary" disabled={!!busy} onClick={() => display()}>
                  <RefreshCw size={14} />
                  重选样本
                </button>
              )}
              {can('analysis') && (
                <button className="primary" disabled={!!busy} onClick={focus}>
                  <MessageSquareText size={15} />
                  整理核实问题
                </button>
              )}
            </>
          ) : (
            allowed && (
              <button className="primary" disabled={!ready || !yes || !!busy} onClick={process}>
                核验并归档
              </button>
            )
          )}
        </>
      }
    >
      <div ref={root} className="csp-body">
        {plan && (
          <div className="csp-toolbar">
            <label>
              目标金额
              <select
                aria-label="核样目标金额"
                disabled={!!busy}
                value={plan.field}
                onChange={(e) => {
                  pick(e.target.value)
                  load(undefined)
                  display()
                  set({})
                }}
              >
                {plan.fields.map((t) => (
                  <option value={t.id} key={t.id}>
                    {t.name} · {t.field}
                  </option>
                ))}
              </select>
            </label>
            <label>
              核验记录
              <select
                aria-label="核验记录"
                disabled={!!busy}
                value={probe?.id || ''}
                onChange={(e) => review(e.target.value)}
              >
                <option value="">{plan.available ? '新建核验' : '选择归档结果'}</option>
                {plan.history.map((r) => (
                  <option value={r.id} key={r.id}>
                    {formatTime(r.created)} · {r.id.slice(0, 10)}
                  </option>
                ))}
              </select>
            </label>
            {!probe && (
              <button
                className="link"
                disabled={!!busy}
                onClick={() => action('下载练习', () => pull(project, draft))}
              >
                <Download size={14} />
                下载三系统样本
              </button>
            )}
          </div>
        )}
        {probe ? (
          <div className="csp-stack" key={probe.id}>
            {advice && (
              <div className="csp-advice">
                <b>补访方向　{advice.mode}</b>
                {advice.items.map((r) => (
                  <p key={r.topic}>
                    <strong>{r.topic}</strong>　{r.ask}
                  </p>
                ))}
                <small>排序仅使用风险类别与计数，未发送行号、列名和业务值。</small>
              </div>
            )}
            <Evidence draft={draft} v={probe} allowed={can('accept')} cite={cite} />
            <small>
              重号整组退出配对。各候选的相符、不符和无效合计等于本场可比键数。每类展示最多六行。币种属于主键时，异币记录分开核对。
            </small>
          </div>
        ) : plan && allowed ? (
          <div className="csp-stack">
            <div className="csp-tip">
              <FlaskConical size={18} />
              <div>
                <b>先验证候选，再由专家核实取法</b>
                <small>
                  按完整业务键逐笔核实主表上的金额、直取和分转元。关联、加总和复杂公式请在联调中核验。材料保存在当前项目，结果只保留统计和原行定位。
                </small>
              </div>
            </div>
            <div className="csp-form">
              <label>
                报告日
                <input
                  type="date"
                  aria-label="样本报告日"
                  value={day}
                  onChange={(e) => {
                    date(e.target.value)
                    agree(false)
                  }}
                />
              </label>
              <label>
                对照性质
                <select
                  aria-label="对照性质"
                  value={role}
                  onChange={(e) => {
                    roleSet(e.target.value)
                    agree(false)
                  }}
                >
                  <option>独立凭据</option>
                  <option>历史报送</option>
                </select>
              </label>
              {!plan.currency && (
                <label>
                  单一币种
                  <input
                    value={currency}
                    maxLength={3}
                    placeholder="如 CNY"
                    onChange={(e) => {
                      ccy(e.target.value.toUpperCase())
                      agree(false)
                    }}
                  />
                </label>
              )}
              <label className="csp-wide">
                样本依据
                <input
                  aria-label="样本依据"
                  value={basis}
                  maxLength={160}
                  placeholder="原始凭据、范围、样本抽取方式及授权位置"
                  onChange={(e) => {
                    explain(e.target.value)
                    agree(false)
                  }}
                />
              </label>
            </div>
            {!plan.currency && (
              <p className="csp-alert">
                目标未识别币种列，只能按单一币种核验。源文件有币种列时，须与声明的三位代码一致。
              </p>
            )}
            {!plan.day && (
              <p className="csp-alert">目标未识别报告日列，请仅提供同一报告日的样本。日期由经办人核实。</p>
            )}
            <div className="csp-lead">
              <b>上游快照 · {plan.branches.length} 场</b>
              <small>按物理列名匹配。CSV 每表 10 万条，Excel 每表 2.5 万行、100 列，合计 50 万条。</small>
            </div>
            <section className="csp-files">
              {!plan.branches.length && <p>所有场景已排除，请核实评审范围。</p>}
              {plan.branches.map((b) =>
                b.blocked ? (
                  <p key={b.scene} className="csp-alert">
                    {b.system}　{b.blocked}
                  </p>
                ) : (
                  input(
                    b.scene,
                    b.system + ' / ' + b.table,
                    [...b.columns.map((c) => c!.source), ...b.candidates.map((c) => c.column)],
                    b.reviewed ? b.where || '整表纳入' : '场景待评 · 按全样本核实',
                  )
                ),
              )}
            </section>
            <section className="csp-files csp-ref">
              {input(
                'baseline',
                role,
                [...plan.dimensions.map((v) => v.field), plan.target.field],
                '另取独立文件，目标单位 ' + (plan.unit || '须人工核实'),
              )}
            </section>
            <label className="csp-confirm">
              <input type="checkbox" checked={yes} onChange={(e) => agree(e.target.checked)} />
              已核实样本来源与授权。各分支的日期、币种、金额单位和对照范围已确认。
            </label>
          </div>
        ) : (
          !busy && !error && <p>仅可查阅已归档的核验记录。</p>
        )}
      </div>
    </Overlay>
  )
}

export function SampleCitation({
  quote,
  option,
  checked,
  onChange,
}: {
  quote: Quoted
  option: string
  checked: boolean
  onChange: (v: boolean) => void
}) {
  const v = quote.probe
  const branch = v.evidence.branches.find((b) => b.scene === quote.scene)
  const c = branch?.columns.find((k) => k.option === option)
  return (
    <div className="csp-advice">
      <b>
        <FileCheck2 size={15} />
        　核样 {v.id.slice(0, 12)} · {v.config.role} · {branch?.status}
      </b>
      <small>请独立选择取数列并登记业务凭据。引用时将同时写入样本编号及本列核验统计。</small>
      {!!option &&
        (c ? (
          <label className="csp-confirm">
            <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
            <ShieldCheck size={15} />
            引用本列核样　相符 {number(c.equal)} · 不符 {number(c.different)} · 无效 {number(c.invalid)}
          </label>
        ) : (
          <small>本列不在本次核样范围内。</small>
        ))}
    </div>
  )
}
