import { useState } from 'react'
import { MartFollow } from './MartFollow'
import { Check, ChevronRight, ListTree, Rows3, Route } from 'lucide-react'
import { queryCell, num, type Fields, type View, type QueryPreview, type QueryResult } from './mart'

type Props = {
  children: React.ReactNode
  preview: QueryPreview
  answer: QueryResult
  view: View
  role: Fields
  dimension: string
  setDimension: (key: string) => void
  canTrace: boolean
  previewLookup: (text: string) => void
  locate: (index: number, split?: string) => void
  follow: (text: string) => void
  demo: boolean
}
export default function MartAnswer({
  children,
  preview,
  answer,
  view: v,
  role,
  dimension,
  setDimension,
  canTrace,
  previewLookup,
  locate,
  follow,
  demo,
}: Props) {
  const { control, exception } = preview.plan
  const [scopeColumns, expand] = useState(false)
  const canCompact =
    answer.headers.length >= 7 &&
    ['detail', 'empty', 'filled'].includes(preview.plan.operation) &&
    answer.headers.includes(v.scope.day) &&
    answer.headers.includes(v.scope.batch)
  const visible = answer.headers.map(
    (h) => !canCompact || scopeColumns || (h !== v.scope.day && h !== v.scope.batch),
  )
  const keyIndex = canTrace ? answer.headers.indexOf(role.key) : -1
  const nextFields = answer.splitFields ?? []
  const next = nextFields.includes(dimension) ? dimension : nextFields[0]
  const name = (key: string) => v.titles[key] || key
  const heading = (value: string) => {
    const code = value.split(' ')[0]
    const hint = v.titles[code]
    if (!hint || hint === code) return value
    return (
      <>
        {hint}
        {value.slice(code.length)}
        <small>{code}</small>
      </>
    )
  }
  const align = (value: string) =>
    value.split(' ')[0] === role?.value || /笔数$|空值率$|已填率$|值数$|^组内序号$/.test(value)
      ? 'mt-numeric'
      : ''

  return (
    <div className="mt-answer">
      <div className="mt-heading">
        <h3>
          <Check size={16} />
          {control?.split ? '细分结果' : control ? '明细核对' : '查询结果'}
        </h3>
        <span className="mt-muted">
          {answer.transferred !== undefined
            ? '库内统计 ' + num(answer.scanned) + ' 笔 · 传回 ' + num(answer.transferred) + ' 行'
            : (preview.plan.exact.length ? '库内筛选后读取 ' : '读取 ') +
              num(answer.scanned) +
              ' 笔' +
              (answer.filtered !== answer.scanned
                ? ' · 沙箱筛选后 ' + num(answer.filtered) + ' 笔'
                : '')}{' '}
          · 结果 {num(answer.total)} 行
          {answer.truncated ? '（显示前 ' + num(answer.rows.length) + ' 行）' : ''}
        </span>
      </div>
      {children}
      {answer.followKey && <MartFollow preview={preview} role={role} view={v} demo={demo} submit={follow} />}
      {canCompact && (
        <div className="mt-scope-columns">
          <span>
            {preview.scope.day}　批次 {preview.scope.batch}
          </span>
          <label className="mt-check">
            <input type="checkbox" checked={scopeColumns} onChange={(e) => expand(e.target.checked)} />
            显示报告日和批次列
          </label>
        </div>
      )}
      {next && (
        <div className="mt-partition">
          <label className="mt-line">
            <ListTree size={16} />
            细分维度
            <select aria-label="细分维度" value={next} onChange={(e) => setDimension(e.target.value)}>
              {nextFields.map((c) => (
                <option key={c} value={c}>
                  {name(c)}
                  {name(c) !== c ? ' · ' + c : ''}
                </option>
              ))}
            </select>
          </label>
          <small>选择一组继续拆分，核对原统计值后再显示。</small>
        </div>
      )}
      <div className="mt-table">
        <table>
          <thead>
            <tr>
              {answer.headers.map(
                (c, i) =>
                  visible[i] && (
                    <th key={i} className={align(c)}>
                      {heading(c)}
                    </th>
                  ),
              )}
              {next && <th className="mt-split-head">进一步分组</th>}
              {answer.unavailable && <th>逐笔核对</th>}
              {keyIndex >= 0 && <th>加工链路</th>}
            </tr>
          </thead>
          <tbody>
            {answer.rows.map((r, i) => (
              <tr key={i}>
                {r.map(
                  (s, k) =>
                    visible[k] && (
                      <td
                        key={k}
                        className={align(answer.headers[k]) + (s && s.length <= 26 ? ' mt-keep-value' : '')}
                        title={s ?? undefined}
                      >
                        {s === null || s === '' ? (
                          <span className="mt-missing">{s === null ? 'NULL' : '（空）'}</span>
                        ) : exception?.check === 'format' && exception.field === answer.headers[k] ? (
                          <span className="mt-raw-money">{JSON.stringify(s)}</span>
                        ) : (
                          queryCell(answer.headers[k], s, role?.value)
                        )}
                      </td>
                    ),
                )}
                {next && (
                  <td className="mt-drill-cell">
                    {answer.canSplit?.[i] ? (
                      <button type="button" className="link" data-split={i} onClick={() => locate(i, next)}>
                        <ListTree size={14} />按{name(next)}细分
                      </button>
                    ) : (
                      <span className="mt-muted">—</span>
                    )}
                  </td>
                )}
                {answer.unavailable && (
                  <td className="mt-drill-cell">
                    {answer.unavailable[i] ? (
                      <small>{answer.unavailable[i]}</small>
                    ) : (
                      <button type="button" className="link" data-group={i} onClick={() => locate(i)}>
                        <Rows3 size={14} />
                        {preview.plan.operation === 'badAmount'
                          ? '查异常明细'
                          : preview.plan.operation.startsWith('null')
                            ? '查空值明细'
                            : preview.plan.operation.startsWith('filled')
                              ? '查已填明细'
                              : '查看明细'}
                        <ChevronRight size={14} />
                      </button>
                    )}
                  </td>
                )}
                {keyIndex >= 0 && (
                  <td className="mt-drill-cell">
                    {r[keyIndex] && /^[A-Za-z0-9_][A-Za-z0-9_.-]{0,47}$/.test(r[keyIndex]) ? (
                      <button
                        type="button"
                        className="link"
                        onClick={() => previewLookup('追查业务键 ' + r[keyIndex])}
                      >
                        <Route size={14} />
                        跨层追查
                      </button>
                    ) : (
                      <small>请核对编号</small>
                    )}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
        {!answer.total && <p>选定范围内没有匹配记录。</p>}
      </div>
      <small>
        {exception?.check === 'format' && '引号内为原始金额文本，换行和制表符已转义。 '}
        结果指纹 {answer.digest.slice(0, 16)}
        {(answer.truncated || answer.ignored > 0 || answer.average) && ' · '}
        {answer.truncated ? '仅显示排序后的前 ' + answer.rows.length + ' 行。' : ''}
        {answer.ignored ? '筛选或查重忽略 ' + answer.ignored + ' 笔空值。' : ''}
        {answer.average ? '平均值保留六位小数。' : ''}
      </small>
    </div>
  )
}
