import { useEffect, useRef, useState } from 'react'
import { ArrowRight, Download, FlaskConical, ListChecks, RefreshCw } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { requireLogin, useAccess } from './Access'
import { formatTime, saveBlob } from './domain'
import { askInterview } from './interview'
import { uploadFile } from './batch'
import { type Bound, type FileTag, InputFile } from './CandidateSample'
import { number, proof, type BlendLayout, type BlendTerms, type Proposal } from './proposals'
import './blend-check.css'

type Part = {
  key: string
  alias: string
  column: string
  system: string
  unit: string
  direction: string
  op: string
}
type Metric = { field: string; unit: string; parts: Part[] }
type Lane = {
  alias: string
  system: string
  physical: string
  role: string
  fields: string[]
  where: string
  keys: string[]
  identity: string[]
  missing: string
  extra: string
}
type Design = {
  scene: string
  day: string
  keys: string[]
  currency: string
  metrics: Metric[]
  sources: Lane[]
  included: string[]
  pending: number
  duplicates: string
  revision: number
  token: string
}
type Example = {
  line?: number
  baseline?: number
  other?: number
  anchor?: number
  count?: number
  aliases?: string[]
  field?: string
}
type Samples = Record<string, Example[]>
type Score = { equal: number; different: number; examples: Samples }
type Sub = Score & { alias: string; observed: number; nonzero: number }
type Breakdown = Score & { mixed: number; offset: number; empty: number; field: string; parts: Sub[] }
type Row = {
  alias: string
  rows: number
  selected: number | null
  groups: number | null
  matched: number | null
  missing: number | null
  extra: number | null
  missed: number[]
  lines: number[]
}
type Problem = { origin: string; line: number; field: string; reason: string; count: number }
type Result = {
  state: string
  citable: boolean
  issues: number
  problemCount: number
  problems: Problem[]
  sources: Row[]
  covered: boolean
  paired: number
  controls: number
  rows: number
  duplicate: number
  invalid: number
  onlyMain: number
  onlyControl: number
  offset: number
  different: number
  partErrors: number
  metrics: Breakdown[]
  examples: Samples
}
type History = { id: string; created: number; status: string }

export type CheckedBlend = {
  id: string
  digest: string
  created: number
  actor: string
  current: boolean
  demo: boolean
  plan: Design
  selection: BlendLayout & { fields: Record<string, BlendTerms> }
  config: {
    day: string
    role: string
    basis: string
    full: boolean
    currency: string
    bindings: Record<string, FileTag>
    baseline: FileTag
  }
  result: Result
}
type Advice = { mode: string; items: { topic: string; n: number; ask: string }[] }
type Props = {
  project: string
  model: boolean
  draft: Proposal
  scene: string
  actor: string
  assembly: Record<string, unknown>
  reason: string
  close: () => void
  useResult: (v: CheckedBlend) => void
}

const reasons: Record<string, string> = {
  来源或加工异常: '请先处理来源重复、覆盖、精度或过滤异常。未使用本次结果评价凭据。',
  合计与分路相符: '每路均出现过非零贡献。本次抽样可供专家引用，仍需核实业务口径和全量联调。',
  仅合计相符: '未核实各来源贡献，不能排除多路偏差相互抵消。',
  仅复现历史: '请另外核实独立凭据、调前数据及审批记录。',
  分路抵消: '至少一个合计相符的单元格含有方向相反的分路差额。请分别核对两侧的明细及汇总范围。',
  合计或分路不符: '核实来源适用范围、正负方向和换算单位。下表按目标和来源分别列出首批不符行。',
  凭据覆盖待核: '按主键逐项核实缺行、重号、日期和凭据自身勾稽。只核对两侧唯一且凭据可用的记录。',
  缺少非零贡献: '至少一路没有实际的非零贡献，无法通过本次样本验证其换算单位和加减方向。请补充样本。',
}

function Lines({ rows }: { rows: Samples }) {
  return (
    <>
      {Object.entries(rows).map(([title, examples]) => (
        <div className="csp-lines" key={title}>
          <b>{title}</b>
          {examples.map((r, i) => (
            <span key={i}>
              {[
                r.field,
                r.line && '主表 ' + r.line + ' 行',
                r.baseline && '凭据 ' + r.baseline + ' 行',
                r.other && '重号 ' + r.other + ' 行',
                r.aliases?.join('、'),
                r.anchor && '来源首行 ' + r.anchor,
                r.count === 0 ? '无明细' : r.count && r.count + ' 笔',
              ]
                .filter(Boolean)
                .join(' · ')}
            </span>
          ))}
        </div>
      ))}
    </>
  )
}

