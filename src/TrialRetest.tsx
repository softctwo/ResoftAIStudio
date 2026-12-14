import { Merge } from './ExtractMerge'
import { useState } from 'react'
import { ArrowUpRight, CheckCircle2, FileCheck2, RefreshCw, Upload } from 'lucide-react'
import { amount, keyLabel, uploadFile } from './batch'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { identity, type Call, type Detail, type Props } from './deltas'
import type { Edition } from './TrialResponse'
import './trial-retest.css'

type Document = { id: string; name: string; sha: string }
type Pair = { left: string; right: string }
type Phase = 'original' | 'correction'
type Plan = {
  branchCount: number
  revision: number
  phase: Phase
  version: number
  scene: string
  target: string
  date: string
  left: Document
  right: Document
  previous: Document
  rows: number
  selected: number
  demo: boolean
  keys: Pair[]
  units: Pair
  value: Pair
  tolerance: string
  token: string
  authorization?: string
  impact?: {
    rows: number
    unchanged: number
    adjustments: {
      ref: string
      before: string
      after: string
      currency: string
      original: number
      line: number
    }[]
  }
}
export type TestReceipt = Plan & {
  batch: string
  state: string
  step: string
  diff: number | null
  edition: number
  actor: string
  reason: string
}
type Input = { d: Detail; call: Call; live: Edition; props: Props; current: boolean; reload: () => void }
const phaseName = (p: Phase) => (p === 'original' ? '原基准复测' : '更正基准复测')
const pending = (s: string) => ['queued', 'running', 'stopping'].includes(s)

