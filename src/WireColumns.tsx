import { useState } from 'react'
import { ArrowRight, ChevronLeft, ChevronRight, ClipboardPaste, KeyRound, Search } from 'lucide-react'
import { sides, label, type Pair } from './batch'
import {
  kinds,
  exchange,
  missing,
  mandatory,
  help,
  pastePairs,
  type Column,
  type Kind,
  type Reads,
} from './wire'

const size = 22
export default function WireColumns({
  reads,
  columns,
  replace,
  units,
  change,
  locked,
}: {
  reads: Reads
  columns: Column[]
  replace: (cols: Column[]) => void
  units: Pair
  change: (u: Pair) => void
  locked: boolean
}) {
  const [q, search] = useState('')
  const [kind, scope] = useState('')
  const [page, go] = useState(0)
  const [pasting, show] = useState(false)
  const [raw, paste] = useState('')
  const [error, fail] = useState('')
  const match = columns
    .map((c, i) => ({ c, i }))
    .filter(
      ({ c }) =>
        (!kind || (kind === 'missing' ? missing(c) : c.kind === kind)) &&
        (c.left + ' ' + c.right).toLowerCase().includes(q.trim().toLowerCase()),
    )
  const pages = Math.max(1, Math.ceil(match.length / size))
  const cur = Math.min(page, pages - 1)
  const keys = columns.filter((c) => c.kind === 'key')
  const empty = columns.filter(missing).length
  function revise(i: number, patch: Partial<Column>) {
    replace(columns.map((v, n) => (i === n ? { ...v, ...patch } : v)))
  }
  return (
    <div className="wm-editor">
      <div className="wm-keyline">
        <span>
          <KeyRound size={15} />
          业务键 <b>{keys.map((c) => c.left || '待对应').join(' ＋ ') || '待指定'}</b>
        </span>
        <span>
          {reads.left.headers.length} 列 <ArrowRight size={14} />
          {reads.right.headers.length} 列
        </span>
        <span>{columns.filter((c) => c.kind === 'omit').length} 项不比较</span>
        {empty > 0 && (
          <button
            className="link wm-warn"
            onClick={() => {
              search('')
              go(0)
              scope('missing')
            }}
          >
            {empty} 项待补全
          </button>
        )}
      </div>
      <div className="wm-tools">
        <label className="bc-search">
          <Search size={14} />
          <input
            aria-label="查找报文字段"
            placeholder="查找本次或基准列"
            value={q}
            onChange={(e) => {
              go(0)
              search(e.target.value)
            }}
          />
        </label>
        <select
          aria-label="筛选比较方式"
          value={kind}
          onChange={(e) => {
            go(0)
            scope(e.target.value)
          }}
        >
          <option value="">全部方式</option>
          <option value="missing">待补全</option>
          {Object.entries(kinds).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
        {columns.some((c) => c.kind === 'money') &&
          sides.map((s) => (
            <label className="bw-check" key={s}>
              {label(s)}主金额
              <select
                disabled={locked}
                value={units[s]}
                onChange={(e) => change({ ...units, [s]: e.target.value })}
              >
                {['分', '元', '千元', '万元', '亿元'].map((u) => (
                  <option key={u}>{u}</option>
                ))}
              </select>
            </label>
          ))}
        {!locked && (
          <button className="secondary" onClick={() => show(!pasting)}>
            <ClipboardPaste size={14} />
            粘贴字段对
          </button>
        )}
        <span className="wm-pages">
          {match.length} 项
          <button className="icon-btn" aria-label="上页字段" disabled={!cur} onClick={() => go(cur - 1)}>
            <ChevronLeft size={16} />
          </button>
          {cur + 1} / {pages}
          <button
            className="icon-btn"
            aria-label="下页字段"
            disabled={cur + 1 >= pages}
            onClick={() => go(cur + 1)}
          >
            <ChevronRight size={16} />
          </button>
        </span>
      </div>
      {pasting && (
        <div className="wm-paste">
          <label>
            本次列、基准列 · 从 Excel 复制两列，不含表头。按本次列保留比较方式和必填设置，请复核交换结果。
            <textarea
              rows={3}
              value={raw}
              onChange={(e) => {
                paste(e.target.value)
                fail('')
              }}
            />
          </label>
          {error && (
            <small role="alert" className="wm-warn">
              {error}
            </small>
          )}
          <button
            className="secondary"
            onClick={() => {
              try {
                replace(pastePairs(raw, reads, columns))
                show(false)
                paste('')
                scope('')
                go(0)
                search('')
              } catch (e) {
                fail((e as Error).message)
              }
            }}
            disabled={!raw.trim()}
          >
            应用对应关系
          </button>
        </div>
      )}
      <div className="wm-scroll">
        <table>
          <thead>
            <tr>
              <th>#</th>
              <th>本次列与首笔值</th>
              <th>基准列与首笔值</th>
              <th>比较方式</th>
              <th>必填</th>
              <th>核对说明 / 排除依据</th>
            </tr>
          </thead>
          <tbody>
            {match.slice(cur * size, (cur + 1) * size).map(({ c, i }) => (
              <tr key={i} className={missing(c) ? 'attn' : c.kind === 'key' ? 'key' : ''}>
                <td>{i + 1}</td>
                {sides.map((s) => {
                  const h = reads[s].headers
                  const j = h.indexOf(c[s])
                  const value = reads[s].sample[0]?.values[j] ?? ''
                  return (
                    <td key={s}>
                      {s === 'left' || locked ? (
                        <b title={c[s]}>{c[s] || '无本次列'}</b>
                      ) : (
                        <select
                          aria-label={'基准列 ' + (i + 1)}
                          value={c[s]}
                          title={c[s]}
                          onChange={(e) => replace(exchange(columns, i, s, e.target.value))}
                        >
                          <option value="">未对应</option>
                          {h.map((x) => (
                            <option key={x}>{x}</option>
                          ))}
                        </select>
                      )}
                      <small title={value}>{j < 0 ? '—' : '第 ' + (j + 1) + ' 列　' + (value || '∅')}</small>
                      {reads[s].source.xml?.paths?.[j] && (
                        <small className="wx-field-path" title={reads[s].source.xml?.paths?.[j]}>
                          {reads[s].source.xml?.owners?.[reads[s].source.xml!.paths![j]] ? '上级 · ' : ''}
                          {reads[s].source.xml?.paths?.[j]}
                        </small>
                      )}
                    </td>
                  )
                })}
                <td>
                  <select
                    disabled={locked}
                    aria-label={'比较方式 ' + (i + 1)}
                    value={c.kind}
                    onChange={(e) => {
                      const k = e.target.value as Kind
                      revise(i, {
                        kind: k,
                        required: mandatory(k) || (k !== 'omit' && !mandatory(c.kind) && c.required),
                        note: k === 'omit' ? c.note : '',
                      })
                    }}
                  >
                    {Object.entries(kinds).map(([k, v]) => (
                      <option key={k} value={k}>
                        {v}
                      </option>
                    ))}
                  </select>
                </td>
                <td>
                  <input
                    disabled={locked || mandatory(c.kind) || c.kind === 'omit'}
                    type="checkbox"
                    aria-label={'必填 ' + (i + 1)}
                    checked={c.required}
                    onChange={(e) => revise(i, { required: e.target.checked })}
                  />
                </td>
                <td>
                  {c.kind === 'omit' ? (
                    <input
                      aria-label={'排除依据 ' + (i + 1)}
                      disabled={locked}
                      maxLength={250}
                      placeholder="说明依据"
                      title={c.note}
                      value={c.note}
                      onChange={(e) => revise(i, { note: e.target.value })}
                    />
                  ) : (
                    <small>{missing(c) ? '请配对或明确排除原因' : help[c.kind]}</small>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!match.length && <div className="bc-empty-cell">当前条件下没有字段</div>}
      </div>
      {!locked && (
        <small>
          按同名与唯一别名预填。切换基准列会交换对应关系，选择“未对应”可拆开一对字段。无对应列也需说明排除依据。
        </small>
      )}
    </div>
  )
}
