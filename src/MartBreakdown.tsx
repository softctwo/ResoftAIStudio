import { useState } from 'react'
import { ArrowLeft, ArrowUpRight, CheckCircle2 } from 'lucide-react'
import { decimal, num, titles as fieldTitles, type Result, type Breakdown } from './mart'

type Props = {
  data: Result
  result: { metric: number; rows: Breakdown[] }
  back: () => void
  visit: (group: string) => void
}
export default function MartBreakdown({ data, result, back, visit }: Props) {
  const [selected, choose] = useState(0)
  const m = data.metrics[result.metric]
  const compare = result.rows[selected]
  const unit = m.method === 'sum' ? '元' : '笔'
  const ref = result.rows.find((x) => x.layer === 'pastWire')
  return (
    <div className="mt-calc">
      <div className="mt-heading">
        <div>
          <h3>
            {m.org} · {m.currency}　{m.name}（{unit}）
          </h3>
          <small>
            {m.code}　{m.method === 'sum' ? '金额合计' : '记录笔数'}　
            {m.where ? fieldTitles(data.draft)[m.where] + ' ∈ ' + m.codes : '不附加筛选'}　集市纳入{' '}
            {num(m.rows)} 笔
          </small>
        </div>
        <button className="link" onClick={back}>
          <ArrowLeft size={15} /> 返回指标列表
        </button>
      </div>
      {ref?.tied && (
        <div className="mt-equation">
          {[
            [m.delta, '本次指标 − 集市复算'],
            [ref.delta, '集市复算 − 历史报文复算'],
            [ref.remainder, '历史报文复算 − 历史指标'],
            [m.historyDelta, '本次指标 − 历史指标'],
          ].map(([v, label], i) => (
            <div key={label}>
              <span aria-hidden>{i === 0 ? '' : i === 3 ? '=' : '+'}</span>
              <div>
                <small>{label}</small>
                <b>{decimal(v)}</b>
              </div>
            </div>
          ))}
        </div>
      )}
      <div className="mt-heading">
        <div className="mt-nav">
          {result.rows.map((r, i) => (
            <button key={r.layer} className={selected === i ? 'on' : ''} onClick={() => choose(i)}>
              对照{r.title}
            </button>
          ))}
        </div>
        {ref?.tied && (
          <span className="mt-line">
            <CheckCircle2 size={15} /> 逐笔合计与报表差额已核对
          </span>
        )}
      </div>
      {compare.reason ? (
        <p className="mt-warning">{compare.reason}，暂不按键分摊差额。请先核对异常与机构覆盖。</p>
      ) : (
        <>
          <div className="mt-note mt-line">
            <span>
              集市复算 <b>{decimal(m.expected)}</b>
            </span>
            <span>
              − {compare.title}复算 <b>{decimal(compare.total)}</b>（{num(compare.selected)} 笔）
            </span>
            <span>
              = 净差 <b>{decimal(compare.delta)}</b>
            </span>
            <span>
              　增加 {decimal(compare.increase)}　减少 {decimal(compare.decrease)}　共{' '}
              {num(compare.changes)} 个变动键
            </span>
          </div>
          {!!compare.items.length && (
            <div className="mt-table">
              <table>
                <thead>
                  <tr>
                    <th>业务键</th>
                    <th>集市</th>
                    <th>{compare.title}</th>
                    <th>集市减对照</th>
                    <th>取值位置</th>
                    <th>查看</th>
                  </tr>
                </thead>
                <tbody>
                  {compare.items.map((row) => (
                    <tr key={row.group}>
                      <td>{row.key}</td>
                      <td>{decimal(row.mart)}</td>
                      <td>{decimal(row.other)}</td>
                      <td className="mt-bad">
                        <b>{decimal(row.delta)}</b>
                      </td>
                      <td>{row.refs}</td>
                      <td>
                        {row.linked ? (
                          <button className="link" onClick={() => visit(row.group)}>
                            查异常
                            <ArrowUpRight size={14} />
                          </button>
                        ) : (
                          '—'
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <small>
            {compare.changes === 0
              ? '本指标各键的贡献均无变动。'
              : '按绝对差额排序，展示 ' + num(compare.items.length) + ' 个变动键，合计取自全部变动。'}
            单侧缺行或未纳入时，仅另一侧计入贡献。
          </small>
        </>
      )}
      <small>
        各层明细均按本次公式复算。差额相符只说明金额或笔数能对上，仍需结合原始取数、填报口径和调整底稿核实原因。
      </small>
    </div>
  )
}
