import { useId, useState } from 'react'
import { GitMerge, Link2, Plus, X } from 'lucide-react'

type Row = { n: number; v: string[] }
const keyParts = (value: string) => (value || '').split(/[,，、]/).map((v) => v.trim())
const list = (items: string[]) => [...new Set(items.filter(Boolean))].slice(0, 500)
const same = (a: string, b: string) => a?.trim().toLowerCase() === b?.trim().toLowerCase()
export const pairsLabel = (join: string[]) => {
  if (!join?.length) return ''
  const left = keyParts(join[0]),
    right = keyParts(join[1])
  return Array.from(
    { length: Math.max(left.length, right.length) },
    (_, i) => (left[i] || '…') + ' = ' + (right[i] || '…'),
  ).join(' 且 ')
}

export function JoinPairs({
  value,
  onChange,
  main,
  related,
  strict = false,
}: {
  value: string[]
  onChange: (a: string, b: string) => void
  main: string[]
  related: string[]
  strict?: boolean
}) {
  const id = useId()
  const parts = value.map(keyParts)
  const options = [main, related]
  const length = Math.max(...parts.map((p) => p.length), 1)
  const rows = Array.from({ length }, (_, i) => [parts[0][i] || '', parts[1][i] || ''])
  const labels = ['主表关联键', '关联表键']
  const apply = (data: string[][]) =>
    onChange(data.map((r) => r[0]).join(','), data.map((r) => r[1]).join(','))
  function change(i: number, j: number, text: string) {
    const updated = parts[j].slice()
    updated[i] = text
    const values = updated.map((s) => s || '').join(',')
    if (j === 0) onChange(values, value[1])
    else onChange(value[0], values)
  }
  const duplicate = parts.some((part) =>
    part.some((c, i) => c && part.slice(0, i).some((prev) => same(c, prev))),
  )
  const missing = rows.some((pair) => !pair[0] || !pair[1])
  return (
    <div className="mj-keys">
      <div className="mj-labels">
        <span>主表关联键</span>
        <span>关联表键</span>
      </div>
      {rows.map((pair, i) => (
        <div key={i} className="mj-pair">
          {pair.map((c, j) => {
            const name = labels[j] + ' ' + (i + 1)
            return (
              <label key={j}>
                {strict ? (
                  <select aria-label={name} value={c} onChange={(e) => change(i, j, e.target.value)}>
                    <option value="">选字段</option>
                    {options[j].map((k) => (
                      <option key={k} value={k}>
                        {k}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    aria-label={name}
                    list={id + j}
                    value={c}
                    title={c}
                    placeholder={j ? '关联表列' : '主表列'}
                    onChange={(e) => change(i, j, e.target.value)}
                  />
                )}
              </label>
            )
          })}
          <button
            type="button"
            title={'移除第 ' + (i + 1) + ' 对键'}
            onClick={() => apply(rows.filter((_, index) => index !== i))}
            disabled={length === 1 && !pair.some(Boolean)}
          >
            <X size={15} />
          </button>
        </div>
      ))}
      {!strict &&
        options.map((cols, j) => (
          <datalist key={j} id={id + j}>
            {list(cols).map((c) => (
              <option key={c} value={c} />
            ))}
          </datalist>
        ))}
      {!missing && !duplicate && <code className="mj-read">{pairsLabel(value)}</code>}
      <div className="mj-bottom">
        <button
          type="button"
          className="link"
          onClick={() => apply([...rows, ['', '']])}
          disabled={length >= 8 || missing || duplicate}
        >
          <Plus size={14} />
          增加一对键
        </button>
        <small className={duplicate || length > 8 ? 'mj-risk' : ''}>
          {length > 8
            ? '最多 8 对键'
            : duplicate
              ? '同侧字段重复'
              : missing
                ? '请成对填写'
                : length + ' 对键同时相等'}
        </small>
      </div>
    </div>
  )
}

export function MappingJoin({
  row,
  inputs,
  rows,
  patch,
  focus,
}: {
  row: Row
  inputs: Row[]
  rows: Row[]
  patch: (value: Record<number, string>) => void
  focus: (n: number) => void
}) {
  const id = useId()
  const [expanded, open] = useState(false)
  const { v } = row
  const priority = ['优先级', '优先取值', '优先级取值', 'COALESCE'].includes(v[5]?.trim())
  const filled = v.slice(8, 12).some(Boolean)
  const parent = rows.find((r) => r.n !== row.n && v[3] && same(r.v[8], v[3]) && r.v[10] && r.v[11])
  const owner = rows.find(
    (r) => r.n !== row.n && v[8] && same(r.v[8], v[8]) && same(r.v[3], v[3]) && r.v[10] && r.v[11],
  )
  const fields = (table: string, system?: string) =>
    inputs.filter((r) => same(r.v[1], table) && (!system || same(r.v[0], system))).map((r) => r.v[2])
  if (!priority && !filled && !expanded) {
    if (parent)
      return (
        <button type="button" className="link mj-parent" onClick={() => focus(parent.n)}>
          <Link2 size={14} />
          关联表取值 · 查看第 {parent.n + 1} 行关联
        </button>
      )
    if (['常量', '置空', '当期日期'].includes(v[5])) return null
    return (
      <button className="link" type="button" onClick={() => open(true)}>
        <GitMerge size={14} />
        声明左关联
      </button>
    )
  }
  const other = fields(v[8])
  return (
    <div className="mj-editor">
      <div className="mj-head">
        <b>
          <GitMerge size={15} /> {priority ? '优先取非空值' : '声明左关联'}
        </b>
        {!priority && (
          <button
            type="button"
            className="link"
            onClick={() => {
              open(false)
              patch({ 8: '', 9: '', 10: '', 11: '' })
            }}
          >
            {filled ? '移除关联' : '收起'}
          </button>
        )}
      </div>
      <div className={priority || v[9] ? 'mp-pair' : ''}>
        <label>
          关联表
          <input
            value={v[8] || ''}
            onChange={(e) => patch({ 8: e.target.value })}
            list={id + 'table'}
            placeholder="输入或选择表名"
          />
        </label>
        {(priority || v[9]) && (
          <label>
            关联字段
            <input
              value={v[9] || ''}
              onChange={(e) => patch({ 9: e.target.value })}
              list={id + 'fallback'}
              placeholder="备用字段"
            />
          </label>
        )}
        <datalist id={id + 'table'}>
          {list(inputs.map((r) => r.v[1]).filter((t) => !same(t, v[3]))).map((t) => (
            <option key={t} value={t} />
          ))}
        </datalist>
        <datalist id={id + 'fallback'}>
          {list(other).map((c) => (
            <option key={c} value={c} />
          ))}
        </datalist>
      </div>
      {owner && priority && !v[10] && !v[11] ? (
        <button className="link mj-parent" type="button" onClick={() => focus(owner.n)}>
          沿用第 {owner.n + 1} 行 · {pairsLabel(owner.v.slice(10, 12))}
        </button>
      ) : (
        <JoinPairs
          main={fields(v[3], v[2])}
          related={other}
          value={[v[10] || '', v[11] || '']}
          onChange={(a, b) => patch({ 10: a, 11: b })}
        />
      )}
      <small>
        {priority ? '主字段为 NULL 时取关联字段。' : '本行仍从主表取值。其他行可选该关联表作源表。'}
        关联表内键的组合须唯一。
      </small>
    </div>
  )
}
