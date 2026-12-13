import { useEffect, useState } from 'react'
import { ClipboardCheck, ArrowUpRight } from 'lucide-react'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { qa, checks, type QualityProps } from './quality'
import { unitName, tone, type Group, type Dispatch, type Board } from './govern'
import { Coverage, Evidence, History, Leads } from './GovernEvidence'

type Props = Pick<QualityProps, 'project' | 'actor' | 'visit' | 'model'> & {
  code: string
  state: Board
  close: () => void
  refresh: (message: string) => void
  assign: (item: Group) => void
}
type Form = { cause: string; analysis: string; measure: string; reference: string }
const seed = { cause: '', analysis: '', measure: '', reference: '' }

export function GovernTask({ project, code, state, close, refresh, actor, assign, model, visit }: Props) {
  const [data, show] = useState<Dispatch>()
  const [tab, choose] = useState(0)
  const [form, write] = useState<Form>(seed)
  const [note, reason] = useState('')
  const [busy, pending] = useState(false)
  const [error, fail] = useState('')
  const [approved, confirm] = useState(false)
  const access = useAccess()
  const id = state.latest
  useEffect(() => {
    let stale = false
    qa<Dispatch>(project, 'govDetail', { id, code })
      .then((d) => {
        if (stale) return
        const { cause, analysis, measure, reference } = d.item
        write({ cause, analysis, measure, reference })
        show(d)
      })
      .catch((e) => {
        if (!stale) fail(e.message)
      })
    return () => {
      stale = true
    }
  }, [code, id, project])
  const t = data?.item
  const edit = t?.status === '整改中' && access.can('issue')
  const review = t?.status === '待复测' && access.can('accept')
  const submit = async (decision: string) => {
    if (!data || !t) return
    pending(true)
    fail('')
    try {
      const values = decision === '提交' ? form : { decision, note, digest: data.proof.digest }
      await qa(project, decision === '提交' ? 'govReply' : 'govReview', {
        ...values,
        actor,
        id,
        code,
        version: t.version,
        confirmed: approved,
      })
      refresh(
        t.rule +
          ' · ' +
          unitName(data.dimension, t.unit) +
          ' 已' +
          (decision === '提交' ? '提交整改，等待复测' : decision === '退回' ? '退回整改' : '核验通过'),
      )
    } catch (e) {
      fail((e as Error).message)
      pending(false)
    }
  }
  const ready = !busy && approved && !!note.trim()
  const update = (k: keyof Form, v: string) => {
    write((f) => ({ ...f, [k]: v }))
    confirm(false)
  }
  const go = (ticket: string) => {
    close()
    visit(ticket)
  }
  return (
    <Overlay
      size="gv-task"
      title={
        <>
          <ClipboardCheck size={20} />
          分组整改{data && t && ' · ' + unitName(data.dimension, t.unit) + ' / ' + t.rule}
        </>
      }
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          {error && (
            <div role="alert" className="form-error">
              {error}
            </div>
          )}
          <button className="secondary" disabled={busy} onClick={close}>
            关闭
          </button>
          {tab !== 0 ? (
            <button className="primary" onClick={() => choose(0)}>
              返回处理
            </button>
          ) : (
            <>
              {t?.status === '待分派' && access.can('issue') && (
                <button className="primary" onClick={() => assign(t)}>
                  分派整改
                </button>
              )}
              {edit && (
                <button
                  className="primary"
                  disabled={!approved || busy || Object.values(form).some((v) => !v.trim())}
                  onClick={() => submit('提交')}
                >
                  {busy ? <Spinner /> : '提交整改反馈'}
                </button>
              )}
              {review && (
                <>
                  <button className="secondary" disabled={!ready} onClick={() => submit('退回')}>
                    退回整改
                  </button>
                  <button
                    className="primary"
                    disabled={!ready || !data?.proof.eligible}
                    onClick={() => submit('核验')}
                  >
                    {busy ? <Spinner /> : '核验通过'}
                  </button>
                </>
              )}
            </>
          )}
        </>
      }
    >
      <div className="qa qa-stack gv">
        {!data || !t ? (
          !error && <Spinner />
        ) : (
          <>
            <div className="qa-bar">
              <div className="qa-line">
                <span className={tone(t)}>{t.status}</span>
                <b>
                  {t.field} · {checks[data.rule.check]?.[0]} {data.rule.arg}
                </b>
                <small>
                  {t.level}　{t.owner || '待分派'}　{t.due}
                </small>
              </div>
              <button className="link" onClick={() => go(t.ticket)}>
                规则总单
                <ArrowUpRight size={13} />
              </button>
            </div>
            <div>
              <p>{data.rule.message}</p>
              {data.clause ? (
                <details>
                  <summary>
                    {data.clause.article}　{data.clause.ref} · 原文第 {data.clause.line} 行
                  </summary>
                  <p>{data.clause.text}</p>
                </details>
              ) : (
                data.scope && <small>{data.scope}</small>
              )}
            </div>
            <div className="qa-tabs">
              <div>
                {['处理与核验', '异常明细', '操作记录'].map((v, i) => (
                  <button
                    key={v}
                    className={tab === i ? 'selected' : ''}
                    onClick={() => choose(i)}
                    disabled={busy}
                  >
                    {v}
                  </button>
                ))}
              </div>
              <small>
                第 {data.proof.latest} 轮　·　版本 {t.version}
              </small>
            </div>
            {tab === 0 ? (
              <div className="gv-split">
                <div className="qa-stack">
                  <Coverage proof={data.proof} />
                  {data.history[0]?.event === '退回整改' && (
                    <div className="qa-warn">已退回 · {data.history[0].note}</div>
                  )}
                  {t.status === '待分派' ? (
                    <p>分派后可记录业务核查结论、处置措施和依据。</p>
                  ) : edit ? (
                    <fieldset className="qa-stack" disabled={busy}>
                      <label>
                        核实原因
                        <select value={form.cause} onChange={(e) => update('cause', e.target.value)}>
                          <option value="">请选择已核实的分类</option>
                          {state.causes.map((c) => (
                            <option key={c}>{c}</option>
                          ))}
                        </select>
                      </label>
                      <label>
                        原因及核实结论
                        <textarea
                          rows={2}
                          maxLength={700}
                          placeholder="核对了哪些环节、差异出现在哪里"
                          value={form.analysis}
                          onChange={(e) => update('analysis', e.target.value)}
                        />
                      </label>
                      <label>
                        处置措施
                        <textarea
                          rows={2}
                          maxLength={700}
                          placeholder="修正方式、涉及版本与复测范围"
                          value={form.measure}
                          onChange={(e) => update('measure', e.target.value)}
                        />
                      </label>
                      <label>
                        依据编号
                        <input
                          value={form.reference}
                          maxLength={180}
                          placeholder="变更单、业务确认单或其他可追溯编号"
                          onChange={(e) => update('reference', e.target.value)}
                        />
                      </label>
                    </fieldset>
                  ) : t.reference ? (
                    <div className="gv-response">
                      <b>
                        {t.cause}　{t.submitted && '· ' + t.submitted}
                      </b>
                      <p>{t.analysis}</p>
                      <p>处置措施　{t.measure}</p>
                      <p>依据编号　{t.reference}</p>
                      {t.packet && (
                        <small title={t.fileSha}>
                          表内反馈人 {t.sender}　·　工作簿 {t.packet.slice(0, 12)}　·　文件摘要{' '}
                          {t.fileSha?.slice(0, 12)}
                        </small>
                      )}
                      {t.reviewer && (
                        <small>
                          核验人 {t.reviewer}　核验摘要 {t.signed.slice(0, 16)}
                        </small>
                      )}
                    </div>
                  ) : (
                    <p>尚未收到处置依据。</p>
                  )}
                  {review && (
                    <label>
                      复核意见
                      <textarea
                        rows={3}
                        value={note}
                        disabled={busy}
                        maxLength={500}
                        placeholder="记录核验范围、证据及结论，或退回补查原因"
                        onChange={(e) => {
                          reason(e.target.value)
                          confirm(false)
                        }}
                      />
                    </label>
                  )}
                  {(edit || review) && (
                    <label className="qa-consent">
                      <input
                        type="checkbox"
                        disabled={busy}
                        checked={approved}
                        onChange={(e) => confirm(e.target.checked)}
                      />
                      {edit
                        ? '已核实措施和依据，反馈采用单行文字且不含敏感明细'
                        : '已核对业务依据与原始键覆盖，对本次处理意见负责'}
                    </label>
                  )}
                </div>
                <Leads data={data} visit={go} project={project} model={model} />
              </div>
            ) : tab === 1 ? (
              <Evidence data={data} project={project} />
            ) : (
              <History data={data} />
            )}
          </>
        )}
      </div>
    </Overlay>
  )
}
