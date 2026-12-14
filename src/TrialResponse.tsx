import { useState } from 'react'
import { TrialRetest } from './TrialRetest'
import { ArrowUpRight, ClipboardCheck, Download, Info, Route, Upload } from 'lucide-react'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import {
  file,
  source,
  identity,
  type Act,
  type Call,
  type Study,
  type Proof,
  type Props,
  type Detail,
} from './deltas'
import { uploadFile } from './batch'
import './trial-response.css'

export type Reply = {
  name: string
  id: string
  sha: string
  short: boolean
  result: string
  decision: string
  blockers: string[]
  answers: { line: number; item: string; question: string; answer: string; receipt: string; sender: string }[]
}
export type Consent = { reviewer: string; team: boolean; receipt: string; revision: number }
type Patch = {
  merge: string
  assembly?: {
    target: string
    rows: number
    keys: string[]
    omitted: string[]
    parts: { scene: string; name: string; rows: number; changed: boolean; where: string }[]
  }
  decision: string
  base: number
  version: number
  original: number
  target: string
  scene: string
  book: string
  date: string
  receipt: string
  reviewer: string
  response: string
  result: string
  revision: number
  skippedScenes: number
  warnings: number
  token: string
  bindings: { name: string; source: string; sha: string }[]
  change: {
    sheet: string
    field: string
    before: string
    after: string
    line: number
    prior: string
    reference: string
    evidence: string
  }
}
export type Edition = Patch & {
  group?: string
  merged?: string
  siblings?: { id: string; scene: string; step: string; rows: number; state: string }[]
  run: string
  actor: string
  reason: string
  state: string
  step: string
}