function Evidence({ v }: { v: CheckedBlend }) {
  const e = v.result,
    d = v.plan,
    cfg = v.config
  const fmt = (n: number | null) => (n === null ? '—' : number(n))
  return (
    <div className="csp-stack bck-results">
      <div className="csp-lead">
        <div>
          <strong>{e.state}</strong>
          <small>
            {cfg.role}　{d.day}　{cfg.full ? '合计与分路' : '仅合计'}　{v.demo ? '合成演练' : '项目样本'}
          </small>
        </div>
        <small title={v.digest}>
          核验 {v.id.slice(0, 12)}　{v.actor}　{formatTime(v.created)}
        </small>
      </div>
      {!v.current && <p className="csp-alert">初稿或评审条件已变化，本记录仅供回看。</p>}
      <div className="csp-kpis">
        <div>
          <small>{e.issues ? '加工异常项' : '配对 / 凭据行'}</small>
          <strong>{e.issues ? number(e.issues) : number(e.paired) + ' / ' + number(e.controls)}</strong>
        </div>
        <div>
          <small>合计不符或留空</small>
          <strong className={e.different ? 'csp-warn' : ''}>{e.issues ? '—' : number(e.different)}</strong>
        </div>
        <div>
          <small>分路不符</small>
          <strong className={e.partErrors ? 'csp-warn' : ''}>
            {!cfg.full || e.issues ? '—' : number(e.partErrors)}
          </strong>
        </div>
        <div>
          <small>合计相同但分路抵消</small>
          <strong className={e.offset ? 'csp-warn' : ''}>
            {!cfg.full || e.issues ? '—' : number(e.offset)}
          </strong>
        </div>
      </div>
      <div className={e.citable ? 'csp-tip' : 'csp-alert'}>{reasons[e.state]}</div>
      {!e.issues && !e.covered && (
        <div className="csp-notes">
          仅主表 {e.onlyMain} · 仅凭据 {e.onlyControl} · 凭据重号键 {e.duplicate} · 无效行 {e.invalid}
          <Lines rows={e.examples} />
        </div>
      )}
      {e.issues > 0 && (
        <div className="csp-notes">
          <b>来源异常 · {e.problemCount} 类</b>
          {e.problems.map((p, i) => (
            <span key={i}>
              {p.origin}　{p.reason}　{p.field}　{p.count} 项 {p.line > 0 ? '· 首见第 ' + p.line + ' 行' : ''}
            </span>
          ))}
        </div>
      )}
      {e.metrics.map((m, i) => {
        const field = d.metrics[i]
        return (
          <section className="csp-lane" key={m.field}>
            <header>
              <b>
                {m.field} · {field.unit}
              </b>
              <span
                className={'csp-badge ' + (m.equal === e.paired && !m.mixed && e.paired ? 'csp-good' : '')}
              >
                合计相符 {number(m.equal)} / {number(e.paired)}
              </span>
              <small>
                不符 {number(m.different)} · 留空 {number(m.empty)} · 正负抵消 {number(m.mixed)} ·
                其中完全抵消 {number(m.offset)}
              </small>
            </header>
            {Object.keys(m.examples).length > 0 && (
              <div className="csp-notes">
                <Lines rows={m.examples} />
              </div>
            )}
            {cfg.full && (
              <div className="csp-scroll">
                <table className="bck-table">
                  <thead>
                    <tr>
                      {['来源系统', '取法', '有明细', '非零', '不符', '分路举例'].map((h) => (
                        <th key={h}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {m.parts.map((p, j) => {
                      const t = field.parts[j]
                      return (
                        <tr key={p.alias}>
                          <td>
                            {t.alias} · {t.system}
                            <small>{t.column || t.op}</small>
                          </td>
                          <td>
                            {t.direction} · {t.unit} → {field.unit}
                          </td>
                          <td>{number(p.observed)}</td>
                          <td className={p.nonzero ? '' : 'csp-warn'}>{number(p.nonzero)}</td>
                          <td className={p.different ? 'csp-warn' : ''}>{number(p.different)}</td>
                          <td>
                            {p.different ? <Lines rows={p.examples} /> : p.nonzero ? '—' : '请补充非零样本'}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )
      })}
      <section className="csp-lane">
        <header>
          <b>各路覆盖 · {d.duplicates}</b>
          <small>
            {d.keys.join(' + ')}　{d.pending} 个字段未纳入
          </small>
        </header>
        <div className="bck-scroll">
          <table>
            <thead>
              <tr>
                {['来源及条件', '读入', '纳入', '成组', '命中', '未命中', '选外', '策略与行号'].map((h) => (
                  <th key={h}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {e.sources.map((s, i) => {
                const x = d.sources[i]
                return (
                  <tr key={s.alias}>
                    <td>
                      {s.alias} · {x.system} / {x.physical}
                      <small>{x.where || '整表'}</small>
                    </td>
                    <td>{fmt(s.rows)}</td>
                    <td>{fmt(s.selected)}</td>
                    <td>{fmt(s.groups)}</td>
                    <td>{fmt(s.matched)}</td>
                    <td>{fmt(s.missing)}</td>
                    <td>{fmt(s.extra)}</td>
                    <td>
                      {x.role}
                      {x.missing && ' · 未命中' + x.missing + ' / 选外' + x.extra}
                      {!!s.missed.length && <small>主表行 {s.missed.join('、')}</small>}
                      {!!s.lines.length && <small>选外行 {s.lines.join('、')}</small>}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </section>
      <details>
        <summary>核验原件与范围</summary>
        <div className="csp-notes">
          {cfg.basis}
          <b>
            对照 · {cfg.baseline.name} {cfg.baseline.sheet}　表头 {cfg.baseline.header} 行 ·{' '}
            {cfg.baseline.sha.slice(0, 16)}
          </b>
          {d.sources.map((s) => {
            const f = cfg.bindings[s.alias]
            return (
              <span key={s.alias}>
                {s.alias} · {f.name} {f.sheet}　表头 {f.header} 行 · {f.sha.slice(0, 16)}
              </span>
            )
          })}
          <span>方案摘要 {d.token}</span>
        </div>
      </details>
      <small>
        金额和笔数按目标字段逐格核对。分路不符按各目标的各路贡献计数。举例中的来源首行是该组的定位起点，明细不一定连续。每类保留最多
        6 例。
      </small>
    </div>
  )
}

export default function BlendCheck({
  project,
  model,
  draft,
  actor,
  scene,
  assembly,
  reason,
  close,
  useResult,
}: Props) {
  const { can } = useAccess()
  const [day, date] = useState(''),
    [role, choose] = useState('独立凭据'),
    [currency, ccy] = useState(''),
    [basis, edit] = useState('')
  const [plan, set] = useState<Design>(),
    [history, list] = useState<History[]>([]),
    [result, show] = useState<CheckedBlend>()
  const [advice, prioritize] = useState<Advice>()
  const [busy, wait] = useState('正在核对记录'),
    [error, warn] = useState('')
  const [full, range] = useState(true),
    [sure, agree] = useState(false)
  const [files, change] = useState<Record<string, Bound>>({})
  const root = useRef<HTMLDivElement>(null)
  const pins = { ...proof(draft), revision: draft.review.revision, scene }
  const request = { ...pins, day, assembly }
  const able = can('batch') && !reason
  const ready =
    able &&
    plan &&
    files.baseline &&
    plan.sources.every((s) => files[s.alias]) &&
    basis.trim() &&
    sure &&
    (plan.currency || currency.match(/^[A-Z]{3}$/))
  const call = <T,>(op: string, more: object = {}) =>
    askInterview<T>(project, 'agentBlendCheck' + op, { ...pins, ...more })
  useEffect(() => {
    let live = true
    call<{ items: History[] }>('List')
      .then((v) => {
        if (live) list(v.items)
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
  }, [draft.id, project, scene])
  useEffect(() => {
    root.current?.closest('.dialog-body')?.scrollTo({ top: 0 })
  }, [result, plan, advice])
  async function run(text: string, fn: () => Promise<void>) {
    if (busy) return
    wait(text)
    warn('')
    try {
      await fn()
    } catch (e) {
      warn((e as Error).message)
    } finally {
      wait('')
    }
  }
  function archive(check: string) {
    prioritize(undefined)
    if (!check) {
      show(undefined)
      agree(false)
      warn('')
      return
    }
    void run('读取核验依据', async () => show(await call<CheckedBlend>('Read', { check })))
  }
  function prepare() {
    void run('核对字段组成', async () => {
      set(await call<Design>('Plan', request))
      agree(false)
    })
  }
  function requestAdvice() {
    if (!result) return
    void run('整理核实问题', async () => prioritize(await call<Advice>('Ask', { check: result.id, model })))
  }
  function download() {
    void run('准备下载', async () => {
      const body = result
        ? { ...pins, op: 'agentBlendCheckFile', check: result.id }
        : { ...request, op: 'agentBlendCheckForm', full }
      const res = await fetch('/api/interviews', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project, ...body }),
      })
      if (res.status === 401) requireLogin()
      if (!res.ok) throw Error((await res.json()).error || '下载失败')
      const type = res.headers.get('Content-Type')
      if (!type?.includes('spreadsheetml') && !type?.includes('zip')) throw Error('未收到工作簿')
      saveBlob(
        await res.blob(),
        (result ? 'RegPilot-Assembly-Check-' + result.id.slice(0, 12) : 'RegPilot-Assembly-Control') +
          (type.includes('zip') ? '.zip' : '.xlsx'),
      )
    })
  }
  function replace(key: string, v: Bound) {
    agree(false)
    change((all) => ({ ...all, [key]: v }))
  }
  function upload(key: string, f: File) {
    agree(false)
    change((all) => Object.fromEntries(Object.entries(all).filter(([k]) => k !== key)))
    void run('登记快照', async () => {
      const d = await uploadFile(project, f, (n) => wait('上传 ' + n + '%'))
      replace(key, {
        id: d.id,
        name: d.name,
        sha: d.sha,
        header: d.sheets[0]?.header || 1,
        sheet: d.sheets[0]?.name || '',
        sheets: d.sheets,
      })
    })
  }
  function file(key: string, title: string, line: string, columns: string[]) {
    return (
      <InputFile
        key={key}
        title={title}
        tag={files[key]}
        load={(f) => upload(key, f)}
        set={(v) => replace(key, v)}
        busy={!!busy}
      >
        <small>{line}</small>
        <code>{columns.join('　')}</code>
      </InputFile>
    )
  }
  const controls = plan
    ? [
        ...plan.keys,
        ...plan.metrics.map((m) => m.field),
        ...(full ? plan.metrics.flatMap((m) => m.parts.map((t) => t.key)) : []),
      ]
    : []
  function launch() {
    if (!ready || !plan) return
    void run('核对来源、合计与分路', async () => {
      const pick = (k: string) => {
        const { id, sha, sheet, header } = files[k]
        return { id, sha, sheet, header }
      }
      const v = await call<CheckedBlend>('', {
        ...request,
        actor,
        full,
        role,
        basis,
        currency,
        confirmed: sure,
        token: plan.token,
        bindings: Object.fromEntries(plan.sources.map((s) => [s.alias, pick(s.alias)])),
        baseline: pick('baseline'),
      })
      list((old) =>
        [{ id: v.id, created: v.created, status: v.result.state }, ...old.filter((k) => k.id !== v.id)].slice(
          0,
          100,
        ),
      )
      show(v)
      agree(false)
    })
  }
  return (
    <Overlay
      title={
        <>
          <FlaskConical size={18} />
          组合核验 {busy && <Spinner />}
        </>
      }
      size="csp-overlay bck-overlay"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          {busy && <span role="status">{busy}…</span>}
          {error && (
            <span className="csp-error" role="alert">
              {error}
            </span>
          )}
          <button className="secondary" onClick={close} disabled={!!busy}>
            返回组合评审
          </button>
          {result ? (
            <>
              {can('analysis') && (
                <button className="secondary" onClick={requestAdvice} disabled={!!busy}>
                  <ListChecks size={14} />
                  整理核实问题
                </button>
              )}
              {can('internal') && (
                <button className="secondary" onClick={download} disabled={!!busy}>
                  <Download size={14} />
                  导出核验底稿
                </button>
              )}
              {able && (
                <button className="secondary" onClick={() => archive('')} disabled={!!busy}>
                  <RefreshCw size={14} />
                  另核样本
                </button>
              )}
              {can('accept') && result.current && result.result.citable && (
                <button className="primary" disabled={!!busy} onClick={() => useResult(result)}>
                  带入待评方案
                  <ArrowRight size={15} />
                </button>
              )}
            </>
          ) : (
            able &&
            (plan ? (
              <button className="primary" disabled={!!busy || !ready} onClick={launch}>
                试算并核验
              </button>
            ) : (
              <button className="primary" disabled={!!busy || !day} onClick={prepare}>
                核对样本列
                <ArrowRight size={15} />
              </button>
            ))
          )}
        </>
      }
    >
      <div className="csp-body" ref={root}>
        <div className="csp-toolbar">
          <b>
            {draft.pins.label || draft.pins.table}　·　{result ? '核验记录' : '评审前试算'}
          </b>
          <label>
            本场记录
            <select
              aria-label="组合核验记录"
              disabled={!!busy}
              value={result?.id || ''}
              onChange={(e) => archive(e.target.value)}
            >
              <option value="">{able ? '新建核验' : history.length ? '选择核验记录' : '暂无记录'}</option>
              {history.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.status} · {v.id.slice(0, 8)} · {formatTime(v.created)}
                </option>
              ))}
            </select>
          </label>
        </div>
        {result && advice && (
          <div className="csp-advice">
            <b>复核方向 · {advice.mode}</b>
            {advice.items.map((a) => (
              <p key={a.topic}>
                <strong>{a.topic}</strong>　{a.ask}
              </p>
            ))}
            <small>仅使用内置风险类别和计数决定追问次序。选列、单位与采纳仍由专家确认。</small>
          </div>
        )}
        {result ? (
          <Evidence v={result} />
        ) : !able ? (
          <div className="csp-tip">
            <ListChecks size={18} />
            <div>
              <b>{reason || '请从本场记录核实取数依据'}</b>
              <small>
                {!can('batch') ? '由有联调权限的同事选择取法并上传样本。' : ''}
                专家可以带入独立凭据核实通过的方案，随后逐项复核。
              </small>
            </div>
          </div>
        ) : (
          <>
            {!plan && (
              <div className="csp-tip">
                <FlaskConical size={19} />
                <div>
                  <b>正式采纳前，先排查错差抵消</b>
                  <small>
                    选定报告日，按本次方案生成空白凭据列。主表、属性、明细按已选的键和条件处理。核验保留统计及原件行号，不生成
                    Mapping 版本或正式联调产出。
                  </small>
                </div>
              </div>
            )}
            <div className="csp-form">
              <label>
                报告日
                <input
                  type="date"
                  aria-label="组合核验报告日"
                  value={day}
                  disabled={!!busy}
                  onChange={(e) => {
                    date(e.target.value)
                    set(undefined)
                    change({})
                    agree(false)
                  }}
                />
              </label>
              <label>
                对照性质
                <select
                  aria-label="组合对照性质"
                  value={role}
                  disabled={!!busy}
                  onChange={(e) => {
                    choose(e.target.value)
                    agree(false)
                  }}
                >
                  <option>独立凭据</option>
                  <option>历史报送</option>
                </select>
              </label>
              <label>
                核实范围
                <select
                  aria-label="组合核实范围"
                  value={full ? '分路' : '合计'}
                  disabled={!!busy}
                  onChange={(e) => {
                    range(e.target.value === '分路')
                    agree(false)
                  }}
                >
                  <option value="分路">合计与分路</option>
                  <option value="合计">仅合计</option>
                </select>
              </label>
              {plan && !plan.currency && (
                <label>
                  单一币种
                  <input
                    maxLength={3}
                    placeholder="如 CNY"
                    value={currency}
                    onChange={(e) => {
                      ccy(e.target.value.toUpperCase())
                      agree(false)
                    }}
                  />
                </label>
              )}
              {plan && (
                <label className="csp-wide">
                  样本依据
                  <input
                    value={basis}
                    aria-label="组合核验依据"
                    maxLength={160}
                    placeholder="抽样范围、授权位置及凭据编号"
                    onChange={(e) => {
                      edit(e.target.value)
                      agree(false)
                    }}
                  />
                </label>
              )}
            </div>
            {plan && (
              <>
                <div className="csp-lead">
                  <strong>
                    {plan.sources.length} 路样本 · {plan.metrics.length} 个组合字段
                  </strong>
                  <small>
                    {plan.pending} 个字段未纳入　CSV 单表 10 万条，Excel 每表 2.5 万行、100 列，合计 50 万条
                  </small>
                  {can('internal') && (
                    <button className="link" onClick={download} disabled={!!busy}>
                      <Download size={14} />
                      下载凭据模板
                    </button>
                  )}
                </div>
                <div className="csp-files">
                  {plan.sources.map((s) =>
                    file(
                      s.alias,
                      s.alias + ' · ' + s.system + ' / ' + s.physical,
                      s.role + ' · ' + (s.where || '整表'),
                      s.fields,
                    ),
                  )}
                </div>
                <div className="csp-files csp-ref">
                  {file(
                    'baseline',
                    role,
                    full
                      ? '按目标单位填写实际带符号贡献，各分路之和应等于合计。'
                      : '本次只核合计，不能判断是否存在分路抵消。',
                    controls,
                  )}
                </div>
                {!plan.currency && (
                  <p className="csp-alert">业务键没有币种。各文件需要同一币种，请先核实范围和换算。</p>
                )}
                <label className="csp-confirm">
                  <input type="checkbox" checked={sure} onChange={(e) => agree(e.target.checked)} />
                  已确认样本来源与授权、同日范围、币种、金额单位和凭据性质。核验仅供评审。
                </label>
              </>
            )}
          </>
        )}
      </div>
    </Overlay>
  )
}
