import { useEffect, useState } from 'react'
import { ArrowRight, ArrowUpRight, CheckCircle2, FileSearch, RefreshCw, ShieldCheck } from 'lucide-react'
import { useAccess } from './Access'
import { CLOSE_TEAM, standaloneCloseBlocked } from './issueClose'
import { formatTime } from './domain'
import { Overlay, Spinner } from './common'
import type { DeskProps, TrialRef } from './trial'
import type { Board, Change, Check } from './trial-cases'
import './trial-cases.css'

type Props = DeskProps & { reference: TrialRef; close: () => void; inspect: (id: string) => void }

function Difference({ change: x }: { change: Change }) {
  const lines = [
    !x.structure && '接口或来源结构已变更，请核实新旧字段对应关系。',
    x.priorDay !== x.day && '样例报告日从 ' + x.priorDay + ' 改为 ' + x.day,
    ...(
      [
        ['删除样例', x.removed],
        ['修改预期', x.edited],
        ['更改或删除输入', x.inputs],
        ['新增样例', x.added],
        ['新增输入', x.extra],
      ] as const
    ).map(([name, ids]) =>
      ids.length
        ? name + '　' + ids.slice(0, 5).join('、') + (ids.length > 5 ? ' 等 ' + ids.length + ' 项' : '')
        : '',
    ),
  ].filter(Boolean)
  if (!lines.length)
    return (
      <p className="tc-stable">
        <CheckCircle2 size={16} />
        原样核对，结构、日期、输入和业务预期一致
      </p>
    )
  return (
    <div className="tc-changes">
      <b>{x.supplemented ? '保留原样例并新增覆盖' : '样例依据已变更'}</b>
      {lines.map((line) => (
        <div key={String(line)}>{line}</div>
      ))}
      <strong>按变更结案会单独统计，无原样修复结论。</strong>
    </div>
  )
}