function ReplyData({ t }: { t: Reply }) {
  return (
    <>
      <div className="tre-lead">
        <span>
          {t.short ? '业务答复表' : '内部核实单'} · {t.name}
        </span>
        <span title={t.sha}>原件 {t.sha.slice(0, 12)}</span>
        <span title={t.result}>试算 {t.result.slice(0, 12)}</span>
      </div>
      <div className={'tre-banner ' + (t.blockers.length ? 'tre-warning' : '')}>
        <b>{t.decision}</b>
        <span>
          {t.blockers.length
            ? t.blockers.join('。') + '。可保留本次答复，不能直接转版。'
            : '原问题与核实标识已匹配。请查验答复内容与凭据，改版须登记加工原因、数据复测和复核人意见。'}
        </span>
      </div>
      <div className="mt-scroll tre-table">
        <table className="mt-table">
          <thead>
            <tr>
              {['原表', '核实事项', '业务答复', '凭据位置', '答复人'].map((v) => (
                <th key={v}>{v}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {t.answers.map((a) => (
              <tr key={a.line}>
                <td>{a.line} 行</td>
                <td>
                  <b>{a.item}</b>
                  <small>{a.question}</small>
                </td>
                <td>{a.answer}</td>
                <td>{a.receipt}</td>
                <td>{a.sender}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}

export function ReplyRead({ t, remove }: { t?: Reply; remove?: () => void }) {
  const [open, show] = useState(false)
  const [warn, ask] = useState(false)
  if (!t) return null
  return (
    <div className="dml-saved tre-reply">
      <div className="dml-title">
        <ClipboardCheck size={15} />
        <b>取数补访 · {t.decision}</b>
        <span>{t.answers.length} 项答复</span>
        <small className={t.blockers.length ? 'st-risk' : ''}>
          {t.blockers.length ? t.blockers.length + ' 项不能转版的原因' : '核实标识已匹配'}
        </small>
        <span className="dl-gap" />
        <button className="link" aria-expanded={open} onClick={() => show(!open)}>
          {open ? '收起答复' : '查看补访答复'}
        </button>
        {remove && (
          <button className="link" onClick={() => ask(!warn)}>
            {warn ? '取消' : '解除补访答复'}
          </button>
        )}
      </div>
      {remove && warn && (
        <div className="dml-title">
          已保存版本及项目原件不受影响。
          <button className="link" onClick={remove}>
            确认解除补访答复
          </button>
        </div>
      )}
      {open && (
        <div className="tre-body">
          <ReplyData t={t} />
        </div>
      )}
    </div>
  )
}

export function TrialInterview({
  x,
  call,
  project,
  act,
  updateProof,
}: {
  x: Study
  call: Call
  project: string
  act: Act
  updateProof: (p: Proof) => void
}) {
  const { can } = useAccess()
  const [open, show] = useState(false)
  const [error, warn] = useState('')
  const [busy, lock] = useState(false)
  const [result, set] = useState<Proof>()
  const [ack, agree] = useState(false)
  const t = x.proof.trialTrace
  if (!t || !x.form.trialRef) return null
  const args = { ...source(x), form: x.form }
  if (x.form.trialReply)
    return (
      <ReplyRead
        t={x.proof.replyTrace}
        remove={() =>
          act(async () => {
            updateProof(await call<Proof>('trialRemoveReply', { ...args, confirmed: true }))
          })
        }
      />
    )
  if (!can('batch') && !can('internal')) return null
  async function request(fn: () => Promise<void>) {
    warn('')
    lock(true)
    try {
      await fn()
    } catch (e) {
      warn((e as Error).message)
    } finally {
      lock(false)
    }
  }
  const read = (f: File) => {
    agree(false)
    set(undefined)
    void request(async () => {
      if (!/\.xlsx$/i.test(f.name)) throw Error('请上传填好六项答复的 XLSX 工作簿')
      const doc = await uploadFile(project, f, () => {})
      set(await call<Proof>('trialIntake', { ...args, material: { id: doc.id, sha: doc.sha } }))
    })
  }
  const close = () => {
    if (!busy) show(false)
  }
  return (
    <>
      <div className="dml-title tre-entry">
        <small>补访 {t.owner} · 核实口径、反例及适用范围</small>
        <button
          className="secondary"
          onClick={() => {
            set(undefined)
            agree(false)
            warn('')
            show(true)
          }}
        >
          <ClipboardCheck size={15} />
          发起或回收补访
        </button>
      </div>
      {open && (
        <Overlay
          size="dl-pop tre-modal"
          title={
            <>
              <ClipboardCheck size={17} />
              取数补访 {busy && <Spinner />}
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
              <span className="dl-gap" />
              <button className="secondary" disabled={busy} onClick={close}>
                返回调查
              </button>
              {result && (
                <button
                  className="primary"
                  disabled={!ack || busy}
                  onClick={() => {
                    updateProof(result)
                    show(false)
                  }}
                >
                  带回六项答复
                </button>
              )}
            </>
          }
        >
          <div className="dl-body tre-body">
            <div className="tre-lead">
              <b>
                V{t.version} · {t.scene} · {t.target}
              </b>
              <span>
                {t.system} / {t.table}
              </span>
              <span>{t.date}</span>
              <span>核实标识 {t.config.result.slice(0, 12)}</span>
            </div>
            {!result && can('internal') && (
              <div className="tre-paths">
                <section>
                  <b>业务答复表</b>
                  <p>
                    两页，仅列取数定义、待核问题和标识。可供已获授权的业务岗独立填写。未列试算结论和明细金额。
                  </p>
                  <button
                    className="secondary"
                    disabled={busy}
                    onClick={() => request(() => file(project, 'trialQuestions', args))}
                  >
                    <Download size={14} />
                    下载业务答复表
                  </button>
                </section>
                <section>
                  <b>项目内部核实单</b>
                  <p>包含业务键、送测行与原始试算金额。用于项目组复核原件，限项目内授权人员查阅。</p>
                  <button
                    className="secondary"
                    disabled={busy}
                    onClick={() => request(() => file(project, 'trialReviewSheet', args))}
                  >
                    <Download size={14} />
                    下载内部核实单
                  </button>
                </section>
              </div>
            )}
            {can('batch') && (
              <div className="tre-upload">
                <ClipboardCheck size={17} />
                <div>
                  <b>{result ? '更换答复' : '回收补访答复'}</b>
                  <small>
                    选择任一种原表。只填「补访答复」C 至 E
                    列，末行填一项处理意见。文件上传后保留在项目材料库。
                  </small>
                </div>
                <label className="secondary mt-file">
                  <Upload size={14} />
                  选择答复表
                  <input
                    aria-label="上传补访答复"
                    type="file"
                    accept=".xlsx"
                    disabled={busy}
                    onChange={(e) => {
                      const f = e.target.files?.[0]
                      e.target.value = ''
                      if (f) read(f)
                    }}
                  />
                </label>
              </div>
            )}
            {result?.replyTrace && (
              <>
                <ReplyData t={result.replyTrace} />
                {result.high && <p className="mt-alert">发现需要专项核查的线索，请先核对事实与授权。</p>}
                <label className="mt-check">
                  <input type="checkbox" checked={ack} onChange={(e) => agree(e.target.checked)} />
                  已核对岗位、凭据位置和处理意见。带回后请保存调查草稿，不会自动改版。
                </label>
              </>
            )}
          </div>
        </Overlay>
      )}
    </>
  )
}

export function Transfer({
  d,
  call,
  props,
  reload,
}: {
  d: Detail
  call: Call
  props: Props
  reload: () => void
}) {
  const { can } = useAccess()
  const [open, show] = useState(false)
  const [plan, set] = useState<Patch>()
  const [error, warn] = useState('')
  const [busy, wait] = useState(false)
  const [note, write] = useState('')
  const [confirm, agree] = useState(false)
  const auth = d.trialApproval
  const live = d.trialEdition
  const row = d.record
  const current = d.revision === row.current && row.state === '待验证'
  const done = auth && live?.revision === auth.revision
  if (!auth && !live) return null
  async function submit(save: boolean) {
    wait(true)
    warn('')
    try {
      if (!save) {
        write('')
        agree(false)
        set(undefined)
        show(true)
        set(await call<Patch>('trialPatch', identity(row)))
      } else {
        const receipt = await call<Edition>('trialApply', {
          ...identity(row),
          token: plan?.token,
          confirmed: confirm,
          reason: note,
        })
        show(false)
        props.message('已归档 V' + receipt.version + '，已按原快照提交联调。请核对输出并正式复测。')
        reload()
        void props.refresh().catch((e: Error) => props.message(e.message))
      }
    } catch (e) {
      warn((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const close = () => {
    if (!busy) show(false)
  }
  return (
    <div className="tre-body">
      {auth && (
        <div className="tre-banner">
          <ClipboardCheck size={17} />
          <div>
            <b>
              R{auth.revision} 转版核实 · {auth.reviewer}
            </b>
            <small>
              {auth.receipt}　·　{auth.team ? '团队独立复核' : '单机记录，身份未经团队认证'}
            </small>
          </div>
          {current && !done && can('mapping') && can('batch') && (
            <button className="secondary" onClick={() => submit(false)}>
              <Route size={15} />
              预检补访转版
            </button>
          )}
        </div>
      )}
      {live && (
        <div className="tre-banner">
          <div>
            <b>
              R{live.revision} 已转 Mapping V{live.version} · {live.target}
            </b>
            <small>
              {live.change.sheet} 第 {live.change.line} 行 · {live.change.before} → {live.change.after} ·{' '}
              {live.actor}
            </small>
            <small>
              {live.reason} · {live.step}。
              {live.assembly
                ? '原组 ' + live.assembly.parts.length + ' 场均按冻结快照联调，核对主键和覆盖后再合并送测。'
                : live.merge
                  ? '原调查含多个场景。请重新联调其余场景，合并核实后再送测。'
                  : '请核对联调结果，再按原交付批次进行复测。'}
            </small>
          </div>
          <button className="secondary" onClick={() => props.extract(live.run)}>
            查看改版联调
            <ArrowUpRight size={15} />
          </button>
        </div>
      )}
      {live && (!live.merge || live.assembly) && (
        <TrialRetest {...{ d, call, props, reload, live, current }} />
      )}
      {open && (
        <Overlay
          size="dl-pop tre-modal"
          title={
            <>
              <Route size={17} />
              补访转版预检 {busy && <Spinner />}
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
              <span className="dl-gap" />
              <button className="secondary" onClick={close} disabled={busy}>
                返回调查
              </button>
              {plan && (
                <button
                  className="primary"
                  disabled={busy || !note.trim() || !confirm}
                  onClick={() => submit(true)}
                >
                  归档 V{plan.version} 并联调
                </button>
              )}
            </>
          }
        >
          <div className="dl-body tre-body">
            {!plan && busy && <span role="status">正在检查答复、版本和绑定快照，重新核实试算…</span>}
            {!plan && error && <p>调查和工作簿未改动。请核对当前版本与原始依据。</p>}
            {plan && (
              <>
                <div className="tre-lead">
                  <b>
                    {plan.book} · V{plan.base} → V{plan.version}
                  </b>
                  <span>{plan.date}</span>
                  <span>
                    试算 V{plan.original} · {plan.scene}
                  </span>
                  <span>目标 {plan.target}</span>
                </div>
                {plan.original !== plan.base && (
                  <p className="mt-caution">
                    项目另有更新，已核实本场景取法及相关定义保持不变。新版本基于 V{plan.base}。
                  </p>
                )}
                <div className="tre-banner">
                  <b>{plan.decision}</b>
                  <span>
                    {plan.reviewer} · {plan.receipt}
                  </span>
                  <span>保留其他 {plan.skippedScenes} 个场景</span>
                </div>
                <div className="mt-scroll tre-table">
                  <table className="mt-table">
                    <thead>
                      <tr>
                        {['工作表与列', '所在行', '转版前', '转版后'].map((v) => (
                          <th key={v}>{v}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      <tr>
                        <td>
                          {plan.change.sheet} · {plan.change.field}
                        </td>
                        <td>{plan.change.line}</td>
                        <td>{plan.change.before}</td>
                        <td>
                          <b>{plan.change.after}</b>
                        </td>
                      </tr>
                      <tr>
                        <td>
                          {plan.change.sheet} · {plan.change.evidence}
                        </td>
                        <td>{plan.change.line}</td>
                        <td>{plan.change.prior || '原为空'}</td>
                        <td>{plan.change.reference}</td>
                      </tr>
                    </tbody>
                  </table>
                </div>
                <details open className="tre-bindings">
                  <summary>原联调绑定 · {plan.bindings.length} 张源表</summary>
                  {plan.bindings.map((s) => (
                    <div key={s.source}>
                      <b>{s.source}</b>
                      <span>{s.name}</span>
                      <code title={s.sha}>{s.sha.slice(0, 16)}</code>
                    </div>
                  ))}
                </details>
                {plan.assembly && (
                  <details className="tre-paths-list" open>
                    <summary>
                      按原组合重新联调 {plan.assembly.parts.length} 个场景 · 合计 {plan.assembly.rows} 行
                    </summary>
                    <small>本次仅改一处分支。其余分支按原取法、原绑定重跑，合并前核实主键和覆盖。</small>
                    {plan.assembly.parts.map((v) => (
                      <p key={v.scene}>
                        <b>
                          {v.scene} · {v.name}
                        </b>
                        　{v.rows} 行 · {v.changed ? '改版' : '保持取法'}　{v.where}
                      </p>
                    ))}
                    {plan.assembly.omitted.length > 0 && (
                      <small>原组未纳入的场景　{plan.assembly.omitted.join('、')}</small>
                    )}
                  </details>
                )}
                {plan.merge && !plan.assembly && (
                  <p className="mt-alert">
                    本次只重跑修改的场景。原调查来自跨场景合并，请重新联调其余场景，核实合并范围后送测。
                  </p>
                )}
                {!!plan.warnings && (
                  <small className="st-risk">编译有 {plan.warnings} 条提示，仍需在 ETL 工作区复核。</small>
                )}
                <label className="st-line">
                  改版说明
                  <input
                    aria-label="改版说明"
                    maxLength={90}
                    value={note}
                    disabled={busy}
                    placeholder="说明已核准的取法、变更边界或复测要求"
                    onChange={(e) => {
                      write(e.target.value)
                      agree(false)
                    }}
                  />
                </label>
                <p className="tre-notice">
                  <Info size={16} />
                  本次只归档这一处取法及其依据，重跑所列场景。请留存其他窗口未保存的修改。不会自动签收交付批次或关闭调查。
                </p>
                <label className="mt-check">
                  <input
                    type="checkbox"
                    disabled={busy}
                    checked={confirm}
                    onChange={(e) => agree(e.target.checked)}
                  />
                  已核对业务答复、取数位置、报告日和原快照使用授权，同意归档新版本并联调。
                </label>
              </>
            )}
          </div>
        </Overlay>
      )}
    </div>
  )
}
