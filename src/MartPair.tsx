import { CheckCircle2 } from 'lucide-react'
import { decimal, num, type PairPreview, type PairResult, type View } from './mart'

const literal = (v: string | null) =>
  v === null
    ? '数据库 NULL'
    : v === ''
      ? '空字符串'
      : v !== v.trim() || ['空字符串', '数据库 NULL', '未出现'].includes(v) || v.startsWith('"')
        ? JSON.stringify(v)
        : v

type Props = { proposal: PairPreview; result?: PairResult; view: View }
export default function MartPair({ proposal: p, result, view }: Props) {
  const title = (v: string) => view.titles[v] || v
  const [old, batch] = p.scopes.map((b) => b.batch)
  if (!result)
    return (
      <div className="mt-compare-plan">
        <h3>核对两批原始记录</h3>
        <p>{p.summary}</p>
        <div className="mt-pair-bounds">
          {p.scopes.map((s, i) => (
            <div key={s.batch}>
              <span>
                {i ? '复查批次' : '原批次'} · {s.batch}
              </span>
              <b>{num(p.counts[i])} 笔</b>
              <details>
                <summary>查看只读 SQL</summary>
                <pre>{p.sql[i]}</pre>
              </details>
            </div>
          ))}
        </div>
        <p>
          按 {p.keys.map(title).join('、')}{' '}
          对应两批记录。每批读取两次，核对分组值和各笔取值。组合键为空或重复时会停止配对。
        </p>
        <small>
          读取字段　{p.columns.map(title).join('、')}。仅返回影响本项统计的前 200 笔，含业务原值。
        </small>
      </div>
    )
  const c = result.contribution
  const amount = c.label.startsWith('金额')
  const raw = title(c.target)
  const width = c.keys.length
  const headings = [
    ...c.keys.map(title),
    '变化类型',
    old + ' · ' + raw,
    batch + ' · ' + raw,
    '笔数影响',
    ...(c.label === '笔数影响' ? [] : [c.label]),
  ]
  return (
    <div className="mt-compare-results mt-pair-result">
      <div className="mt-line">
        <span className="mt-pair-ok">
          <CheckCircle2 size={15} />
          复算与复读一致
        </span>
        <span>
          原批次 {num(c.before)} 笔　复查 {num(c.after)} 笔
        </span>
        <b>
          {c.label}　{decimal(c.change)}
        </b>
      </div>
      <p>{p.summary}</p>
      <div className="mt-pair-bounds">
        {c.effects.map((r) => (
          <div key={r.state}>
            <span>
              {r.state} · {num(r.rows)} 笔
            </span>
            <b>{decimal(r.value)}</b>
          </div>
        ))}
      </div>
      <div className="mt-table">
        <table aria-label="两批逐笔影响">
          <thead>
            <tr>
              {headings.map((h, j) => (
                <th key={j} title={result.headers[j]}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {result.rows.map((line, i) => (
              <tr key={i}>
                {line.map((v, j) => {
                  const absent =
                    (line[width] === '仅原批次' && j === width + 2) ||
                    (line[width] === '仅复查批次' && j === width + 1)
                  const isMetric = j > width + 2 || (amount && j > width)
                  const cell = absent ? '未出现' : isMetric && v !== null ? decimal(v) : literal(v)
                  return (
                    <td
                      key={j}
                      className={absent ? 'mt-muted' : j === line.length - 1 ? 'mt-changed-value' : ''}
                    >
                      {cell}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
        {!result.total && <p>两批中没有影响当前统计项的逐笔变化。</p>}
      </div>
      <small>
        共 {num(result.total)} 笔影响记录
        {result.truncated ? '，只显示和导出前 ' + num(result.rows.length) + ' 笔' : ''}。另有 {num(c.matched)}{' '}
        笔同键且未影响本统计项。组内单边出现也可能来自分组迁移。
      </small>
      <small>
        两次取值相符，无法保证跨批次的事务一致性。业务原因请结合加工逻辑与原始材料复核。结果指纹{' '}
        {result.digest.slice(0, 16)}
      </small>
    </div>
  )
}
