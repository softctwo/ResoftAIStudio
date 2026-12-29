import { compound } from './trigger-fields'
import { useState } from 'react'
import { ChevronDown, ListFilter, Search } from 'lucide-react'
import { count, TEXT_MAX_ROWS } from './batch'
import type { Detail, ConditionStats } from './quality'
import { Inspect } from './QualityRows'
import './condition-review.css'

const blocked = (s: ConditionStats) => !s.triggered || !!(s.holds || s.unknown)

export function ConditionReview({ run, project }: { run: Detail; project: string }) {
  const states = run.summary!.conditions || []
  const pending = states.filter(blocked)
  const [expanded, expand] = useState(!!pending.length)
  const [chosen, select] = useState(pending[0]?.id || states[0]?.id)
  const [raw, setRaw] = useState('')
  const [line, view] = useState(0)
  if (!states.length) return null
  const all = (key: 'triggered' | 'unknown' | 'holds' | 'inactive') =>
    count(states.reduce((total, s) => total + s[key], 0))
  const exempt = states.reduce((total, s) => total + (s.exempt || 0), 0)
  const item = states.find((s) => s.id === chosen) || states[0]
  const focus = Array.from(new Set([...item.pending.map((v) => v.line), ...item.examples]))
    .sort((a, b) => a - b)
    .slice(0, 8)
  const checkLine = Number(raw)
  const selected = (id: string) => {
    select(id)
    setRaw('')
  }
  return (
    <section className={'qa-conditions' + (pending.length ? ' needs-work' : '')} aria-label="条件覆盖">
      <button type="button" className="qc-title" onClick={() => expand(!expanded)} aria-expanded={expanded}>
        <ListFilter size={17} />
        <b>条件覆盖</b>
        <span>
          {states.length} 条规则　触发 {all('triggered')} 项　未触发 {all('inactive')} 项{' '}
          {!!exempt && <>　符合例外 {count(exempt)} 项</>}
        </span>
        <strong>{pending.length ? '待核 ' + pending.length + ' 条规则' : '已统计触发范围'}</strong>
        <ChevronDown size={17} />
      </button>
      {expanded && (
        <>
          <div className="qc-target">
            {states.length > 1 && (
              <label>
                选择条件规则
                <select aria-label="选择条件规则" value={item.id} onChange={(e) => selected(e.target.value)}>
                  {[...pending, ...states.filter((s) => !blocked(s))].map((s) => (
                    <option value={s.id} key={s.id}>
                      {blocked(s) ? '待核 · ' : ''}
                      {s.id}　{s.field}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <div>
              <b>
                {item.id}　{item.field}{' '}
                {run.config.plan.rules.some((r) => r.id === item.id && r.check === 'blank_when')
                  ? '禁填'
                  : '必填'}
              </b>
              <p>触发条件　{item.condition}</p>
              {run.config.plan.rules.some((r) => r.id === item.id && compound(r.check)) && (
                <small>符合例外 {count(item.exempt || 0)} 项，另核实凭据</small>
              )}
            </div>
            <dl>
              {(
                [
                  ['实际触发', item.triggered],
                  ['未触发', item.inactive],
                  ['触发值待核', item.unknown],
                  ['历史异常未重验', item.holds],
                ] as const
              ).map(([label, n], i) => (
                <div className={(i === 0 && !n) || (i > 1 && n) ? 'caution' : ''} key={label}>
                  <dt>{label}</dt>
                  <dd>{count(n)}</dd>
                </div>
              ))}
            </dl>
          </div>
          {(blocked(item) || !!item.exempt) && (
            <div className="qc-help">
              {!item.triggered && <p>没有触发样本。核对提取范围和码值，补充能覆盖此条件的材料。</p>}
              {!!item.unknown && <p>触发字段为空、含异常空白或不可见字符，请回查源记录。</p>}
              {!!item.holds && (
                <p>曾经报错的业务键本轮没有实际检查。请核实状态变更依据，不能据此认定修复。</p>
              )}
              {!!item.exclusions?.length && (
                <div className="qa-line">
                  <b>核对例外源行</b>
                  {item.exclusions.map((n) => (
                    <button type="button" key={n} className="qa-chip" onClick={() => view(n)}>
                      第 {count(n)} 行
                    </button>
                  ))}
                </div>
              )}
              {(!!focus.length || !!item.exempt) && (
                <>
                  <div className="qa-line">
                    {!!focus.length && <b>核对源行</b>}
                    {focus.map((n) => (
                      <button type="button" key={n} className="qa-chip" onClick={() => view(n)}>
                        第 {count(n)} 行
                      </button>
                    ))}
                    <form
                      onSubmit={(e) => {
                        e.preventDefault()
                        view(checkLine)
                      }}
                    >
                      <input
                        type="text"
                        inputMode="numeric"
                        placeholder="其他源行号"
                        aria-label="待核源行号"
                        value={raw}
                        onChange={(e) => setRaw(e.target.value)}
                        maxLength={String(TEXT_MAX_ROWS).length}
                      />
                      <button
                        className="secondary"
                        disabled={!/^\d+$/.test(raw) || !checkLine || checkLine > TEXT_MAX_ROWS}
                      >
                        <Search size={14} />
                        查原行
                      </button>
                    </form>
                  </div>
                  <small>
                    仅列部分示例，完整行号见内部底稿。
                    {!!item.holds && !!(item.unknown || item.exempt) && '各清单可能重叠，请勿相加。'}
                  </small>
                </>
              )}
              {line > 0 && (
                <Inspect
                  project={project}
                  run={run}
                  hit={{ rule: item.id, conditionLine: line, reason: item.condition, change: '核对触发条件' }}
                  close={() => view(0)}
                />
              )}
            </div>
          )}
          {!blocked(item) && (
            <p className="qc-info">通过率只计算条件成立的记录。触发列的合法取值请另配码值规则核实。</p>
          )}
        </>
      )}
    </section>
  )
}
