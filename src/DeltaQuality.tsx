import { ShieldAlert } from 'lucide-react'
import { count, label, sides } from './batch'
import { checks } from './quality'
import type { Item, Later, QualityTrace } from './deltas'
import './delta-quality.css'

export function QualityOrigin({ info }: { info?: QualityTrace }) {
  if (!info) return null
  return (
    <details className="dt-rule-origin">
      <summary>
        <ShieldAlert size={16} /> 双侧质量命中 {count(info.total)} 项 · {info.rules.length} 条规则 ·
        原报文一致 {count(info.consistent)} 键
      </summary>
      <p>按键带入全部同口径命中。请核对规则适用条件，再用独立底稿判断哪一侧偏离应报。报文结论保持不变。</p>
      {info.book && (
        <p>
          {info.book.reference} · R{info.book.revision} · {info.book.day}
        </p>
      )}
      {sides.map((s) => (
        <p key={s} title={info[s].sha}>
          {label(s)}　{info[s].name} · R{info[s].revision}　{info[s].file}　底稿 {info[s].sha.slice(0, 12)}
        </p>
      ))}
    </details>
  )
}

export function QualityRows({ info, item }: { info?: QualityTrace; item: Item }) {
  if (!info || !item.quality) return null
  return (
    <div className="dt-rule-evidence">
      <b>同键质量命中 · {item.quality.length} 项</b>
      {item.quality.map((r, i) => {
        const rule = info.rules.find((c) => c.id === r.id)!
        const clause = info.book?.clauses.find((c) => c.id === r.id)
        return (
          <details key={r.id} open={i === 0}>
            <summary>
              {r.id}　{checks[rule.left.check]?.[0]} · {rule.left.field}　
              {r.same ? '双侧同值命中' : '本次' + r.left.state + ' / 基准' + r.right.state}
            </summary>
            <p>
              {rule.left.message} · {rule.left.level}
              {rule.left.skipBlank ? ' · 跳过空值' : ''}
            </p>
            {clause && (
              <p>
                原文 {clause.ref} · {clause.article}　{clause.text}
              </p>
            )}
            <div className="dt-rule-pair">
              {sides.map((side) => {
                const data = r[side]
                return (
                  <div key={side}>
                    <b>
                      {label(side)} · {data.state}　{info[side].wire.record ? '记录' : '源行'}{' '}
                      {side === 'left' ? item.ll : item.rl}
                    </b>
                    {rule[side].arg && <p>参数　{rule[side].arg}</p>}
                    {data.values.map((value, j) => (
                      <p key={j}>
                        {rule.inputs[j][side]}　<code>{JSON.stringify(value)}</code>
                      </p>
                    ))}
                  </div>
                )
              })}
            </div>
          </details>
        )
      })}
      <small>每列最多显示 240 字，完整记录请查看原件。检查条件和例外另按实际触发状态判断。</small>
    </div>
  )
}

export function QualityRetest({ data }: { data?: Later | null }) {
  if (!data?.quality) return null
  const q = data.quality
  return (
    <div className="dt-rule-origin">
      <b>两侧质量复测</b>
      {q.holds.length ? (
        <p>{q.holds.join('、')}。请打开复测批次，在本次和基准原件上完成相同规则、发文和送测范围的测试。</p>
      ) : (
        <>
          <p title={q.token}>
            本次 {q.left?.slice(0, 10)}　基准 {q.right?.slice(0, 10)}　复测依据 {q.token.slice(0, 12)}
          </p>
          <p>逐项查看原命中规则在复测时的检查结果。跳过、未触发或未纳入范围均不能证明已修复。</p>
        </>
      )}
    </div>
  )
}
