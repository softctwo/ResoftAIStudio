import { useState } from 'react'
import { Search, FileSearch } from 'lucide-react'
import { amount } from './batch'
import { codeTarget, type Outcome, type Group } from './grid-axis'

export default function ResultTable({ out, drill }: { out: Outcome; drill?: (r: Group) => void }) {
  const [state, change] = useState('')
  const [q, search] = useState('')
  const list = out.outcomes.filter(
    (c) =>
      (!state || c.status === state) &&
      [c.code, ...c.titles, ...c.values].some((v) => v.toLowerCase().includes(q.trim().toLowerCase())),
  )
  return (
    <>
      <div className="ga-stats">
        <strong>
          已归类 {out.selected} / {out.outcomes.length} 行
        </strong>
        {Object.entries(out.stats).map(([k, n]) => (
          <button key={k} aria-pressed={k === state} onClick={() => change(state === k ? '' : k)}>
            {k} <b>{n}</b>
          </button>
        ))}
        <button
          className="link"
          onClick={() => {
            search('')
            change('')
          }}
        >
          全部
        </button>
      </div>
      <div className="ga-filter">
        <label>
          <Search size={14} />
          <input
            aria-label="检索本列结果"
            value={q}
            onChange={(e) => search(e.target.value)}
            placeholder="按行码、名称或原值查找"
          />
        </label>
        <small>本次差额按表减明细，基准差额按明细减表。金额均为元。</small>
      </div>
      <div className="ga-wrap">
        <table>
          <thead>
            <tr>
              <th>行码与报表项目</th>
              <th>
                本次报表<small>明细汇总</small>
              </th>
              <th>
                基准报表<small>明细汇总</small>
              </th>
              <th>本次差额</th>
              <th>明细净差</th>
              <th>基准差额</th>
              <th>核对结果</th>
            </tr>
          </thead>
          <tbody>
            {list.map((c) => (
              <tr key={c.k}>
                <td>
                  <b>{codeTarget(c)}</b>
                  <small>{c.addresses.map((a) => a || '无').join(' · ')}</small>
                  {c.values.length > 0 && (
                    <small>
                      {c.values.slice(0, drill ? 3 : undefined).join('、')}
                      {drill && c.values.length > 3 ? ' 等 ' + c.values.length + ' 项' : ''}
                    </small>
                  )}
                </td>
                <td>
                  {amount(c.left)}
                  <small>{amount(c.amounts[0])}</small>
                </td>
                <td>
                  {amount(c.right)}
                  <small>{amount(c.amounts[1])}</small>
                </td>
                <td>{amount(c.initialGap)}</td>
                <td>{amount(c.net)}</td>
                <td>{amount(c.priorGap)}</td>
                <td>
                  <b className={c.status === '两侧对平' ? 'ga-ok' : c.values.length ? 'ga-attn' : ''}>
                    {c.status}
                  </b>
                  {c.hold ? (
                    <small>{c.hold}</small>
                  ) : (
                    c.values.length > 0 && (
                      <>
                        <small>{c.counts.join(' / ')} 行</small>
                        {drill && (
                          <button className="link" onClick={() => drill(c)}>
                            <FileSearch size={14} />
                            逐笔穿透
                          </button>
                        )}
                      </>
                    )
                  )}
                </td>
              </tr>
            ))}
            {!list.length && (
              <tr>
                <td colSpan={7}>当前筛选没有匹配的行。</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <p className="ga-note">
        未建立对应、另核及明细待核的项目不计为对平。已说明原因并排除 {Object.keys(out.excluded).length}{' '}
        个原值。未将合计与分项相加。
      </p>
    </>
  )
}
