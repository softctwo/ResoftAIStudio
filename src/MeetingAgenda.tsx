import { CircleCheck, ClipboardList, ListFilter, NotebookPen } from 'lucide-react'
import { MeetingReview } from './MeetingReview'
import { BoundaryCheck } from './MeetingBoundary'
import { type Call } from './meeting'
import { MeetingLinks } from './MeetingLinks'
import { scope, type Index, type Plan, type Session } from './meeting'

export function MeetingAgenda({
  project,
  model,
  call,
  session: s,
  data,
  update,
  open,
}: {
  project: string
  model: boolean
  call: Call
  session: Session
  data: Index
  update: (v: Partial<Plan>) => void
  open: (filter: string, id?: string) => void
}) {
  const { plan: p, analysis: a } = s
  const progress = data.topics.filter((t) => p.topics[t.id]?.trim()).length
  const stats = [
    ['全部字段', a.fields.length, ''],
    ['有原话依据', a.fields.filter((f) => f.suggestion.risk === '有依据').length, '有依据'],
    ['需复核', a.fields.filter((f) => f.suggestion.risk === '需复核').length, '需复核'],
    ['待追问', p.picks.filter((d) => d.action === '待追问').length, '待追问'],
    ['口径冲突', a.fields.filter((f) => f.suggestion.risk === '冲突').length, '冲突'],
  ] as const
  return (
    <div className="mt-prep">
      <div className="mt-main">
        <section className="mt-card mt-topics">
          <div className="mt-card-head">
            <div>
              <ClipboardList size={17} />
              <h2>核实业务口径</h2>
            </div>
            <span className="mt-label">{progress} / 5 已填写</span>
          </div>
          {data.topics.map((t) => {
            const proof = a.topics[t.id]
            return (
              <label key={t.id} className="mt-topic">
                <div>
                  <b>{t.label}</b>
                  {proof?.line && p.topics[t.id] === proof.value ? (
                    <span className="mt-label good">P{proof.line} 原话</span>
                  ) : p.topics[t.id] ? (
                    <span className="mt-label">人工补充</span>
                  ) : (
                    <span className="mt-label warn">待核实</span>
                  )}
                </div>
                <small>{t.question}</small>
                <textarea
                  rows={2}
                  maxLength={600}
                  value={p.topics[t.id] || ''}
                  placeholder={'填写' + t.label + '的确认结论'}
                  onChange={(e) =>
                    update({ topics: { ...p.topics, [t.id]: e.target.value.replace(/[\r\n]+/g, ' ') } })
                  }
                />
              </label>
            )
          })}
        </section>
        <MeetingLinks {...{ a, p, update }} />
      </div>
      <div className="mt-scope">
        <section className="mt-card">
          <div className="mt-card-head">
            <div>
              <NotebookPen size={17} />
              <h2>原话研判</h2>
            </div>
            <small>{a.lines.length} 段</small>
          </div>
          <b>
            {a.target.label} · {a.target.table}
          </b>
          <small>{a.target.scene}</small>
          <small>{scope(a)}</small>
          <div className="mt-stats">
            {stats.map(([label, num, k]) => (
              <button key={label} onClick={() => open(k)} disabled={!num}>
                <span>{label}</span>
                <strong>{num}</strong>
              </button>
            ))}
          </div>
          <MeetingReview {...{ s, model, call, update, open }} />
          {a.risk.map((r) => (
            <div className="mt-caution" key={r}>
              {r}
            </div>
          ))}
          <small>统计项可交叉。点选数量进入对应字段，核实取数和引用段落。</small>
        </section>
        <section className="mt-card">
          <div className="mt-card-head">
            <div>
              <ListFilter size={17} />
              <h2>取数范围</h2>
            </div>
            {p.predicate && p.predicate === a.predicate && <span className="mt-label good">原话提取</span>}
          </div>
          {a.target.predicate && <small>原有过滤　{a.target.predicate}</small>}
          <label>
            过滤条件
            <input
              className="mt-code"
              maxLength={1200}
              placeholder="如 LEDGER_DAY = :date"
              disabled={p.allRows}
              value={p.predicate}
              onChange={(e) => update({ predicate: e.target.value.replace(/[\t\r\n]+/g, ' ') })}
            />
          </label>
          <label className="mt-check">
            <input
              type="checkbox"
              checked={p.allRows}
              onChange={(e) =>
                update({
                  allRows: e.target.checked,
                  predicate: e.target.checked ? '' : a.predicate || a.target.predicate,
                })
              }
            />
            上游已按范围和时点筛选，全量取数
          </label>
          <small>可用 AND、IN、IS NULL 等受限条件。:date 为报告日期，:day8 为八位日期。</small>
          <BoundaryCheck {...{ project, call, session: s, update }} />
        </section>
        <details className="mt-card mt-notes">
          <summary>
            <CircleCheck size={16} />
            核对纪要原文 · {a.lines.length} 段
          </summary>
          <div>
            {a.lines.map((v, i) => (
              <p key={i}>
                <strong>P{i + 1}</strong>　{v}
              </p>
            ))}
          </div>
        </details>
      </div>
    </div>
  )
}
