import { useState } from 'react'
import { ClipboardList, ListFilter, Plus, X } from 'lucide-react'
import { TEXT_MAX_ROWS } from './batch'
import type { Roster, RosterState, RosterStats } from './quality'
import './roster.css'

const rowsTitle = '应报行数'
const show = (x: number) => x.toLocaleString('zh-CN')
const names: Record<RosterState, string> = {
  ok: '符合',
  absent: '未出现',
  short: '行数不足',
  over: '行数超出',
}
const display = (r: Roster) => {
  const fixed = r.entries.some((x) => x.expected !== null)
  return [
    [...r.fields, ...(fixed ? [rowsTitle] : [])].join('\t'),
    ...r.entries.map((x) => [...x.codes, ...(fixed ? [x.expected ?? ''] : [])].join('\t')),
  ].join('\n')
}

function parse(value: string, basis: string): Roster {
  const [header, ...lines] = value.replace(/\r\n?/g, '\n').replace(/\n$/, '').split('\n')
  const fields = header ? header.split('\t') : []
  const fixed = fields.at(-1) === rowsTitle
  if (fixed) fields.pop()
  const entries = lines.map((line) => {
    const codes = line.split('\t')
    const raw = fixed && codes.length > fields.length ? codes.pop() : undefined
    const expected = raw ? (/^(0|[1-9][0-9]{0,6})$/.test(raw) ? Number(raw) : raw) : null
    return { codes, expected }
  })
  return { basis, fields, entries }
}

function validate(r: Roster, columns: string[], fixed: boolean) {
  if (r.fields.length < 2 || r.fields.length > 3 || new Set(r.fields).size !== r.fields.length)
    return '首行需要 2 至 3 个不同的代码字段，列间用制表符分隔'
  const bad = r.fields.find((k) => !columns.includes(k))
  if (bad !== undefined) return '表头未匹配送测字段 · ' + (bad || '空列')
  if (!r.entries.length || r.entries.length > 2000) return '请填写 1 至 2,000 项组合'
  const seen = new Map<string, number>()
  let minimum = 0
  for (const [i, x] of r.entries.entries()) {
    const where = '第 ' + (i + 1) + ' 项'
    if (
      x.codes.length !== r.fields.length ||
      x.codes.some((k) => !k || k.trim() !== k || Array.from(k).length > 64)
    )
      return where + ' · 请核实列数、空码、长度或前后空格'
    if (typeof x.expected === 'string' || (x.expected ?? 0) > TEXT_MAX_ROWS)
      return where + ' · 应报行数限 0 至 ' + TEXT_MAX_ROWS.toLocaleString('zh-CN') + ' 整数，或留空'
    if (x.expected !== null && !fixed) return where + ' · 指定应报行数需要绑定具体报告日'
    const key = JSON.stringify(x.codes)
    if (seen.has(key)) return where + ' 与第 ' + seen.get(key) + ' 项重复'
    seen.set(key, i + 1)
    minimum += x.expected ?? 1
  }
  if (minimum < 1 || minimum > TEXT_MAX_ROWS)
    return '清单的最低参检行数须在 1 至 ' + TEXT_MAX_ROWS.toLocaleString('zh-CN') + ' 行之间'
  return ''
}

type Props = {
  value: Roster
  columns: string[]
  fromBook?: boolean
  day: string
  edit: (r?: Roster) => void
}

