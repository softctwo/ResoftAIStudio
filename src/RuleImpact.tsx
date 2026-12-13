import { useState } from 'react'
import { ArrowLeft, ArrowRight, GitCompare, Plus } from 'lucide-react'
import { checks } from './quality'
import {
  dependencies,
  here,
  type Analysis,
  type Draft,
  type EffectRule,
  type Fixture,
  type RuleEffects,
} from './rulebook'
import './rule-impact.css'

function Spec({ title, rule }: { title: string; rule: EffectRule | null }) {
  return (
    <div>
      <small>{title}</small>
      {rule ? (
        <>
          <strong>
            {rule.field}　{checks[rule.check]?.[0] || rule.check}
          </strong>
          {rule.arg && <code>{rule.arg}</code>}
          <small>
            {rule.level} · {rule.skipBlank ? '跳过空值' : '检查空值'} · {rule.id}
          </small>
        </>
      ) : (
        <strong>无对应自动检查</strong>
      )}
    </div>
  )
}
function Values({ row }: { row: Record<string, string> }) {
  return (
    <div className="ri-values">
      {Object.entries(row).map(([k, v]) => (
        <code key={k}>
          {k}={JSON.stringify(v)}
        </code>
      ))}
    </div>
  )
}
function RuleImpactEntry({
  item,
  plan,
  analysis,
  back,
  promote,
}: Omit<Props, 'effects'> & { item: RuleEffects['items'][number] }) {
  const { candidate, proposed, result } = item
  const ix = analysis.items.findIndex((c) => c.id === item.ref)
  const clause = analysis.items[ix]
  const target = proposed ? plan.items[ix].rules.find((r) => r.id === proposed.id) : undefined
  const tests = target ? plan.tests[target.id] || [] : []
  return (
    <div className="ri-entry">
      <div className="mt-subhead">
        <b>
          {here(clause)}　{item.status}
        </b>
        {back && (
          <button className="link" onClick={() => back(item.ref)}>
            <ArrowLeft size={14} />
            返回条款
          </button>
        )}
      </div>
      <p>{clause.text}</p>
      <div className="ri-spec">
        <Spec title="原文初选" rule={candidate} />
        <ArrowRight size={15} />
        <Spec title="本版规则" rule={proposed} />
      </div>
      {result ? (
        <>
          <p>
            同组验算 {result.tested} 个样例　减少命中 {result.fewer}　增加命中 {result.more}　适用变化{' '}
            {result.scope}
          </p>
          {!result.samples.length && <p>当前样例中未发现判定变化。请核对级别、检查范围及未覆盖的边界。</p>}
          {!!result.samples.length && (
            <div className="ri-samples">
              {result.samples.map((s, i) => {
                const keys = target ? dependencies(target) : []
                const exists = tests.some((t) => keys.every((k) => t.values[k] === s.values[k]))
                return (
                  <div key={i}>
                    <div className="mt-subhead">
                      <strong>
                        {s.kind}　{s.before} → {s.after}
                      </strong>
                      <small>{s.label}</small>
                      {target && promote && s.reusable && (
                        <button
                          className="link"
                          disabled={exists || tests.length >= 12}
                          onClick={() =>
                            promote(target.id, {
                              name: '口径核实 · ' + s.kind + ' ' + (i + 1),
                              values: Object.fromEntries(keys.map((k) => [k, s.values[k]])),
                              want: '',
                            })
                          }
                        >
                          {!exists && tests.length < 12 && <Plus size={14} />}
                          {exists ? '已有同值用例' : tests.length >= 12 ? '用例已满' : '转为回归用例'}
                        </button>
                      )}
                    </div>
                    <Values row={s.values} />
                    {result.grouped && (
                      <details>
                        <summary>唯一性需同组核对</summary>
                        {s.others.length ? (
                          s.others.map((t, n) => <Values row={t} key={n} />)
                        ) : (
                          <p>请根据两侧检查的造数样例重建同组数据。</p>
                        )}
                      </details>
                    )}
                  </div>
                )
              })}
            </div>
          )}
        </>
      ) : (
        <p>
          {proposed
            ? '请核对新增检查的发文依据和适用范围。'
            : '请核实该项是否由其他检查、原系统或人工程序覆盖。'}
          无法逐项配对，未计入双向验算。
        </p>
      )}
      {plan.items[ix].reason && <p>业务依据　{plan.items[ix].reason}</p>}
    </div>
  )
}
type Props = {
  analysis: Analysis
  plan: Draft
  effects: RuleEffects
  back?: (ref: string) => void
  promote?: (id: string, example: Fixture) => void
}
export function RuleImpact({ effects: e, ...props }: Props) {
  const [id, pick] = useState(0)
  const index = id < e.items.length ? id : 0
  return (
    <section className="ri-card" aria-label="初选口径变化">
      <div className="mt-subhead">
        <h3>
          <GitCompare size={16} />
          初选口径变化
        </h3>
        <span>
          修改 {e.modified}　移出自动检查 {e.removed}　新增 {e.added}
        </span>
      </div>
      <p>两侧使用相同合成数据逐项验算。原文初选仅供对照。每类每项最多列出 3 个例子，数量不代表业务笔数。</p>
      <div className="ri-totals">
        <div>
          <small>合成样例</small>
          <b>{e.tested}</b>
        </div>
        <div>
          <small>减少命中</small>
          <b>{e.fewer}</b>
        </div>
        <div>
          <small>增加命中</small>
          <b>{e.more}</b>
        </div>
        <div>
          <small>适用变化</small>
          <b>{e.scope}</b>
        </div>
      </div>
      {e.items.length > 1 && (
        <select aria-label="选择口径变化" value={index} onChange={(ev) => pick(Number(ev.target.value))}>
          {e.items.map((r, i) => (
            <option value={i} key={i}>
              {r.ref} · {r.status} · {(r.proposed || r.candidate)?.field} · {(r.proposed || r.candidate)?.id}
            </option>
          ))}
        </select>
      )}
      <RuleImpactEntry {...props} item={e.items[index]} />
    </section>
  )
}
