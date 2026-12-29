import { useMemo, useState, type ReactNode } from 'react'
import { ChevronLeft, ChevronRight, Search, CheckCircle2, TriangleAlert } from 'lucide-react'
import { count } from './batch'
import { contains, toggle, type Difference, type Table, type Plan } from './standard'

export function Find({ q, set, label }: { q: string; set: (s: string) => void; label: string }) {
  return (
    <label className="std-find">
      <Search size={15} />
      <input
        type="search"
        maxLength={100}
        aria-label={label}
        value={q}
        placeholder={label}
        onChange={(e) => set(e.target.value)}
      />
    </label>
  )
}
export function Grid<T>({
  items,
  columns,
  render,
  empty = '暂无记录',
  focus,
}: {
  items: T[]
  columns: ReactNode[]
  render: (v: T, n: number) => ReactNode
  empty?: string
  focus?: string
}) {
  const [pos, turn] = useState(0)
  const pages = Math.ceil(items.length / 50)
  const page = Math.min(pos, Math.max(0, pages - 1))
  const start = page * 50
  return (
    <div className="std-grid">
      <div key={page + '-' + focus} className="std-scroll">
        <table>
          <thead>
            <tr>
              {columns.map((c, i) => (
                <th key={i}>{c}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {items.slice(start, start + 50).map((v, n) => (
              <tr key={n + start}>{render(v, n + start)}</tr>
            ))}
          </tbody>
        </table>
        {!items.length && <div className="std-none">{empty}</div>}
      </div>
      {pages > 1 && (
        <div className="std-pager">
          <small>{count(items.length)} 条 · 每页 50 条</small>
          <button disabled={page === 0} aria-label="上页" onClick={() => turn(page - 1)}>
            <ChevronLeft size={14} />
          </button>
          {page + 1} / {pages}
          <button disabled={page + 1 >= pages} aria-label="下页" onClick={() => turn(page + 1)}>
            <ChevronRight size={14} />
          </button>
        </div>
      )}
    </div>
  )
}
export function Tabular({
  definitions,
  difference,
  version,
}: {
  definitions: Table[]
  difference: Difference
  version: number
}) {
  const [changes, delta] = useState(false)
  const [q, filter] = useState('')
  const [table, pick] = useState('')
  const [mode, choose] = useState('')
  const rows = useMemo(() => definitions.flatMap((t) => t.fields.map((f) => ({ t, f }))), [definitions])
  const visible = useMemo(
    () =>
      rows.filter(
        ({ t, f }) =>
          (!table || table === t.table + '\t' + t.label) && contains(q, t.table, t.label, t.domain, ...f),
      ),
    [q, table, rows],
  )
  const edits = useMemo(
    () =>
      difference.items.filter(
        (v) =>
          (!mode || mode === v.action) &&
          contains(q, v.field, v.table, ...(v.before || []), ...(v.after || [])),
      ),
    [q, mode, difference],
  )
  return (
    <div className="std-body">
      <div className="std-row std-lens">
        <div className="std-toggle">
          <button aria-pressed={!changes} onClick={() => delta(false)}>
            目标字段 · {count(rows.length)}
          </button>
          {version > 1 && (
            <button aria-pressed={changes} onClick={() => delta(true)}>
              版本变化 · {count(difference.items.length)}
            </button>
          )}
        </div>
        <Find q={q} set={filter} label="查找表名、字段、类型" />
        {changes ? (
          <select aria-label="变化类型" value={mode} onChange={(e) => choose(e.target.value)}>
            <option value="">全部变化</option>
            <option>新增</option>
            <option>调整</option>
            <option>移除</option>
          </select>
        ) : (
          <select aria-label="接口目标表" value={table} onChange={(e) => pick(e.target.value)}>
            <option value="">全部表 · {definitions.length}</option>
            {definitions.map((t) => (
              <option key={t.table + '\t' + t.label} value={t.table + '\t' + t.label}>
                {t.table} · {t.label}
              </option>
            ))}
          </select>
        )}
      </div>
      {changes ? (
        <>
          <div className="std-quiet">
            与 V{version - 1} 对比　
            {Object.entries(difference.counts)
              .map(([k, n]) => k + ' ' + count(n))
              .join('　')}
          </div>
          <Grid
            key={'delta' + q + mode}
            items={edits}
            columns={['目标表 / 字段', '变更', '上一版', '本版']}
            empty="无匹配变化"
            render={(r) => (
              <>
                <td>
                  {r.field}
                  <small>{r.table}</small>
                </td>
                <td>
                  <span className={'std-tag ' + (r.action === '移除' ? 'risk' : '')}>{r.action}</span>
                </td>
                {[r.before, r.after].map((x, i) => (
                  <td key={i}>
                    {x ? (
                      <>
                        第 {x[8]} 列 · {x[4]} · {x[5]}
                        <small>
                          {x[1]} · {x[2] || '无主题'} · 主键 {x[6]} · 必填 {x[7]}
                        </small>
                      </>
                    ) : (
                      '—'
                    )}
                  </td>
                ))}
              </>
            )}
          />
        </>
      ) : (
        <Grid
          key={'columns' + q + table}
          items={visible}
          columns={['目标表 / 主题', '目标字段', '中文名', '数据类型', '主键', '必填']}
          empty="没有匹配的目标字段"
          render={({ t, f }) => (
            <>
              <td>
                <b>{t.table}</b>
                <small>
                  {t.label}
                  {t.domain ? ' · ' + t.domain : ''}
                </small>
              </td>
              <td>{f[0]}</td>
              <td>{f[1]}</td>
              <td>
                <code>{f[2]}</code>
              </td>
              <td>{f[3] === 'Y' ? <span className="std-tag">主键</span> : '—'}</td>
              <td>{f[4] === 'Y' ? '是' : f[4] === 'C' ? '条件' : '否'}</td>
            </>
          )}
        />
      )}
    </div>
  )
}

export function Choose<T extends { label: string; table: string }>({
  items,
  selected,
  set,
  identify,
  render,
  columns,
}: {
  items: T[]
  selected: Set<string>
  set: (s: Set<string>) => void
  identify: (t: T) => string
  render: (t: T) => ReactNode
  columns: ReactNode[]
}) {
  const [q, search] = useState('')
  const visible = items.filter((t) => contains(q, t.table, t.label, identify(t)))
  const keys = visible.map(identify)
  const all = !!keys.length && keys.every((k) => selected.has(k))
  return (
    <div className="std-body">
      <div className="std-row">
        <Find label="筛选目标表或中文名" q={q} set={search} />
        <small>
          已选 {count(selected.size)} / {count(items.length)} 张表
        </small>
        <button className="link" disabled={!selected.size} onClick={() => set(new Set())}>
          清空所选
        </button>
      </div>
      <Grid
        key={q}
        items={visible}
        columns={[
          <input
            type="checkbox"
            aria-label="选择全部筛选结果"
            checked={all}
            disabled={!keys.length}
            onChange={(e) => set(toggle(selected, keys, e.target.checked))}
          />,
          ...columns,
        ]}
        render={(t) => (
          <>
            <td>
              <input
                type="checkbox"
                aria-label={'选择 ' + (t.table || identify(t))}
                checked={selected.has(identify(t))}
                onChange={(e) => set(toggle(selected, [identify(t)], e.target.checked))}
              />
            </td>
            {render(t)}
          </>
        )}
      />
    </div>
  )
}

export function Alignment({ plan: p }: { plan: Plan }) {
  const [q, filter] = useState('')
  const [mode, choose] = useState('')
  const { impact: i, counts: c } = p
  const rows = p.details.filter(
    (r) =>
      (!mode || r.action === mode) && contains(q, r.table, r.field, r.before, r.after, r.action, ...r.tags),
  )
  return (
    <div className="std-body">
      <div className="std-counts">
        {[
          ['新增表', c.tables],
          ['新增字段', c.fields],
          ['修订 / 补齐', c.adjusted],
          ['待补映射', c.mappings],
          ['保留差异', c.conflicts],
          ['项目特有', c.local],
        ].map(([label, n]) => (
          <div key={label}>
            <span>{label}</span>
            <b>{count(Number(n))}</b>
          </div>
        ))}
      </div>
      <div className={'std-impact ' + (i.regressions.length ? 'warn' : '')}>
        {i.regressions.length ? <TriangleAlert size={16} /> : <CheckCircle2 size={16} />}
        <div>
          影响 {i.affected} 个场景，可联调 {i.before} → {i.after}。新增场景 {c.scenes} 个，绑定物理表{' '}
          {c.linked} 张，定义相符 {c.kept} 个字段。
          {c.order > 0 && <p>有 {c.order} 个标准字段与目标字段位置不同，保留项目列序。请按字段名对齐。</p>}
          {!!i.regressions.length && (
            <p>
              需重新完善　{i.regressions.slice(0, 12).join('、')}
              {i.regressions.length > 12 ? ' 等 ' + i.regressions.length + ' 个场景' : ''}
            </p>
          )}
        </div>
      </div>
      <div className="std-row">
        <Find q={q} set={filter} label="查找表、字段或定义" />
        <select aria-label="采纳处理方式" value={mode} onChange={(e) => choose(e.target.value)}>
          <option value="">全部处理 · {count(p.details.length)}</option>
          {[...new Set(p.details.map((r) => r.action))].map((k) => (
            <option key={k}>{k}</option>
          ))}
        </select>
      </div>
      <Grid
        key={q + mode}
        items={rows}
        empty={p.details.length ? '没有匹配的变化' : '所选目标定义一致，没有需要改写的字段'}
        columns={['目标表 / 字段', '处理', '属性', '项目原值', '标准定义']}
        render={(r) => (
          <>
            <td>
              {r.field || r.table}
              {r.field && <small>{r.table}</small>}
            </td>
            <td>
              <span className={'std-tag ' + (r.action === '保留差异' ? 'risk' : '')}>{r.action}</span>
            </td>
            <td>{r.tags.join(' · ') || '—'}</td>
            <td>{r.before || '—'}</td>
            <td>{r.after || '—'}</td>
          </>
        )}
      />
    </div>
  )
}
