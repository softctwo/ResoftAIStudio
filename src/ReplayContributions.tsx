import { FileDown, GitCompareArrows, ListTree } from 'lucide-react'
import { label, type Flow, type Part, type Trace, type Row } from './delta-replay'
import './replay-contributions.css'

export type ExportParts = (row: Row, version: number) => void

export function Balance({ t, side, pick }: { t: Trace; side: string; pick: (s: string) => void }) {
  if (!t.reconciliation) return null
  const names = ['', '本次', '基准', '两侧']
  const total = (s: string) =>
    t.reconciliation!.reduce(
      (n, a) =>
        n + (s === '本次' ? a.current : s === '基准' ? a.baseline : a.current + a.baseline - a.unresolved),
      0,
    )
  return (
    <section className="rcp-total">
      <div className="dml-title">
        <GitCompareArrows size={15} />
        <b>按报送侧核对</b>
        <small>
          V{t.editions[0].version} 对应{t.config.linkedSide} · 本次减基准 · 元
        </small>
        <span className="dl-gap" />
        <div className="dml-switch">
          {names.map((s) => (
            <button key={s} aria-pressed={s === side} onClick={() => pick(s)}>
              {s ? s + '待核 ' + total(s) : '不限报送侧'}
            </button>
          ))}
        </div>
      </div>
      {t.reconciliation.map((x) => (
        <div className="rcp-values" key={x.currency}>
          <span>
            <small>{x.currency || '未分币种'} · 可核实</small>
            <b>{x.count} 项</b>
          </span>
          <span>
            <small>报送差额</small>
            <b>{x.reported}</b>
          </span>
          <span>
            <small>回放差额</small>
            <b>{x.computed}</b>
          </span>
          <span>
            <small>净余差</small>
            <b>{x.residual}</b>
          </span>
          <span>
            <small>逐项余差绝对值之和</small>
            <b>{x.gross}</b>
          </span>
          <span>
            <small>单侧或两侧超差</small>
            <b className={x.unresolved ? 'dml-warn' : ''}>{x.unresolved} 项</b>
          </span>
        </div>
      ))}
    </section>
  )
}

function Original({ term, obs }: { term: Flow; obs: Part }) {
  return (
    <details className="rcp-input">
      <summary>
        <span>
          <b>{term.system}</b>　{term.physical}.{term.field || '唯一流水'}
        </span>
        <span>
          {term.way} · {term.op}　{term.unit} → {term.dest}
        </span>
        <span>{obs.count ? obs.count + ' 行' : obs.status}</span>
        <b>{label(obs.subtotal)}</b>
      </summary>
      <div className="rcp-detail">
        <span>
          取数来源第 {term.sourceLine} 行　{term.alias} · {term.role}　{term.join.filter(Boolean).join(' = ')}
        </span>
        <span>
          条件　{term.predicate || '全量'}　无匹配{term.missing} · 多余行{term.extra}
          {term.group && ' · 排重组 ' + term.group}
        </span>
        <span>
          字段组成第 {term.line} 行　{term.evidence || '未登记依据'}
        </span>
        {!!obs.count && (
          <small>
            原行示例 · 前 {obs.examples.length} 行　{term.identity.join(' / ')}
          </small>
        )}
        {obs.examples.map((x) => (
          <div className="rcp-example" key={x.line}>
            <span>第 {x.line} 行</span>
            <span>{x.keys.join(' / ')}</span>
            <span>
              {label(x.raw)} {term.unit}
            </span>
            <b>
              计入 {x.amount} {term.dest}
            </b>
          </div>
        ))}
      </div>
    </details>
  )
}

export function Contributions({ t, row, exportParts }: { t: Trace; row: Row; exportParts?: ExportParts }) {
  const calc = row.reconciliation
  const m = row.movement
  const [a, b] = t.editions
  return (
    <>
      {calc && (
        <div className={'rcp-gap' + (calc.unresolved.length ? ' warn' : '')}>
          <div className="dml-title">
            <b>{calc.unresolved.length ? calc.unresolved.join('、') + '待核' : '两侧均在容差内'}</b>
            <span>
              报送差额 {calc.reported} = 回放差额 {calc.computed} + 余差{' '}
              {calc.residual.startsWith('-') ? '（' + calc.residual + '）' : calc.residual} 元
            </span>
          </div>
          <span>
            报送减对应回放　本次 <b>{calc.current}</b> 元　基准 <b>{calc.baseline}</b> 元　·　单侧容差{' '}
            {t.tolerance} 元
          </span>
          {!!calc.unresolved.length && (
            <span>按对应侧核实实际版本、调前底稿与补录台账。两侧偏差可能相抵，不能仅凭净额判定原因。</span>
          )}
        </div>
      )}
      {m && (
        <div className="rcp-change">
          <div className="dml-title">
            <ListTree size={16} />
            <b>来源贡献变化</b>
            <small>同一快照 · 以系统和物理表识别来源</small>
            <span className="dl-gap" />
            <b>
              V{b.version} − V{a.version}　{m.total} {m.unit}
            </b>
          </div>
          <div className="rpv-data">
            <div className="rcp-flow">
              <div>
                <span>系统 / 物理表</span>
                <span>取数逻辑</span>
                <span>V{a.version} 小计</span>
                <span>V{b.version} 小计</span>
                <span>变化（{m.unit}）</span>
              </div>
              {m.sources.map((s) => (
                <div key={s.ref} className={s.delta === '0' ? '' : 'changed'}>
                  <span>
                    {s.system} · {s.physical}
                  </span>
                  <span>{s.change}</span>
                  {s.amounts.map((n, j) => (
                    <span key={j}>
                      {s.change === (j ? '移除来源' : '新增来源') ? (
                        '未纳入'
                      ) : (
                        <>
                          <small>{s.rows[j]} 行</small>　{n}
                        </>
                      )}
                    </span>
                  ))}
                  <b>{s.delta}</b>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
      {row.values.map((p, i) => {
        const e = t.editions[i],
          c = e.columns[row.index]
        if (!p.parts || !c.terms) return null
        return (
          <div key={e.version} className="rcp-version">
            <div className="dml-title">
              <b>
                V{e.version}　{c.target}
              </b>
              <span>
                合计 {label(p.raw)} {c.terms[0].dest}
              </span>
              <small>展开查看原行样本和取数条件</small>
              <span className="dl-gap" />
              {exportParts && !p.error && (
                <button className="link" onClick={() => exportParts(row, e.version)}>
                  <FileDown size={14} />
                  导出 V{e.version} 逐笔贡献
                </button>
              )}
            </div>
            {p.parts.map((part, n) => (
              <Original key={n} term={c.terms![n]} obs={part} />
            ))}
          </div>
        )
      })}
      {exportParts && row.values.some((p) => p.parts && !p.error) && (
        <small>导出会重新核实原件。Excel 含业务键、流水号与原值，仅用于项目内部调查。</small>
      )}
    </>
  )
}