function FileLine({ title, file }: { title: string; file: Document }) {
  return (
    <div className="trt-file">
      <span>{title}</span>
      <b>{file.name}</b>
      <code title={file.sha}>{file.sha.slice(0, 16)}</code>
    </div>
  )
}
function Scope({ plan, d }: { plan: Plan; d: Detail }) {
  const impact = plan.impact
  return (
    <>
      <div className="tre-lead">
        <b>
          V{plan.version} · {plan.scene} / {plan.target}
        </b>
        <span>
          {plan.date}　{plan.demo ? '合成演练' : '项目材料'}
        </span>
      </div>
      <div className="trt-files">
        <FileLine title="改版产出" file={plan.left} />
        {impact && <FileLine title="保留原件" file={plan.previous} />}
        <FileLine title={impact ? '更正基准' : '原始基准'} file={plan.right} />
      </div>
      <div className="trt-grid">
        <div>
          <b>{plan.rows.toLocaleString()} 行</b>
          <small>全量产出 · 调查 {plan.selected} 项</small>
        </div>
        <div>
          <b>{plan.keys.length} 列</b>
          <small>原业务键 · 金额容差 {amount(plan.tolerance)} 元</small>
        </div>
        <div>
          <b>
            {plan.value.left} → {plan.value.right}
          </b>
          <small>
            原金额单位　{plan.units.left} / {plan.units.right}
          </small>
        </div>
      </div>
      <small>
        业务键　{plan.keys.map((k) => (k.left === k.right ? k.left : k.left + ' → ' + k.right)).join('　·　')}
      </small>
      {impact ? (
        <>
          <div className="tre-banner">
            <CheckCircle2 size={17} />
            <div>
              <b>
                更正 {impact.adjustments.length} 笔 · 其余 {impact.unchanged.toLocaleString()} 行不变
              </b>
              <small>
                核对历史 {impact.rows.toLocaleString()} 行，未增删业务键。更正后金额逐笔符合独立复算。
              </small>
            </div>
          </div>
          <div className="trt-table">
            <table>
              <thead>
                <tr>
                  <th>业务键</th>
                  <th>原行 → 新行</th>
                  <th>原历史金额</th>
                  <th>更正金额</th>
                </tr>
              </thead>
              <tbody>
                {impact.adjustments.map((a) => (
                  <tr key={a.ref}>
                    <td>{keyLabel(d.facts.items.find((v) => v.ref === a.ref)?.key || [])}</td>
                    <td>
                      {a.original} → {a.line}
                    </td>
                    <td>{amount(a.before)}</td>
                    <td className="trt-ok">{amount(a.after)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <small>更正凭据　{plan.authorization}</small>
        </>
      ) : (
        <div className="tre-banner">
          <FileCheck2 size={17} />
          <div>
            <b>
              {plan.branchCount > 1
                ? plan.branchCount + ' 场合并核对通过，改版分支与试算一致，其余分支保持原输出'
                : '改版文件与核准试算的完整输出一致'}
            </b>
            <small>沿用原历史材料、业务键、日期、金额单位、容差和规则。复测将保留原批次。</small>
          </div>
        </div>
      )}
    </>
  )
}
function Trace({ d, rows }: { d: Detail; rows: TestReceipt[] }) {
  const first = rows.find((r) => r.phase === 'original' && r.state === 'ready')
  const original = d.later?.id === first?.batch ? d.later : undefined
  const corrected = d.verification?.later?.replacement ? d.verification.later : d.trialCorrection
  if (!original || !original.items.length) return null
  return (
    <>
      <div className="tre-lead">
        <b>逐笔核实 · {original.items.length} 项</b>
        <small>按业务键定位，金额已按各币种折算至元</small>
      </div>
      <div className="trt-table">
        <table>
          <thead>
            <tr>
              <th>业务键</th>
              <th>改版前</th>
              <th>改版后</th>
              <th>独立复算</th>
              <th>原历史</th>
              {corrected && <th>更正后</th>}
              <th>调查项</th>
            </tr>
          </thead>
          <tbody>
            {d.facts.items.map((f) => {
              const a = original.items.find((v) => v.ref === f.ref)
              const b = corrected?.items.find((v) => v.ref === f.ref)
              const status = (b || a)?.state
              return (
                <tr key={f.ref}>
                  <td>{keyLabel(f.key)}</td>
                  <td>{amount(f.lv)}</td>
                  <td className={a?.lv !== f.lv ? 'trt-ok' : ''}>{amount(a?.lv ?? null)}</td>
                  <td>{amount(a?.expected ?? null)}</td>
                  <td className={a?.state !== '未再检出' ? 'trt-warn' : ''}>{amount(f.rv)}</td>
                  {corrected && <td className={a?.rv !== b?.rv ? 'trt-ok' : ''}>{amount(b?.rv ?? null)}</td>}
                  <td className={status === '未再检出' ? 'trt-ok' : 'trt-warn'}>{status || '待核实'}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </>
  )
}

export function TrialRetest({ d, props, call, reload, current, live }: Input) {
  const { can } = useAccess()
  const [open, show] = useState(false)
  const [merging, merge] = useState(false)
  const [plan, update] = useState<Plan>()
  const [file, attach] = useState<Document>()
  const [authorization, enter] = useState('')
  const [busy, set] = useState('')
  const [error, warn] = useState('')
  const [yes, agree] = useState(false)
  const [note, write] = useState('')
  const steps = d.trialRetests?.filter((v) => v.revision === live.revision) || []
  const active = steps.filter((v) => !['cancelled', 'failed'].includes(v.state))
  const waiting =
    pending(live.state) ||
    live.siblings?.some((r) => pending(r.state)) ||
    active.some((v) => pending(v.state))
  const authorized = d.proof.form.route === '更正基准复测'
  const fix = active.length === 1 && authorized
  const phase = fix ? 'correction' : 'original'
  const label = phaseName(phase)
  const available = current && live.revision === d.revision
  const action =
    available &&
    (!live.assembly || live.merged) &&
    can('batch') &&
    live.state === 'ready' &&
    !waiting &&
    (fix || !active.length)
  if (!steps.length && !available) return null
  function reset() {
    warn('')
    update(undefined)
    agree(false)
    write('')
  }
  async function upload(f: File) {
    reset()
    attach(undefined)
    set('正在登记材料')
    try {
      attach(await uploadFile(props.project, f, (n) => set('上传更正材料 ' + n + '%')))
    } catch (e) {
      warn((e as Error).message)
    } finally {
      set('')
    }
  }
  async function check(save: boolean) {
    set(save ? '正在提交复测' : '正在核实完整输出和历史材料')
    warn('')
    const args = {
      ...identity(d.record),
      phase,
      ...(fix ? { right: file && { id: file.id, sha: file.sha }, authorization } : {}),
    }
    try {
      if (save) {
        await call<TestReceipt>('trialRetest', { ...args, reason: note, confirmed: yes, token: plan?.token })
        show(false)
        reset()
        attach(undefined)
        enter('')
        props.message(label + '已排队，完成后请查看调查项和全批差异。')
        reload()
        void props.refresh().catch((e: Error) => props.message(e.message))
      } else {
        update(await call<Plan>('trialRetestPlan', args))
      }
    } catch (e) {
      warn((e as Error).message)
    } finally {
      set('')
    }
  }
  function begin() {
    reset()
    show(true)
    if (!fix) void check(false)
  }
  const close = () => {
    if (!busy) show(false)
  }
  return (
    <section className="trt-main">
      <div className="trt-title">
        <b>转版复测</b>
        <small>{authorized ? '先核对原历史，再验证获准更正' : '保留原历史及核对口径'}</small>
        {available && (
          <button className="link" onClick={reload}>
            <RefreshCw size={14} />
            刷新复测状态
          </button>
        )}
      </div>
      {live.assembly && live.siblings && (
        <div className="trt-group">
          <div className="trt-title">
            <b>核实原组合 · {live.assembly.target}</b>
            <small>
              {live.siblings.filter((v) => v.state === 'ready').length} / {live.siblings.length} 场通过　·　原{' '}
              {live.assembly.rows} 行　·　{live.assembly.keys.join(' + ')}
            </small>
            {available && live.siblings.every((r) => r.state === 'ready') && can('batch') && (
              <button className="secondary" onClick={() => merge(true)}>
                {live.merged ? '查看合并依据' : '核实整组并合并送测'}
              </button>
            )}
          </div>
          {live.siblings.map((v) => (
            <div className="trt-event" key={v.id}>
              <b>{v.scene}</b>
              <div>
                {live.run === v.id ? '按核准取法' : '保持原取法'} · {v.step}
              </div>
              <button className="link" onClick={() => props.extract(v.id)}>
                查看分支
                <ArrowUpRight size={13} />
              </button>
            </div>
          ))}
          {merging && (
            <Merge
              project={props.project}
              group={live.group}
              target={live.assembly.target}
              actions={{ actor: props.actor, investigation: true }}
              back={() => {
                merge(false)
                reload()
              }}
            />
          )}
        </div>
      )}
      {steps.map((r) => (
        <div className="trt-event" key={r.batch}>
          <b>{phaseName(r.phase)}</b>
          <div>
            <span>
              {r.right.name}　·　{r.actor}
            </span>
            <small>
              {r.authorization && r.authorization + '　·　'}
              {r.reason}
            </small>
          </div>
          {r.state === 'ready' ? (
            <strong className={r.diff ? 'trt-warn' : 'trt-ok'}>全批 {r.diff} 笔差异</strong>
          ) : (
            <span>{r.step}</span>
          )}
          <button className="link" onClick={() => props.batch(r.batch)}>
            打开批次
            <ArrowUpRight size={14} />
          </button>
        </div>
      ))}
      <Trace d={d} rows={steps} />
      {waiting && <small role="status">联调或复测正在执行，完成后请刷新复测状态。</small>}
      {action && (
        <div className="trt-next">
          <small>
            {fix
              ? '仅接收独立历史更正文件。原历史和首轮复测均保留。'
              : '先核对实际产出与核准试算，再使用原基准复测全部记录。'}
          </small>
          <button className="secondary" onClick={begin}>
            <FileCheck2 size={15} />
            {fix ? '核对更正材料' : '预检原基准复测'}
          </button>
        </div>
      )}
      {open && (
        <Overlay
          size="dl-pop tre-modal"
          title={
            <>
              <FileCheck2 size={17} />
              {label} · 提交前核对 {busy && <Spinner />}
            </>
          }
          onClose={close}
          footer={
            <>
              {error && (
                <span className="form-error" role="alert">
                  {error}
                </span>
              )}
              <button className="secondary" disabled={!!busy} onClick={close}>
                取消
              </button>
              {plan && fix && (
                <button className="secondary" onClick={reset} disabled={!!busy}>
                  调整材料
                </button>
              )}
              {plan ? (
                <button
                  className="primary"
                  disabled={!!busy || !yes || !note.trim()}
                  onClick={() => check(true)}
                >
                  提交{label}
                </button>
              ) : (
                fix && (
                  <button
                    className="primary"
                    disabled={!!busy || !file || !authorization.trim()}
                    onClick={() => check(false)}
                  >
                    预检更正范围
                  </button>
                )
              )}
            </>
          }
        >
          <div className="dl-body tre-body">
            {busy && <p role="status">{busy}…</p>}
            {fix && !plan && (
              <>
                <div className="tre-banner tre-warning">
                  <FileCheck2 size={18} />
                  <div>
                    <b>上传获准更正的完整历史文件</b>
                    <small>
                      保留原表头、表页、分隔符和其他字段。可重新排序。仅接受本次调查中已独立复算的金额更正。
                    </small>
                  </div>
                </div>
                <div className="tre-upload">
                  <label className="secondary mt-file">
                    <Upload size={15} />
                    {file ? '更换历史文件' : '选择历史文件'}
                    <input
                      type="file"
                      accept=".csv,.tsv,.txt,.dat,.xlsx"
                      aria-label="上传获准更正"
                      disabled={!!busy}
                      onChange={(e) => {
                        const v = e.target.files?.[0]
                        e.target.value = ''
                        if (v) void upload(v)
                      }}
                    />
                  </label>
                  {file ? <b>{file.name}</b> : <small>上传后将留存为本项目材料</small>}
                </div>
                <label className="st-line">
                  历史更正依据
                  <input
                    aria-label="历史更正依据"
                    value={authorization}
                    disabled={!!busy}
                    maxLength={240}
                    placeholder="批准件、受理回执或归档位置"
                    onChange={(e) => enter(e.target.value)}
                  />
                </label>
                <small>系统仅核对数据和已登记凭据。须由授权人员确认文件来源与更正手续。</small>
              </>
            )}
            {plan && (
              <>
                <Scope {...{ plan, d }} />
                <label className="st-line">
                  复测说明
                  <input
                    value={note}
                    aria-label="复测说明"
                    placeholder="本次复测依据及需重点核实的变化"
                    maxLength={120}
                    disabled={!!busy}
                    onChange={(e) => write(e.target.value)}
                  />
                </label>
                <label className="mt-check">
                  <input
                    type="checkbox"
                    disabled={!!busy}
                    checked={yes}
                    onChange={(e) => agree(e.target.checked)}
                  />
                  已核对材料、业务键和复测范围。复测后仍须独立验证。
                </label>
              </>
            )}
          </div>
        </Overlay>
      )}
    </section>
  )
}
