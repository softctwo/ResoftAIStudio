import { useEffect, useState } from 'react'
import { ArrowLeft, ArrowRight, Download, FileSpreadsheet, FileText, History, Search } from 'lucide-react'
import { useAccess } from './Access'
import { exportRecord, type Call, type Index, type Action, type RecordDetail, type Archive } from './meeting'
import MeetingBridge from './MeetingBridge'
import { MeetingReplies } from './MeetingReplies'
import { BoundarySummary } from './MeetingBoundary'
import { MeetingTrial } from './MeetingTrial'
import { MeetingProof, MeetingSign, type Decision } from './MeetingProof'

type Props = {
  model: boolean
  aligned: () => Promise<void>
  receive: (r: import('./meeting').Revision) => Promise<void>
  project: string
  call: Call
  act: Action
  data: Index
  selected?: RecordDetail
  view: (id?: string) => void
  open: (kind: string, id?: string) => void
  resume: (d: RecordDetail, copy: boolean) => void
  sign: (d: Decision) => void
  dirty: boolean
}
const badge = (state: string) =>
  'mt-label ' + (state === '已入版' ? 'good' : state === '待复核' || state === '已退回' ? 'warn' : '')

export function MeetingHistory({
  model,
  aligned,
  project,
  receive,
  call,
  act,
  data,
  selected,
  view,
  open,
  resume,
  sign,
  dirty,
}: Props) {
  const { can } = useAccess()
  const [q, search] = useState('')
  const [state, filter] = useState('')
  const [results, list] = useState<Archive>()
  const [problem, fail] = useState('')
  useEffect(() => {
    let valid = true
    list(undefined)
    fail('')
    if (!q && !state) return
    const id = window.setTimeout(
      () =>
        call<Archive>('list', { q, state })
          .then((r) => {
            if (valid) list(r)
          })
          .catch((e) => {
            if (valid) fail(e.message)
          }),
      200,
    )
    return () => {
      valid = false
      window.clearTimeout(id)
    }
  }, [q, state, data, call])
  const rows = results || data
  const bridge =
    can('analysis') && data.version > 0 ? <MeetingBridge {...{ call, dirty, aligned, view }} /> : null
  if (!selected)
    return (
      <section className="mt-card mt-archive">
        <div className="mt-card-head">
          <div>
            <History size={17} />
            <h2>访谈记录</h2>
            <small>
              {data.total} 个议题 · {data.pending} 项追问 · {data.reviews} 份待复核
            </small>
          </div>
          <div>
            {bridge}
            <label className="mt-search">
              <Search size={15} />
              <input placeholder="主题、目标表、确认人" value={q} onChange={(e) => search(e.target.value)} />
            </label>
            <select aria-label="访谈状态" value={state} onChange={(e) => filter(e.target.value)}>
              {['', '草稿', '待复核', '已退回', '已撤回', '已入版'].map((k) => (
                <option key={k} value={k}>
                  {k || '全部状态'}
                </option>
              ))}
            </select>
          </div>
        </div>
        {problem && <div className="mt-alert">{problem}</div>}
        <div className="mt-scroll">
          <table className="mt-table">
            <thead>
              <tr>
                <th>主题 / 目标表</th>
                <th>确认人 / 日期</th>
                <th>当前版本</th>
                <th>字段 / 追问</th>
                <th>工作簿</th>
                <th>最后处理</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {rows.items.map((r) => (
                <tr key={r.id}>
                  <td>
                    <button className="mt-subject" onClick={() => view(r.id)}>
                      {r.title}
                    </button>
                    <small>{r.tab}</small>
                  </td>
                  <td>
                    {r.owner}
                    <small>{r.day}</small>
                  </td>
                  <td>
                    <span className={badge(r.state)}>{r.state}</span>　R{r.revision}
                  </td>
                  <td>
                    {r.fields} / <b className={r.pending ? 'mt-flag' : 'mt-ok'}>{r.pending}</b>
                  </td>
                  <td>{r.version ? 'V' + r.version : '基于 V' + r.base}</td>
                  <td>
                    {r.actor}
                    <small>{new Date(r.created * 1000).toLocaleDateString('zh-CN')}</small>
                  </td>
                  <td>
                    <button className="link" onClick={() => view(r.id)}>
                      {r.state === '待复核' && can('accept') && !r.own ? '独立复核' : '查看记录'}
                      <ArrowRight size={14} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {!rows.items.length && (
            <div className="mt-empty">
              <History size={28} />
              <b>{q || state ? '没有匹配的访谈' : '还没有保存的访谈'}</b>
              <small>访谈草稿、复核结论与入版记录保存在当前项目。</small>
            </div>
          )}
        </div>
        <small>
          {rows.total > 200
            ? '仅列前 200 个议题，请缩小检索范围。'
            : '每个议题仅列最新修订。查看记录可回到任一历史版本。'}
        </small>
      </section>
    )
  const { record: r, history, analysis: a, plan, impact } = selected
  const latest = history[0].id === r.id
  const review = latest && r.state === '待复核'
  const applied = r.state === '已入版'
  const blocked = dirty
    ? '当前工作簿有未保存的修改，请先处理。'
    : r.base !== data.version
      ? '当前工作簿已到 V' + data.version + '，请退回后重新预检。'
      : ''
  const canResume = latest && !review && !(r.state === '草稿' && !r.own)
  const download = (op: 'excel' | 'word') => act(() => exportRecord(project, op, r))
  return (
    <div className="mt-history" key={r.id}>
      <section className="mt-card mt-history-head">
        <div className="mt-subhead">
          <div>
            <button className="link" onClick={() => view()}>
              <ArrowLeft size={14} />
              全部记录
            </button>
            <span className={badge(r.state)}>
              {r.state} · R{r.revision}
            </span>
            <select value={r.id} aria-label="查看修订" onChange={(e) => view(e.target.value)}>
              {history.map((h) => (
                <option value={h.id} key={h.id}>
                  R{h.revision} / {h.state} · {h.actor}
                </option>
              ))}
            </select>
          </div>
          <div>
            {can('internal') && (
              <>
                <button className="secondary" onClick={() => download('word')}>
                  <FileText size={15} />
                  确认纪要
                </button>
                <button className="secondary" onClick={() => download('excel')}>
                  <FileSpreadsheet size={15} />
                  核实表
                </button>
              </>
            )}
            {r.own && r.base !== data.version && ['草稿', '已撤回'].includes(r.state) && bridge}
            {can('analysis') && !review && (
              <button className="secondary" onClick={() => resume(selected, !canResume)}>
                {canResume ? (applied ? '继续补访' : '继续编辑') : '另存访谈'}
              </button>
            )}
            {r.version && (
              <button className="primary" onClick={() => open('mapping', String(r.version))}>
                查看 Mapping V{r.version}
                <ArrowRight size={14} />
              </button>
            )}
          </div>
        </div>
        {(selected.sourceBrief || selected.latestBridge) && (
          <div className="mb-source">
            {selected.sourceBrief && (
              <p>
                最初提纲 R{selected.sourceBrief.revision} · {selected.sourceBrief.id.slice(0, 8)}
                {selected.sourceBrief.batch && ' · 整理批次 ' + selected.sourceBrief.batch.slice(0, 8)}
                　以本次修订中的原话和选择为准。
              </p>
            )}
            {selected.sourceBrief?.binding && (
              <p title={selected.sourceBrief.binding.digest}>
                起草主来源　{selected.sourceBrief.binding.system} V{selected.sourceBrief.binding.version} ·{' '}
                {selected.sourceBrief.binding.table}　命中 {selected.sourceBrief.binding.matched} /{' '}
                {selected.sourceBrief.binding.total} 处 · 本题候选 {selected.sourceBrief.binding.before} →{' '}
                {selected.sourceBrief.binding.after}
              </p>
            )}
            {selected.latestBridge && (
              <p title={selected.latestBridge.scope}>
                R{selected.latestBridge.revision} 草稿由 V{selected.latestBridge.before} 衔接至 V
                {selected.latestBridge.after} · 沿用 {selected.latestBridge.kept} 个字段确认标记 ·{' '}
                {selected.latestBridge.actor}　{selected.latestBridge.note}
              </p>
            )}
          </div>
        )}
        {r.pending > 0 && latest && !review && (
          <MeetingReplies {...{ project, r, act, call, receive }} editable={canResume} />
        )}
        {r.version && impact?.summary.ready && (
          <div className="mt-opts">
            <button className="link" onClick={() => open('extract')}>
              进入源表联调
              <ArrowRight size={13} />
            </button>
            <small>
              选择 V{r.version} / {a.target.scene} 继续实测。
            </small>
          </div>
        )}
        {!latest && <small>正在查看历史修订，最新状态为 {history[0].state}。</small>}
      </section>
      <MeetingProof
        a={a}
        p={plan}
        data={data}
        impact={impact}
        verification={
          <>
            {impact?.boundary && <BoundarySummary result={impact.boundary} />}
            {impact?.trial || selected.trial ? (
              <MeetingTrial
                {...{ project, call, model }}
                target={a.target.table}
                reference={impact?.trial || selected.trial}
                status={impact?.trialCases}
                onCase={(ticket) => open('case', ticket)}
              />
            ) : undefined}
          </>
        }
      >
        {review && (r.own ? can('mapping') : can('accept')) && (
          <MeetingSign
            team
            start={r.own ? 'withdraw' : 'sign'}
            options={r.own ? ['withdraw'] : ['sign', 'return']}
            blocked={blocked}
            submit={sign}
            risk={!!impact?.risk.length}
          />
        )}
        {review && (
          <div className="mt-caution">
            {r.own
              ? '待另一位有复核权限的成员确认，当前工作簿未改变。'
              : '请核实原话、来源与未决事项后决定是否入版。'}
          </div>
        )}
        <section className="mt-card">
          <div className="mt-card-head">
            <div>
              <History size={16} />
              <h2>修订过程</h2>
            </div>
          </div>
          <div className="mt-timeline">
            {history.map((h) => (
              <button key={h.id} onClick={() => view(h.id)} className={r.id === h.id ? 'chosen' : ''}>
                <b>
                  R{h.revision}　{h.state} {h.version ? ' / V' + h.version : ''}
                </b>
                <small>
                  {h.actor}　{new Date(h.created * 1000).toLocaleString('zh-CN', { hour12: false })}
                </small>
                {h.note && <p>{h.note}</p>}
              </button>
            ))}
          </div>
          <details className="mt-footnote">
            <summary>
              <Download size={13} />
              版本摘要
            </summary>
            <small>SHA-256　{r.digest}</small>
          </details>
        </section>
      </MeetingProof>
    </div>
  )
}
