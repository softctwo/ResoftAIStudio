import { GitFork, ListChecks, Sigma } from 'lucide-react'
import type { Plan } from './extract'
import type { Review } from './pgEvidence'
import './pgAssembly.css'

const columns = (names: string[]) => (
  <thead>
    <tr>
      {names.map((name) => (
        <th key={name} scope="col">
          {name}
        </th>
      ))}
    </tr>
  </thead>
)
const rowName = (i: number) => 'source_' + (i + 1) + '.csv'
export function Controls({ plan }: { plan: Plan }) {
  const terms = plan.terms || []
  const targets = [...new Set(terms.map((t) => t.target))]
  return (
    <div className="pga pga-program">
      <h4>
        <GitFork size={16} />
        来源与取数范围
      </h4>
      <div className="pga-data">
        <table>
          {columns(['输入文件', '上游系统与物理表', '来源角色', '筛选条件与流水键', '未命中', '选外行'])}
          <tbody>
            {plan.sources.map((s, i) => (
              <tr key={s.key}>
                <td>
                  <code>{rowName(i)}</code>
                  <small>{s.table}</small>
                </td>
                <td>
                  {s.system}
                  <small>{s.physical}</small>
                </td>
                <td>
                  {s.role}
                  {s.group && <small>防重组 · {s.group}</small>}
                </td>
                <td>
                  <code>{s.condition || '全量'}</code>
                  {!!s.identity?.length && <small>{s.identity.join(' + ')}</small>}
                </td>
                <td>{s.missing || '—'}</td>
                <td>{s.extra || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <h4>
        <Sigma size={16} />
        分路小计与单位换算
      </h4>
      {targets.map((key) => {
        const parts = terms.filter((t) => t.target === key)
        const first = parts[0]
        return (
          <section key={key}>
            <div>
              <b>{key}</b>
              <small>
                映射第 {first.mapping} 行 · {first.targetUnit}
              </small>
            </div>
            {parts.map((t) => (
              <span key={t.row}>
                <b>{t.sign === 1 ? '+' : '−'}</b>
                {t.op}　{plan.sources[t.lane].table}
                {t.column && '.' + t.column}
                <small>
                  {t.unit === t.targetUnit ? t.unit : t.unit + ' → ' + t.targetUnit}　组成第 {t.row} 行
                </small>
              </span>
            ))}
          </section>
        )
      })}
      <p>
        主表与各路明细按完整业务键关联。每路先独立汇总，经确认的缺行策略不能用于空金额。主表金额、属性单值和明细小计均按取数版本保留方向和精度。
      </p>
    </div>
  )
}

export function Coverage({ review: { receipt: r, summary: s } }: { review: Review }) {
  if (!r.coverage?.length) return null
  const count = (n: number) => n.toLocaleString('zh-CN')
  return (
    <div className="pga pga-receipt">
      <h4>
        <ListChecks size={16} />
        回执中的来源覆盖
      </h4>
      <div className="pga-data">
        <table>
          {columns(['来源', '读取', '筛入', '选外行', '来源组', '命中主表', '未命中主表'])}
          <tbody>
            {r.coverage.map((v, i) => (
              <tr key={i}>
                <td>
                  <code>{r.sources[i].file}</code>
                  {s.lanes?.[i] && (
                    <small>
                      {s.lanes[i].system} · {s.lanes[i].role}
                    </small>
                  )}
                </td>
                <td>{count(r.sources[i].rows)}</td>
                <td>{count(v.selected)}</td>
                <td className={v.outside ? 'pga-warning' : ''}>{count(v.outside)}</td>
                <td>{count(v.groups)}</td>
                <td>{count(v.matched)}</td>
                <td className={v.matched < r.verified ? 'pga-warning' : ''}>
                  {count(r.verified - v.matched)}
                  {v.matched < r.verified && s.lanes?.[i] && <small>{s.lanes[i].missing}</small>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>
        {s.local?.coverage === true
          ? '已与本地联调逐路核对。'
          : s.local?.coverage === false
            ? '覆盖数量与本地联调不符，请核实两侧取数范围。'
            : '覆盖数量来自执行机回执。'}
        选外行为筛入后未关联主表的原行。未命中按主表行数统计，按零处理前仍需确认快照完整。
      </p>
    </div>
  )
}