export function TrialCases({ project, reference, call, status, onReviewed, onCase, close, inspect }: Props) {
  const [board, store] = useState<Board>()
  const [detail, see] = useState<Check>()
  const [selected, select] = useState('')
  const [error, fail] = useState('')
  const [cycle, reload] = useState(0)
  const [busy, working] = useState(false)
  const [message, report] = useState('')
  const [note, describe] = useState('')
  const [decision, decide] = useState('')
  const [category, classify] = useState('')
  const [owner, assign] = useState('')
  const [basis, refer] = useState('')
  const [confirmed, agree] = useState(false)
  const { can, team } = useAccess()
  const trialId = reference.id
  useEffect(() => {
    let active = true
    store(undefined)
    see(undefined)
    fail('')
    void call<Board>('trialCases', { trialId })
      .then((b) => {
        if (!active) return
        store(b)
        select((prev) => b.items.find((v) => v.ticket === prev)?.ticket || b.items[0]?.ticket || '')
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
    return () => {
      active = false
    }
  }, [call, trialId, cycle])
  useEffect(() => {
    if (!board || !selected) return
    let active = true
    see(undefined)
    fail('')
    describe('')
    decide('')
    refer('')
    agree(false)
    void call<Check>('trialCheck', { trialId, ticket: selected })
      .then((v) => {
        if (!active) return
        see(v)
        classify(v.card.category)
        assign(v.card.owner === '待分派' ? '' : v.card.owner)
        if (v.choices.length === 1) decide(v.choices[0])
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
    return () => {
      active = false
    }
  }, [selected, trialId, board, call])
  const entry = detail?.card.ticket === selected ? detail : undefined
  const summary = board?.summary
  const closeBlocked = standaloneCloseBlocked(team, project)
  const reviewing =
    entry && entry.choices.length > 0 && entry.reasons.length === 0 && can('accept') && !closeBlocked
  const valid =
    reviewing &&
    decision &&
    category &&
    owner.trim() &&
    owner.trim() !== '待分派' &&
    note.trim().length >= 8 &&
    basis.trim().length >= 2 &&
    confirmed
  async function submit() {
    if (!entry || !valid || busy) return
    working(true)
    fail('')
    report('')
    try {
      const result = await call<Board>('trialResolve', {
        trialId,
        ticket: selected,
        token: entry.token,
        basis,
        note,
        owner,
        category,
        decision,
        confirmed,
      })
      see(undefined)
      store(result)
      report('已关闭 · ' + entry.card.topic + ' · ' + decision)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      working(false)
    }
  }
  function leave() {
    if (busy) return
    close()
    if (summary && (summary.total > 0 || status) && summary.proof !== status?.proof) onReviewed?.()
  }
  function show(id: string) {
    leave()
    inspect(id)
  }
  const blocked = entry?.card.status === '已关闭'
  return (
    <Overlay
      size="tc-window"
      title={
        <>
          <FileSearch size={19} />
          验算问题 <small>本组访谈 · 全部轮次</small>
        </>
      }
      onClose={leave}
      footer={
        <>
          {busy ? (
            <Spinner />
          ) : error ? (
            <span role="alert">{error}</span>
          ) : message ? (
            <strong role="status">{message}</strong>
          ) : null}
          <div className="tc-flex" />
          <button
            className="secondary"
            disabled={busy}
            onClick={() => {
              reload((v) => v + 1)
              report('')
            }}
          >
            <RefreshCw size={14} />
            刷新问题
          </button>
          <button className="secondary" disabled={busy} onClick={leave}>
            返回访谈
          </button>
          {reviewing && (
            <button className="primary" disabled={busy || !valid} onClick={submit}>
              <ShieldCheck size={15} />
              确认结案
            </button>
          )}
        </>
      }
    >
      {board && summary ? (
        <div className="tc-content">
          <div className="tc-totals">
            <div>
              <span>项目样例组</span>
              <b>{summary.sets}</b>
            </div>
            <div>
              <span>待核实</span>
              <b className={summary.pending ? 'tc-amber' : ''}>{summary.pending}</b>
            </div>
            <div>
              <span>原样复测结案</span>
              <b>{summary.repeat}</b>
            </div>
            <div>
              <span>变更结案</span>
              <b>{summary.changed}</b>
            </div>
            <button className="tc-current" disabled={busy} onClick={() => show(board.latest.id)}>
              <span>
                最新第 {summary.number} 轮 <ArrowUpRight size={13} />
              </span>
              <b>
                {board.latest.demo ? '合成演练 · ' : ''}
                {board.latest.state}
              </b>
            </button>
          </div>
          {summary.total === 0 ? (
            <div className="tc-blank">
              <CheckCircle2 size={26} />
              <b>本组暂无关联问题</b>
              <small>
                项目样例验算发现的差异会按类别进入问题台账。内置演练和升级前的验算仅在原底稿中保留。
              </small>
            </div>
          ) : (
            <div className="tc-layout">
              <nav aria-label="选择验算问题" className="tc-list">
                {board.items.map((item) => (
                  <button
                    key={item.ticket}
                    disabled={busy}
                    aria-pressed={item.ticket === selected}
                    onClick={() => {
                      select(item.ticket)
                      report('')
                    }}
                  >
                    <span>
                      <b>{item.topic}</b>
                      <em>{item.status}</em>
                    </span>
                    <span>
                      第 {item.first} 轮 · {item.ticket.slice(0, 8)} · {item.owner}
                    </span>
                  </button>
                ))}
              </nav>
              {entry ? (
                <div className="tc-detail" key={entry.token}>
                  <div className="tc-title">
                    <strong>{entry.card.topic}</strong>
                    <span>
                      {entry.card.category} · {entry.card.owner}
                    </span>
                    <button
                      className="link"
                      disabled={busy}
                      onClick={() => {
                        leave()
                        onCase(entry.card.ticket)
                      }}
                    >
                      处理工单
                      <ArrowUpRight size={14} />
                    </button>
                  </div>
                  <div className="tc-section">
                    <b>相同样例的历次结果</b>
                    <div className="tc-events">
                      {entry.trace.map((t) => (
                        <button
                          key={t.id}
                          disabled={busy}
                          onClick={() => show(t.id)}
                          title={formatTime(t.created) + ' · ' + t.actor}
                        >
                          <b>第 {t.number} 轮</b>
                          <span className={t.amount ? 'tc-amber' : 'tc-ok'}>
                            {t.amount ? t.amount + ' 项' : '本项未触发'}
                          </span>
                          <span>{t.positions.join('、') || '整组' + t.state}</span>
                          <ArrowUpRight size={15} />
                        </button>
                      ))}
                    </div>
                    <small>按输入与预期追溯，轮次可不连续。点选一轮查看当时底稿。</small>
                  </div>
                  {!blocked && (
                    <>
                      <div className="tc-section">
                        <div className="tc-title">
                          <b>核实依据</b>
                          <button disabled={busy} className="link" onClick={() => show(entry.card.origin)}>
                            首轮底稿 · 第 {entry.card.first} 轮
                          </button>
                          <ArrowRight size={14} />
                          <button disabled={busy} className="link" onClick={() => show(entry.candidate.id)}>
                            复核第 {entry.candidate.number} 轮 · {entry.candidate.state}
                          </button>
                        </div>
                        <Difference change={entry.changes} />
                        {entry.reasons.map((reason) => (
                          <p className="tc-warning" key={reason}>
                            {reason}
                          </p>
                        ))}
                        {!entry.reasons.length && !can('accept') && (
                          <p className="tc-warning">请交有复核权限的成员核实并结案。</p>
                        )}
                        {!entry.reasons.length && can('accept') && closeBlocked && (
                          <p className="tc-warning">{CLOSE_TEAM}</p>
                        )}
                      </div>
                      {reviewing && (
                        <div className="tc-form">
                          <label>
                            结案类型
                            <select
                              aria-label="结案类型"
                              value={decision}
                              onChange={(e) => {
                                decide(e.target.value)
                                agree(false)
                              }}
                              disabled={busy}
                            >
                              {!decision && <option value="">选择实际依据</option>}
                              {entry.choices.map((c) => (
                                <option key={c}>{c}</option>
                              ))}
                            </select>
                          </label>
                          <label>
                            核实依据
                            <input
                              maxLength={160}
                              disabled={busy}
                              value={basis}
                              placeholder="测试单、纪要或变更编号"
                              onChange={(e) => {
                                refer(e.target.value.replace(/\t/g, ' '))
                                agree(false)
                              }}
                            />
                          </label>
                          <label>
                            核实分类
                            <select
                              aria-label="核实分类"
                              disabled={busy}
                              value={category}
                              onChange={(e) => {
                                classify(e.target.value)
                                agree(false)
                              }}
                            >
                              {['实施问题', '口径问题', '数据问题', '产品问题'].map((v) => (
                                <option key={v}>{v}</option>
                              ))}
                            </select>
                          </label>
                          <label>
                            实际处理人
                            <input
                              maxLength={40}
                              disabled={busy}
                              value={owner}
                              onChange={(e) => {
                                assign(e.target.value)
                                agree(false)
                              }}
                              placeholder="记录本次处理责任人"
                            />
                          </label>
                          <label>
                            核实结论
                            <textarea
                              rows={2}
                              maxLength={800}
                              disabled={busy}
                              value={note}
                              placeholder="说明原因、修复或变更、适用范围、复核结果，至少 8 字"
                              onChange={(e) => {
                                describe(e.target.value)
                                agree(false)
                              }}
                            />
                          </label>
                          <label className="mt-check">
                            <input
                              type="checkbox"
                              disabled={busy}
                              checked={confirmed}
                              onChange={(e) => agree(e.target.checked)}
                            />
                            已核对首轮、复测底稿和本次依据
                            {team ? '，以当前成员身份复核' : '，单机记录不证明独立复核'}
                          </label>
                        </div>
                      )}
                    </>
                  )}
                  {entry.history.map((log) => (
                    <section className="tc-section tc-review" key={log.id}>
                      <div className="tc-title">
                        <strong>{log.decision}</strong>
                        <span>
                          {log.category} · {log.owner} 处理 · {log.actor} 复核 · {formatTime(log.created)}
                        </span>
                        <button disabled={busy} className="link" onClick={() => show(log.trial)}>
                          第 {log.number} 轮底稿
                        </button>
                      </div>
                      <p>
                        {log.basis}　{log.note}
                      </p>
                      <Difference change={log.changes} />
                    </section>
                  ))}
                </div>
              ) : (
                <div className="tc-blank">{!error && <Spinner />}</div>
              )}
            </div>
          )}
        </div>
      ) : (
        !error && <Spinner />
      )}
    </Overlay>
  )
}