export function RosterEditor({ value: r, columns, fromBook, day, edit }: Props) {
  const [typed, write] = useState<{ text: string; entries: Roster['entries'] }>()
  const draft = typed?.entries === r.entries ? typed.text : display(r)
  const [confirm, ask] = useState(false)
  const problem = validate(r, columns, !!day && !fromBook)
  const fixed = r.entries.filter((x) => x.expected !== null)
  const zero = fixed.filter((x) => x.expected === 0).length
  const update = (s: string) => {
    const next = parse(s, r.basis)
    write({ text: s, entries: next.entries })
    ask(false)
    edit(next)
  }
  return (
    <div className="qc-roster">
      <div className="qp-row">
        <ClipboardList size={16} />
        <strong>按应报组合核对</strong>
        <span>只检查清单列明的组合</span>
        <div className="qp-push" />
        {confirm ? (
          <>
            <button className="link" onClick={() => ask(false)}>
              保留清单
            </button>
            <button className="link qc-remove" onClick={() => edit()}>
              确认移除清单
            </button>
          </>
        ) : (
          <button className="link" onClick={() => (draft || r.basis ? ask(true) : edit())}>
            <X size={14} />
            取消组合核对
          </button>
        )}
      </div>
      <label>
        清单依据
        <input
          value={r.basis}
          aria-label="清单依据"
          placeholder="已核实的清单名、版本和确认记录"
          maxLength={240}
          onChange={(e) => edit({ ...r, basis: e.target.value })}
        />
      </label>
      <label>
        应报组合清单 · 粘贴 Excel 含表头的区域
        <textarea
          rows={5}
          spellCheck={false}
          aria-label="应报组合清单"
          value={draft}
          placeholder={'机构号\t币种\n0100\tCNY\n0101\tUSD'}
          onChange={(e) => update(e.target.value)}
        />
      </label>
      {!r.entries.length && (
        <div className="qp-row qc-headers">
          <select
            aria-label="加入组合表头"
            value=""
            disabled={r.fields.length >= 3 || draft.split('\t').at(-1) === rowsTitle}
            onChange={(e) => {
              if (e.target.value) update([...r.fields, e.target.value].join('\t'))
            }}
          >
            <option value="">选择字段加入表头</option>
            {columns
              .filter((x) => x !== rowsTitle && !r.fields.includes(x))
              .map((k) => (
                <option value={k} key={k}>
                  {k}
                </option>
              ))}
          </select>
          {!!day && !fromBook && r.fields.length >= 2 && draft.split('\t').at(-1) !== rowsTitle && (
            <button className="link" onClick={() => update([...r.fields, rowsTitle].join('\t'))}>
              <Plus size={14} />
              应报行数
            </button>
          )}
        </div>
      )}
      <small>
        首行填写 2 至 3 个材料字段，保留前导零和大小写。每项至少出现 1 行。
        {fromBook
          ? '跨期版本不绑定固定笔数。'
          : '绑定报告日后，可在末列增加「应报行数」。留空仍要求至少 1 行，填 0 要求该项无记录。'}
      </small>
      {!!draft &&
        (problem ? (
          <div role="alert" className="qp-risk">
            {problem}
          </div>
        ) : (
          <div className="qp-row qc-ready">
            <strong>{r.fields.join(' × ')}</strong>
            <span>
              {show(r.entries.length)} 项 · 指定行数 {show(fixed.length)} 项 · 含零笔 {show(zero)} 项
            </span>
          </div>
        ))}
    </div>
  )
}

export function RosterTable({ value: r, report }: { value: Roster; report?: RosterStats }) {
  const [search, find] = useState('')
  const [exceptions, only] = useState(!!report && report.totals.ok < r.entries.length)
  const [size, showTo] = useState(40)
  const rows = r.entries
    .map((entry, i) => ({ ...entry, result: report?.counts[i], i }))
    .filter(
      (x) =>
        (!report || !exceptions || x.result?.state !== 'ok') &&
        x.codes.some((c) => c.includes(search.trim())),
    )
  const count = r.entries.length
  const ok = report?.totals.ok
  return (
    <details className="qc-detail" open={!!report || count <= 5}>
      <summary>
        应报组合 · {r.fields.join(' × ')}　
        {report ? (
          <span className={ok === count ? '' : 'qp-risk'}>
            符合 {show(ok!)} / {show(count)} 项
          </span>
        ) : (
          show(count) + ' 项'
        )}
      </summary>
      <small>清单依据　{r.basis}</small>
      {(count > 5 || (!!report && ok !== count)) && (
        <div className="qp-row">
          <input
            type="search"
            aria-label="筛选应报组合"
            placeholder="查找组合中的代码"
            value={search}
            onChange={(e) => {
              showTo(40)
              find(e.target.value)
            }}
          />
          {report && ok !== count && (
            <button
              className="link"
              onClick={() => {
                showTo(40)
                only(!exceptions)
              }}
            >
              <ListFilter size={14} />
              {exceptions ? '显示全部组合' : '只看不符组合'}
            </button>
          )}
          <small>当前 {show(rows.length)} 项</small>
        </div>
      )}
      <div className="qc-grid">
        <table>
          <thead>
            <tr>
              {r.fields.map((k, i) => (
                <th key={i}>{k}</th>
              ))}
              <th>应报行数</th>
              {report && (
                <>
                  <th>实际行数</th>
                  <th>结果</th>
                </>
              )}
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, size).map((x) => (
              <tr key={x.i}>
                {x.codes.map((s, i) => (
                  <td key={i}>{s}</td>
                ))}
                <td>{typeof x.expected === 'number' ? show(x.expected) : '至少 1'}</td>
                {x.result && (
                  <>
                    <td>{show(x.result.rows)}</td>
                    <td>
                      <b className={x.result.state === 'ok' ? 'qc-ok' : 'qp-risk'}>{names[x.result.state]}</b>
                    </td>
                  </>
                )}
              </tr>
            ))}
          </tbody>
        </table>
        {!rows.length && <p>未找到匹配组合</p>}
      </div>
      {rows.length > size && (
        <button className="link" onClick={() => showTo(size + 80)}>
          展开更多 · 余 {show(rows.length - size)} 项
        </button>
      )}
    </details>
  )
}
