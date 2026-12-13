import { useState } from 'react'
import { ArrowUpRight, CheckCircle2, ChevronRight, FileSearch, OctagonAlert, Search } from 'lucide-react'
import { amount, count, keyLabel, sides, label } from './batch'
import { description, type OriginProps, type Result } from './grid-breakdown'

const meaning: Record<string, string> = {
  待核实: '同一业务键有重复、缺失、无效金额或范围不明。先纠正数据，这些键没有参与金额合计。',
  转入范围: '同一业务键两侧均存在，只有本次符合筛选范围。核实分类、机构或币种变化。',
  转出范围: '同一业务键两侧均存在，只有基准符合筛选范围。核实分类、机构或币种变化。',
  仅本次有: '基准批次未找到相同的业务键，请先排查漏送、范围和业务键定义。',
  仅基准有: '本次批次未找到相同的业务键，请核实纳入条件、缺失记录或业务键变化。',
  范围内等额: '两侧均纳入，金额相同。属性或规则问题仍须另查。',
}
function message(r: Result) {
  if (r.warnings.length) return '复算未完成'
  if (r.balanced) return '两侧各自对平'
  if (r.report === r.net) return '净差相同，两侧偏差相抵'
  return '仍有表内外差额'
}

export default function Contributions({
  result: r,
  investigate,
}: {
  result: Result
  investigate: OriginProps['investigate']
}) {
  const [selected, choose] = useState('')
  const [query, find] = useState('')
  const group =
    r.buckets.find((b) => b.label === selected) || r.buckets.find((b) => b.label === '待核实') || r.buckets[0]
  const partial = !!r.warnings.length
  const visible =
    group?.items.filter((x) => x.key.join(' ').toLowerCase().includes(query.trim().toLowerCase())) || []
  const met = !!r.balanced
  return (
    <>
      <div className="gi-lead">
        <b className={met ? 'is-good' : 'is-attention'}>
          {met ? <CheckCircle2 size={16} /> : <OctagonAlert size={16} />}
          {message(r)}
        </b>
        <span>{description(r)}</span>
      </div>
      {partial && (
        <div className="gi-warning">
          {r.warnings.join('。')}。
          {Object.entries(r.blockers)
            .map(([k, n]) => k + ' ' + count(n))
            .join(' · ')}
        </div>
      )}
      <div className="gi-math" aria-label="表样与明细差额分解">
        <div>
          <span>报表差额</span>
          <strong>{amount(r.report)}</strong>
          <small>本次表 − 基准表</small>
        </div>
        <i>{partial ? '' : '='}</i>
        <div>
          <span>本次表内外差</span>
          <strong>{amount(r.initialGap)}</strong>
          <small>本次表 − 本次明细</small>
        </div>
        <i>{partial ? '' : '+'}</i>
        <div>
          <span>{partial ? '可算键净差' : '明细净差'}</span>
          <strong>{amount(r.net)}</strong>
          <small>本次明细 − 基准明细</small>
        </div>
        <i>{partial ? '' : '+'}</i>
        <div>
          <span>基准表内外差</span>
          <strong>{amount(r.priorGap)}</strong>
          <small>基准明细 − 基准表</small>
        </div>
      </div>
      <div className="gi-overview">
        {sides.map((s, n) => (
          <div key={s}>
            <b>
              {label(s)}表 {amount(r.cell[s].amount)}
            </b>
            <span>
              {partial ? '可算键金额' : '明细汇总'} {amount(r[s])}
            </span>
            <small>
              纳入 {count(r.sides[n].included)} 行 · 排除 {count(r.sides[n].excluded)} 行 · 范围待核{' '}
              {count(r.sides[n].unknown)} 行
            </small>
          </div>
        ))}
        <div>
          <b>逐键差额绝对值合计</b>
          <strong>{amount(r.gross)}</strong>
          <small>
            {count(r.keys)} 个相关键 · {count(r.blocked)} 个暂未计入
          </small>
        </div>
      </div>
      {group && (
        <div className="gi-split">
          <nav aria-label="贡献类别">
            {r.buckets.map((b) => (
              <button
                key={b.label}
                type="button"
                aria-pressed={b.label === group.label}
                onClick={() => {
                  choose(b.label)
                  find('')
                }}
              >
                <span>
                  <b>{b.label}</b>
                  <small>{count(b.count)} 键</small>
                </span>
                <strong>{amount(b.net)}</strong>
                <ChevronRight size={13} />
              </button>
            ))}
          </nav>
          <section>
            <div className="gi-line-title">
              <b>
                {group.label} · {count(group.count)} 键
              </b>
              <small>绝对额 {amount(group.gross)}</small>
              <label>
                <Search size={14} />
                <input
                  aria-label="查找展示的业务键"
                  placeholder="查当前样本"
                  type="search"
                  value={query}
                  onChange={(e) => find(e.target.value)}
                />
              </label>
            </div>
            <p>{meaning[group.label] || '两侧均纳入。按本次减基准计算，金额变动方向不代表取数有误。'}</p>
            <div className="gi-table">
              <table>
                <thead>
                  <tr>
                    <th>业务键与原核对</th>
                    <th>本次纳入</th>
                    <th>基准纳入</th>
                    <th>贡献额</th>
                    <th>查证</th>
                  </tr>
                </thead>
                <tbody>
                  {visible.map((x) => (
                    <tr key={x.k}>
                      <td>
                        <b>{keyLabel(x.key)}</b>
                        <small>{x.reason}</small>
                      </td>
                      {x.lines.map((n, i) => (
                        <td key={i}>
                          <b>{amount(x.amounts[i])}</b>
                          <small>
                            {x.states[i]}
                            {n !== null
                              ? ' · ' + (r.detail.wire ? '记录' : '行') + ' ' + n
                              : x.counts[i] > 1
                                ? ' · ' + x.counts[i] + ' 行'
                                : ''}
                          </small>
                        </td>
                      ))}
                      <td>
                        <b>{amount(x.delta)}</b>
                        {x.issues.length > 0 && <small>{x.issues.join(' · ')}</small>}
                      </td>
                      <td>
                        {x.flag && investigate ? (
                          <button
                            className="link"
                            onClick={() => investigate({ run: r.detail.id, k: x.k, view: 'results' })}
                          >
                            <FileSearch size={14} />
                            调查明细
                          </button>
                        ) : (
                          <small>{x.flag ? '回查明细' : '未报差异'}</small>
                        )}
                      </td>
                    </tr>
                  ))}
                  {!visible.length && (
                    <tr>
                      <td colSpan={5}>当前样本中没有匹配的业务键。</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            <small>
              展示 {count(visible.length)} / {count(group.count)} 键。每类按绝对额从大到小最多列出 {r.limit}{' '}
              个，完整清单见内部底稿。
            </small>
          </section>
        </div>
      )}
      <details className="gi-proof">
        <summary>
          原件与批次依据 <ArrowUpRight size={13} />
        </summary>
        <p>{r.scope.note}</p>
        <p>
          {r.detail.name} · V{r.detail.revision} · {r.detail.id}
        </p>
        {sides.map((s) => (
          <p key={s}>
            {label(s)}明细 · {r.detail.materials[s].name} · {r.detail.value[s]}（{r.detail.units[s]}）
            <small>SHA-256　{r.detail.materials[s].sha}</small>
          </p>
        ))}
        <p>复算摘要　{r.token}</p>
      </details>
    </>
  )
}
