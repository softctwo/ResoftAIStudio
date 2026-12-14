import { ReplyRead, Transfer } from './TrialResponse'
import { QualityOrigin, QualityRetest } from './DeltaQuality'
import { ReplayEvidence } from './ReplayEvidence'
import { MappingEvidence } from './MappingEvidence'
import FieldEvidence from './FieldEvidence'
import { Reuse } from './DeltaReuse'
import type { ArchiveAccess } from './DeltaRollup'
import { UsedSources } from './DeltaLookup'
import { PartsView } from './DeltaParts'
import { useState } from 'react'
import {
  ArrowLeft,
  ArrowUpRight,
  CheckCircle2,
  ClipboardList,
  FileSpreadsheet,
  FileText,
  History,
  Search,
} from 'lucide-react'
import { useAccess } from './Access'
import { formatTime } from './domain'
import { keyLabel } from './batch'
import {
  abbreviated,
  canEdit,
  file,
  identity,
  pending,
  type Workspace,
  type Call,
  type Props,
  type Act,
  type Header,
  type Later,
  type Detail,
  type Archive,
  type Snapshot,
} from './deltas'
import { TrialEvidence } from './TrialContributions'
import { RowValues, Decomposition, Totals } from './DeltaRecalc'
export function Badge({ v }: { v: string }) {
  return (
    <span className={'rb-tag ' + (v === '已验证' ? 'positive' : pending(v) || v === '待验证' ? 'warn' : '')}>
      {v}
    </span>
  )
}
export function Register({
  db,
  open,
  act,
  call,
  filter,
  clear,
}: {
  db: Workspace
  open: (id: string) => void
  act: Act
  call: Call
  filter: { ticket?: string; family?: string }
  clear: () => void
}) {
  const [q, search] = useState(''),
    [state, select] = useState(''),
    [rows, show] = useState<Archive>(db)
  function find(v = state) {
    act(async () => show(await call<Archive>('list', { q, state: v, ...filter })))
  }
  return (
    <div className="mt-card">
      <header className="mt-card-head">
        <h2>
          <ClipboardList size={17} />
          {filter.ticket ? '关联工单调查' : filter.family ? '同系列调查' : '全部调查'} · {rows.total}
        </h2>
        <div className="mt-opts">
          {(filter.ticket || filter.family) && (
            <button className="link" onClick={clear}>
              取消关联筛选
            </button>
          )}
          <label className="mt-search">
            <Search size={14} />
            <input
              type="search"
              maxLength={96}
              value={q}
              onChange={(e) => search(e.target.value)}
              placeholder="编号、批次、原因或责任人"
              onKeyDown={(e) => {
                if (e.key === 'Enter') find()
              }}
            />
          </label>
          <select
            aria-label="调查状态"
            value={state}
            onChange={(e) => {
              select(e.target.value)
              find(e.target.value)
            }}
          >
            <option value="">全部状态</option>
            {['待办理', ...db.states].map((v) => (
              <option key={v}>{v}</option>
            ))}
          </select>
          <button className="secondary" onClick={() => find()}>
            查询
          </button>
        </div>
      </header>
      <div className="dt-origin">
        <span>
          <b>待办理 {rows.active}</b>待复核 {rows.reviews}　含专项核查 {rows.high}
        </span>
        <small>已提报且未验证的调查会暂停关联问题关闭与批次签收。</small>
      </div>
      {rows.total ? (
        <div className="mt-scroll">
          <table className="mt-table dt-register">
            <thead>
              <tr>
                {['主题与编号', '核对批次', '原因', '状态', '整改责任', '更新时间', ''].map((v) => (
                  <th key={v}>{v}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.items.map((r) => (
                <tr key={r.id}>
                  <td>
                    <button className="link" onClick={() => open(r.id)}>
                      {r.title}
                    </button>
                    <small>
                      {abbreviated(r.id)} · R{r.current} · {r.size} 项
                    </small>
                  </td>
                  <td>
                    {r.demo ? '演练 · ' : ''}
                    {r.batch}
                    <small>V{r.batchRevision}</small>
                  </td>
                  <td>{r.causes.join('、') || '未明确'}</td>
                  <td>
                    <Badge v={r.state} />
                    {!!r.high && <small className="rb-flag">专项核查</small>}
                  </td>
                  <td>
                    {r.owner || '待指派'}
                    <small>{r.due}</small>
                  </td>
                  <td>
                    {formatTime(r.updated)}
                    <small>{r.actor}</small>
                  </td>
                  <td>
                    <button className="link" onClick={() => open(r.id)}>
                      查看
                      <ArrowUpRight size={13} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="mt-empty">当前筛选范围尚无调查记录</p>
      )}
      {rows.total > rows.items.length && (
        <small>仅显示前 {rows.items.length} 份，可按编号或批次缩小范围。</small>
      )}
    </div>
  )
}
export function Summary({ d, audit }: { d: Snapshot; audit?: ArchiveAccess }) {
  const v = d.proof.form
  return (
    <section className="mt-card">
      <header className="mt-card-head">
        <h2>
          <FileText size={17} />
          归因与处置依据
        </h2>
        <small>
          {v.owner || '待指派'} · {v.due || '未定计划'}
        </small>
      </header>
      <QualityOrigin info={d.facts.run.quality} />
      <MappingEvidence data={d.proof.mapTrace} />
      <TrialEvidence t={d.proof.trialTrace} />
      <ReplyRead t={d.proof.replyTrace} />
      <ReplayEvidence t={d.proof.replayTrace} />
      <FieldEvidence trace={d.proof.fieldTrace} facts={d.facts} />
      <UsedSources facts={d.facts} entries={d.proof.matches} audit={audit} />
      <PartsView d={d} />
      <div className="dt-origin">
        <span>{v.causes.join(' / ') || '原因待核实'}</span>
        <b>{v.route}</b>
      </div>
      {v.risk !== '未涉及' && <p className="mt-caution">编制时的人工调整核查 · {v.risk}</p>}
      <dl className="dt-lines">
        {[
          ['结论与影响', v.finding],
          ['调整事实', v.adjustment],
          ['审批依据', v.approval],
          ['编制时待核线索', v.riskNote],
          ['处置措施', v.action],
          ['台账控制', v.control],
          ['复测条件', v.retest],
        ].map(
          ([title, body]) =>
            body && (
              <div key={title}>
                <dt>{title}</dt>
                <dd>{body}</dd>
              </div>
            ),
        )}
      </dl>
      {!!v.references.length && (
        <div className="mt-scroll">
          <table className="mt-table">
            <thead>
              <tr>
                {['依据类别', '凭证或位置', '说明', '项目材料'].map((k) => (
                  <th key={k}>{k}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {v.references.map((r, i) => (
                <tr key={i}>
                  <td>{r.kind}</td>
                  <td>{r.reference}</td>
                  <td>{r.note || '—'}</td>
                  <td>
                    {r.name || '外部存放'}
                    <small>{r.sha}</small>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!!d.proof.alerts.length && (
        <div className="mt-caution">
          {d.proof.alerts.map((v) => (
            <p key={v}>{v}</p>
          ))}
        </div>
      )}
    </section>
  )
}
const actions: Record<string, string> = {
  approve: '通过复核',
  reject: '退回补证',
  withdraw: '撤回',
  verify: '验证处置',
  void: '作废',
}
type Review = {
  props: Props
  d: Detail
  act: Act
  call: Call
  team: boolean
  close: () => void
  open: (id: string, n?: number) => void
  edit: () => void
  finish: (r: Header) => Promise<void>
}
export function Review({ props, d, act, call, team, close, open, edit, finish }: Review) {
  const { can } = useAccess()
  const { record: r, facts, proof } = d,
    event = d.history.find((v) => v.revision === d.revision)!
  const now = d.revision === r.current
  const [step, choose] = useState(''),
    [note, write] = useState(''),
    [receipt, enter] = useState(''),
    [yes, agree] = useState(false),
    [idx, select] = useState(0)
  const [allowTrial, allow] = useState(false)
  const [changeReceipt, authorize] = useState('')
  const [replacement, replace] = useState<Later>()
  const canJudge = can('accept') && d.independent
  const canCancel = can('issue') && (r.control ? canJudge : r.mine)
  const ops =
    now && !['已作废', '已验证'].includes(r.state)
      ? [
          ...(pending(r.state)
            ? canJudge
              ? ['approve', 'reject']
              : r.mine && can('issue')
                ? ['withdraw']
                : []
            : []),
          ...(r.state === '待验证' && canJudge ? ['verify', 'reject'] : []),
          ...(canCancel ? ['void'] : []),
        ]
      : []
  const route = proof.form.route
  const linked = d.trialEdition?.revision === d.revision && (!d.trialEdition.merge || d.trialEdition.assembly)
  const direct = d.trialRetests?.find(
    (v) => v.revision === d.revision && v.phase === 'original' && v.state === 'ready',
  )
  const later = d.verification
    ? d.verification.later
    : route === '更正基准复测'
      ? linked
        ? d.trialCorrection
        : replacement
      : linked && direct?.batch !== d.later?.id
        ? null
        : d.later
  const needReceipt =
    (step === 'void' && !!r.control) ||
    (['verify', 'approve'].includes(step) && !!r.high) ||
    (step === 'verify' && route !== '同批复测')
  const checks = ['更正基准复测', '同批复测'].includes(route)
  function switchTo(v: string) {
    choose(step === v ? '' : v)
    allow(false)
    authorize('')
    write('')
    enter('')
    agree(false)
  }
  async function send() {
    const row = await call<Header>(step, {
      ...identity(r),
      note,
      receipt,
      confirmed: yes,
      allowTrial: step === 'approve' && allowTrial,
      changeReceipt: allowTrial ? changeReceipt : undefined,
      retest: later?.id,
      sha: later?.sha,
      qualityToken: later?.quality?.token,
    })
    await finish(row)
  }
  return (
    <>
      <div className="mt-card">
        <header className="mt-card-head">
          <div className="mt-opts">
            <button className="link" onClick={close}>
              <ArrowLeft size={14} />
              调查列表
            </button>
            <select
              aria-label="调查版本"
              value={d.revision}
              onChange={(e) => open(r.id, Number(e.target.value))}
            >
              {d.history.map((h) => (
                <option key={h.revision} value={h.revision}>
                  R{h.revision} · {h.state} · {h.actor}
                </option>
              ))}
            </select>
          </div>
          <div className="mt-opts">
            <Reuse d={d} props={props} call={call} />
            {can('internal') &&
              ['excel', 'word'].map((k, i) => (
                <button
                  key={k}
                  className="secondary"
                  onClick={() => act(() => file(props.project, k, { id: r.id, revision: d.revision }))}
                >
                  {i ? <FileText size={14} /> : <FileSpreadsheet size={14} />}
                  {i ? '调查说明' : '调查底稿'}
                </button>
              ))}
            {proof.form.causes.includes('手工台账缺口') && (
              <>
                <button className="secondary" onClick={() => props.ledger({ filter: r.id })}>
                  关联台账
                </button>
                {now && can('batch') && r.state !== '已作废' && (
                  <button
                    className="primary"
                    onClick={() => props.ledger({ inquiry: { id: r.id, revision: d.revision } })}
                  >
                    建补录台账
                  </button>
                )}
              </>
            )}
            {now && canEdit(r) && can('issue') && (
              <button className="primary" onClick={edit}>
                继续调查
              </button>
            )}
          </div>
        </header>
        <div className="mt-subhead">
          <h2>
            {proof.form.title} <Badge v={event.state} />
          </h2>
          <small>
            {abbreviated(r.id)} · {event.actor} · {formatTime(event.created)}
          </small>
        </div>
        <div className="mt-subhead">
          <p>
            {facts.run.demo ? '演练 · ' : ''}
            {facts.run.name} V{facts.run.revision}　{facts.run.date}　{facts.run.grain}
          </p>
          <button className="link" onClick={() => props.batch(r.run)}>
            打开原批次
            <ArrowUpRight size={14} />
          </button>
        </div>
        {!now && <p className="mt-caution">正在查看调查历史版本。工单进度和可用复测信息按当前状态显示。</p>}
        {!!r.high && (
          <p className="mt-alert">
            含待核查或已核查的敏感线索。需独立核对调整前后凭据与授权流程，金额本身不能证明动机。
          </p>
        )}
        <Transfer key={d.revision} {...{ d, call, props }} reload={() => open(r.id)} />
        {d.warning && <p className="mt-alert">{d.warning}</p>}
        {route === '更正基准复测' && !linked && !d.verification && (
          <div className="mt-preview">
            <label>
              同口径的新基准核对批次
              <select
                value={replacement?.id || ''}
                onChange={(e) => {
                  const retest = e.target.value
                  replace(undefined)
                  agree(false)
                  enter('')
                  write('')
                  if (retest) act(async () => replace(await call<Later>('corrected', { id: r.id, retest })))
                }}
              >
                <option value="">选择已完成的新批次</option>
                {d.corrections.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name} V{t.revision} · {t.left} / {t.right} · {formatTime(t.created)}
                  </option>
                ))}
              </select>
            </label>
            <small>
              仅列出同日、同口径、同容差的独立批次，须更换基准材料，验证时还会核实复算结果。若列表为空，请新建核对并刷新。
            </small>
            <button className="link" onClick={() => props.batch()}>
              交付批次
              <ArrowUpRight size={13} />
            </button>
          </div>
        )}
        <QualityRetest data={later} />
        {later ? (
          <div className="mt-subhead dt-origin">
            <span>
              <b>复测 V{later.revision}</b>
              {Object.entries(later.counts)
                .map(([k, n]) => k + ' ' + n)
                .join('　') || '等待复测完成'}
            </span>
            <button className="link" onClick={() => props.batch(later.id)}>
              查看复测
              <ArrowUpRight size={14} />
            </button>
          </div>
        ) : (
          checks && <p className="mt-caution">尚未取得可供验证的复测结果。</p>
        )}
        <div className="mt-subhead">
          <small>
            验证方式　{route}　·　{team ? '独立复核' : '单机记录，未经团队身份验证'}
          </small>
          <div className="mt-opts">
            {ops.map((v) => (
              <button
                key={v}
                className={['approve', 'verify'].includes(v) ? 'primary' : 'secondary'}
                onClick={() => switchTo(v)}
              >
                {actions[v]}
              </button>
            ))}
          </div>
        </div>
        {step && (
          <div className="rb-form">
            {step === 'verify' && checks && !later?.clear && (
              <p className="mt-alert">须先取得同口径复测，确保无异常、无移除且符合已登记的独立复算。</p>
            )}
            {step === 'void' && (
              <p className="mt-caution">
                仅用于调查范围错误或重复登记。作废原因与历史调查永久保留，不改变原始差异和工单状态。
              </p>
            )}
            <label>
              处理意见
              <textarea
                rows={2}
                value={note}
                maxLength={1200}
                onChange={(e) => write(e.target.value)}
                placeholder="注明核查过程、凭据及处理结论"
              />
            </label>
            <label>
              复核凭据位置{needReceipt ? ' · 必填' : ' · 选填'}
              <input
                maxLength={240}
                value={receipt}
                onChange={(e) => enter(e.target.value)}
                placeholder="核查决定、正式更正回执或例外凭证位置"
              />
            </label>
            {step === 'approve' && d.trialEligible && (
              <div className="tre-consent">
                <label className="mt-check">
                  <input
                    type="checkbox"
                    checked={allowTrial}
                    onChange={(e) => {
                      allow(e.target.checked)
                      agree(false)
                    }}
                  />
                  允许按本次补访取法另行转版，本次复核不改写工作簿。
                </label>
                {!allowTrial && (
                  <small>仅通过调查时无需勾选。后续如需按此试算转版，须退回补证后再确认。</small>
                )}
                {allowTrial && (
                  <label>
                    改版核准凭据
                    <input
                      aria-label="改版核准凭据"
                      value={changeReceipt}
                      maxLength={240}
                      placeholder="记录已查验的口径批准文件、版本和凭据位置"
                      onChange={(e) => {
                        authorize(e.target.value)
                        agree(false)
                      }}
                    />
                  </label>
                )}
              </div>
            )}
            <label className="mt-check">
              <input type="checkbox" checked={yes} onChange={(e) => agree(e.target.checked)} />
              已核对所选调查版本、关联差异、复算及处置凭据。此操作不自动关闭问题或改写报送值。
            </label>
            <button
              className="primary"
              disabled={
                !note.trim() ||
                !yes ||
                (needReceipt && !receipt.trim()) ||
                (step === 'approve' && allowTrial && !changeReceipt.trim()) ||
                (step === 'verify' && checks && !later?.clear)
              }
              onClick={() => act(send)}
            >
              <CheckCircle2 size={15} />
              确认{actions[step]}
            </button>
          </div>
        )}
      </div>
      {d.liveMapping && (
        <section className="mlatest">
          <b>关联后工作簿已更新到 V{d.liveMapping.version}</b>
          <p>
            {d.liveMapping.warning ||
              (d.liveMapping.fields.length
                ? '与原关联版本相比有 ' +
                  d.liveMapping.fields.length +
                  ' 列定义不同。请结合发布记录核实本次适用版本。'
                : '与原关联版本相比，本次所查列的定义未变化。')}{' '}
            原调查快照继续对照 V{d.liveMapping.against}。
          </p>
          {d.liveMapping.fields.map((f) => (
            <p key={f.column}>
              <b>{f.column}</b>　
              {f.prior === f.current ? '过滤条件、字段属性或其他定义有变化' : f.prior + ' → ' + f.current}
            </p>
          ))}
        </section>
      )}
      <Totals proof={proof} />
      <section className="mt-card">
        <header className="mt-card-head">
          <h2>逐项记录</h2>
          <select aria-label="选择调查项" value={idx} onChange={(e) => select(Number(e.target.value))}>
            {facts.items.map((v, i) => (
              <option key={v.ref} value={i}>
                #{i + 1}　{keyLabel(v.key)} · {v.reason}
              </option>
            ))}
          </select>
        </header>
        <RowValues data={d} index={idx} project={props.project} after={later} />
        <Decomposition data={d} index={idx} />
        <small>
          凭据　{proof.math.items[idx].receipt || '未填'}　{proof.math.items[idx].note}
        </small>
        <small>
          底数 {proof.math.items[idx].base || '—'}　账外净额 {proof.math.items[idx].ledger || '—'}　口径增减{' '}
          {proof.math.items[idx].scope || '—'}　调前 {proof.math.items[idx].before || '—'}
        </small>
      </section>
      <Summary
        d={d}
        audit={
          can('analysis')
            ? {
                project: props.project,
                call,
                act,
                id: r.id,
                proof: d.proof.digest,
                revision: d.revision,
                internal: can('internal'),
              }
            : undefined
        }
      />
      <section className="mt-card">
        <h2>
          <History size={17} />
          关联工单与处理记录
        </h2>
        {d.tickets.map((t) => (
          <div className="mt-subhead" key={t.id}>
            <span>
              {t.reason} · {t.count} 项　{t.category}　{t.owner}　<Badge v={t.status} />
            </span>
            <button className="link" onClick={() => props.issue(t.id)}>
              打开问题 <ArrowUpRight size={13} />
            </button>
          </div>
        ))}
        {d.history.map((h) => (
          <div key={h.revision} className="dt-tip">
            <div className="mt-subhead">
              <strong>
                R{h.revision} · {h.actor} · {h.state}
              </strong>
              <small>{formatTime(h.created)}</small>
            </div>
            <p>{h.note}</p>
            <small>{h.receipt}</small>
          </div>
        ))}
        <small>当前查看版本 SHA-256　{event.digest}</small>
        <small>原核对结果 SHA-256　{facts.run.sha}</small>
      </section>
    </>
  )
}
