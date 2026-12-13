import { GitMerge } from 'lucide-react'
import type { Analysis, Plan, Impact } from './meeting'

export function MeetingLinks({
  a,
  p,
  impact,
  update,
}: {
  a: Analysis
  p: Plan
  impact?: Impact
  update?: (v: Partial<Plan>) => void
}) {
  if (!a.joins?.length) return null
  return (
    <section className="mt-card ml-proof">
      <div className="mt-card-head">
        <div>
          <GitMerge size={17} />
          <h2>多源关联依据</h2>
        </div>
        <small>
          {p.joins?.filter((j) => j.ack).length || 0} / {a.joins.length} 已核对
        </small>
      </div>
      {a.joins.map((j, i) => {
        const o = j.origin
        const decision = p.joins?.[i]
        const approved = decision?.ack === true
        const used = impact?.joins?.find((x) => x.origin.table === o.table)
        const targets = a.fields.filter((f) => used?.fields.includes(f.id)).map((f) => f.name)
        const anchors = a.fields.filter((f) => used?.anchors.includes(f.id)).map((f) => f.field)
        return (
          <div className="ml-contract" key={o.table}>
            <div className="mt-subhead">
              <b>{o.system}</b>
              <span className={'mt-label ' + (j.errors.length ? 'warn' : approved ? 'good' : '')}>
                {j.errors.length ? '待取证' : approved ? '已核对' : impact ? '本轮未用' : '待核对'}
              </span>
            </div>
            <small>
              {o.id ? '客户字典 V' + o.version : '访谈提供'} · {j.size} 列
            </small>
            <div className="ml-edge">
              <b>{a.origin.table}</b>
              <small>左关联</small>
              <b>{o.table}</b>
              {j.left &&
                j.left.split(',').map((l, k) => (
                  <div className="ml-match" key={k}>
                    <code>{l}</code>
                    <span>=</span>
                    <code>{j.right.split(',')[k]}</code>
                  </div>
                ))}
            </div>
            {j.line > 0 && (
              <p className="ml-quote">
                <b>P{j.line}</b> {a.lines[j.line - 1]}
              </p>
            )}
            {j.refs.length > 1 && (
              <details>
                <summary>其余说法 · {j.refs.length - 1}</summary>
                {j.refs.slice(0, -1).map((n) => (
                  <p key={n}>
                    P{n}　{a.lines[n - 1]}
                  </p>
                ))}
              </details>
            )}
            {j.errors.length ? (
              <div className="mt-alert">{j.errors.join('。')}。请补充原话，或在字段核实中保留追问。</div>
            ) : (
              <>
                {j.risk.length > 0 && <small>{j.risk.join('。')}</small>}
                {update && (
                  <label className="mt-check">
                    <input
                      type="checkbox"
                      aria-label={'核对关联 ' + o.table}
                      checked={approved}
                      onChange={(e) =>
                        update({
                          joins: p.joins?.map((d, k) => (i === k ? { ...d, ack: e.target.checked } : d)),
                        })
                      }
                    />
                    已核对键对、时点、右表唯一性与未命中处理
                  </label>
                )}
                {used && (
                  <>
                    <small>取值目标　{targets.join('、')}</small>
                    <small>登记关联的目标字段　{anchors.join('、')}</small>
                  </>
                )}
              </>
            )}
          </div>
        )
      })}
      {update && <small>只勾选本轮用于取数的表。键值按文本精确匹配，联调时复查关联覆盖。</small>}
    </section>
  )
}
