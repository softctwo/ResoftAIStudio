import { useState, type ReactNode } from 'react'
import { ArrowRight, CheckCircle2, FileText, Flag, ShieldCheck, TriangleAlert } from 'lucide-react'
import { MeetingLinks } from './MeetingLinks'
import { points, scope, type Analysis, type Plan, type Impact, type Index } from './meeting'

export function MeetingProof({
  a,
  p,
  impact,
  data,
  change,
  verification,
  children,
}: {
  a: Analysis
  p: Plan
  impact?: Impact
  data: Index
  change?: (i: number) => void
  verification?: ReactNode
  children?: ReactNode
}) {
  const [row, view] = useState(
    Math.max(
      0,
      p.picks.findIndex((c) => c.action === '待追问'),
    ),
  )
  const [filter, choose] = useState('')
  const ready = impact?.summary.ready
  const fields = a.fields.map((f, i) => {
    const d = p.picks[i],
      revision = impact?.decisions[i]
    const result =
      revision?.after ||
      (d.action === '采用'
        ? [a.origin.system, a.joins?.length ? '' : a.origin.table, d.field, d.rule, d.value, d.codes]
        : f.prior)
    const detail = result[2] ? [result[1], result[2]].filter(Boolean).join('.') : ''
    const risks = revision?.risks || [...f.suggestion.flags, ...f.suggestion.alerts]
    return { f, d, result, detail, risks, revision }
  })
  const visible = fields.filter(
    ({ d, risks }) => !filter || (filter === '风险' ? risks.length : d.action === filter),
  )
  const select = fields[row] || fields[0]
  const { f, d, risks, revision } = select
  const x = impact?.summary
  return (
    <div className="mt-proof">
      <div className="mt-main">
        <section className="mt-card">
          <div className="mt-card-head">
            <div>
              {!impact ? (
                <FileText size={18} />
              ) : ready ? (
                <CheckCircle2 size={19} className="mt-ok" />
              ) : (
                <Flag size={17} className="mt-flag" />
              )}
              <h2>{!impact ? '访谈草稿' : ready ? '结构预检通过' : '未决事项阻止联调'}</h2>
            </div>
            {impact && (
              <span className="mt-label">
                V{a.source.version} <ArrowRight size={13} /> V{impact.version}
              </span>
            )}
          </div>
          <p>
            <strong>
              {a.target.label} · {a.target.table}
            </strong>
            　{a.target.scene}
          </p>
          <small>{scope(a)}</small>
          <div className="mt-counts">
            {['', '采用', '保留原值', '待追问', '风险'].map((k) => (
              <button key={k} className={filter === k ? 'on' : ''} onClick={() => choose(k)}>
                <span>{k || '全部字段'}</span>
                <b>
                  {!k
                    ? fields.length
                    : fields.filter((i) => (k === '风险' ? i.risks.length : i.d.action === k)).length}
                </b>
              </button>
            ))}
          </div>
          {x && (
            <small>
              变更 {x.cells} 个映射单元格，新增 {x.newSources} 个源字段。
              {ready
                ? '请用真实授权样本继续联调。'
                : '入版将同步更新访谈问题表，保留待办，不产生可运行的取数结果。'}
            </small>
          )}
          <div className="mt-scroll">
            <table className="mt-table mt-results">
              <thead>
                <tr>
                  <th>目标字段</th>
                  <th>决策</th>
                  <th>物理来源 / 加工</th>
                  <th>引用</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((item) => {
                  const { f, d, detail, result, risks } = item
                  return (
                    <tr
                      key={f.id}
                      onClick={() => view(f.position)}
                      className={row === f.position ? 'active' : ''}
                    >
                      <td>
                        <button className="mt-subject" onClick={() => view(f.position)}>
                          {f.name || f.field}
                        </button>
                        <small>{f.field}</small>
                      </td>
                      <td>
                        <span className={'mt-label ' + (d.action === '待追问' ? 'warn' : '')}>
                          {d.action}
                        </span>
                        {!!risks.length && <small>{risks.length} 项提示</small>}
                      </td>
                      <td>
                        {d.action === '待追问' ? (
                          '待答复'
                        ) : (
                          <>
                            {detail || '独立取值'}
                            <small>
                              {result[3]}
                              {result[4] ? ' · ' + result[4] : ''}
                            </small>
                          </>
                        )}
                      </td>
                      <td>{points(d.refs) || '—'}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
            {!visible.length && <small className="mt-empty">当前分类没有字段</small>}
          </div>
          <div className="mt-review-note">
            <div className="mt-subhead">
              <b>
                {f.name} · {f.field}
              </b>
              {change && (
                <button className="link" onClick={() => change(f.position)}>
                  返回核实
                  <ArrowRight size={13} />
                </button>
              )}
            </div>
            {!!risks.length && <div className="mt-caution">{risks.join(' · ')}</div>}
            {d.action !== '待追问' && select.result[3] === '优先级' && (
              <p>主值为空时取 {d.action === '采用' ? d.backup : f.prior.slice(6, 8).join('.')}</p>
            )}
            <p>{d.note || '未填写补充依据'}</p>
            {revision && (
              <small>
                字段映射第 {revision.line} 行　原取数{' '}
                {revision.before.slice(0, 10).filter(Boolean).join(' · ') || '未登记'}
              </small>
            )}
            {d.codes && d.action === '采用' && <small>转码对照　{d.codes}</small>}
            {d.refs.map((n) => (
              <p key={n} className="mt-cite">
                <b>P{n}</b>　{a.lines[n - 1]}
              </p>
            ))}
          </div>
        </section>
        <section className="mt-card mt-detail">
          <details open>
            <summary>业务口径与取数范围</summary>
            {data.topics.map((t) => (
              <p key={t.id}>
                <b>{t.label}</b>　{p.topics[t.id] || '待确认'}
              </p>
            ))}
            <p>
              <b>过滤条件</b>　{p.predicate || (p.allRows ? '全量取数' : '尚未确定')}
            </p>
            {!!impact && impact.before !== impact.predicate && (
              <small>原条件　{impact.before || '未指定'}</small>
            )}
          </details>
          <details>
            <summary>访谈原话 · {a.lines.length} 段</summary>
            <div>
              {a.lines.map((v, i) => (
                <p key={i}>
                  P{i + 1}　{v}
                </p>
              ))}
            </div>
          </details>
          {impact?.sql && (
            <details>
              <summary>访谈日 ETL 预览 · 非全量联调</summary>
              <pre>{impact.sql}</pre>
            </details>
          )}
          {impact && impact.issues.length > 0 && (
            <details>
              <summary>工作簿诊断 · {impact.issues.length} 条</summary>
              <div>
                {impact.issues.map((v, i) => (
                  <p key={i}>
                    {v.sheet} 第 {v.rowNo} 行 · {v.message}　{v.suggestion}
                  </p>
                ))}
              </div>
            </details>
          )}
        </section>
      </div>
      <div className="mt-scope">
        {verification}
        <section className="mt-card">
          <div className="mt-card-head">
            <div>
              <ShieldCheck size={17} />
              <h2>访谈依据</h2>
            </div>
          </div>
          <b>{a.source.title}</b>
          <small>
            {a.source.day}　业务确认人 {a.source.owner}
          </small>
          <small>参与人员　{a.source.participants || '未登记'}</small>
          {(impact?.risk || a.risk).map((v) => (
            <div className="mt-caution" key={v}>
              <TriangleAlert size={14} /> {v}
            </div>
          ))}
        </section>
        <MeetingLinks {...{ a, p, impact }} />
        {children}
      </div>
    </div>
  )
}

type Operation = 'submit' | 'sign' | 'return' | 'withdraw'
export type Decision = { op: Operation; note: string; confirmed: boolean; acceptImpact: boolean }

export function MeetingSign({
  team,
  risk,
  start,
  submit,
  blocked,
  options,
}: {
  team: boolean
  risk: boolean
  start: Operation
  submit: (d: Decision) => void
  blocked: string
  options: Operation[]
}) {
  const [op, pick] = useState(start)
  const [note, record] = useState('')
  const [checked, check] = useState(false)
  const [accept, ack] = useState(false)
  const apply = op === 'sign' || op === 'submit'
  const direct = op === 'sign' || (op === 'submit' && !team)
  const labels = {
    submit: team ? '提交复核' : '生成 Mapping 版本',
    sign: '复核入版',
    return: '退回补证',
    withdraw: '撤回申请',
  }
  const allowed = !!note.trim() && checked && (!apply || !risk || accept) && (!apply || !blocked)
  return (
    <section className="mt-card mt-sign">
      <div className="mt-card-head">
        <h2>{op === 'submit' ? '确认提交' : '审核意见'}</h2>
        <small>{team ? '团队复核' : '本机确认'}</small>
      </div>
      {options.length > 1 && (
        <div className="mt-tabs">
          {options.map((k) => (
            <button
              key={k}
              className={op === k ? 'on' : ''}
              onClick={() => {
                pick(k)
                check(false)
                ack(false)
                record('')
              }}
            >
              {labels[k]}
            </button>
          ))}
        </div>
      )}
      <label>
        {apply ? '处理依据' : '处理原因'}
        <textarea
          maxLength={500}
          value={note}
          rows={3}
          onChange={(e) => {
            record(e.target.value.replace(/[\n\r]+/g, ' '))
            check(false)
          }}
          placeholder={apply ? '确认人、依据、例外和下一步安排' : '写明需补证的业务问题或撤回理由'}
        />
      </label>
      {apply && blocked && <div className="mt-alert">{blocked}</div>}
      {apply && risk && (
        <label className="mt-check">
          <input type="checkbox" checked={accept} onChange={(e) => ack(e.target.checked)} />
          已复核来源风险、追问和联调影响
        </label>
      )}
      <label className="mt-check">
        <input type="checkbox" checked={checked} onChange={(e) => check(e.target.checked)} />
        {direct
          ? '已核实取数结论，确认保存工作簿新版'
          : apply
            ? '本轮依据完整，提交其他成员复核'
            : '确认' + labels[op]}
      </label>
      <button
        className="primary"
        disabled={!allowed}
        onClick={() => submit({ op, note, confirmed: checked, acceptImpact: accept })}
      >
        {labels[op]}
        <ArrowRight size={14} />
      </button>
      <small>
        {direct
          ? '保存新版本，旧版本和引用记录将保留。'
          : apply
            ? '独立复核通过后生成工作簿。'
            : '退回或撤回均保留本次记录。'}
      </small>
    </section>
  )
}
