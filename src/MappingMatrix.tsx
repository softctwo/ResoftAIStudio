import { useEffect, useState, useRef } from 'react'
import {
  AlertCircle,
  ArrowUpRight,
  ChevronLeft,
  ChevronRight,
  ChevronDown,
  FileSpreadsheet,
  GitFork,
  KeyRound,
  ListFilter,
  Plus,
  Search,
  TableProperties,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import { saveBlob } from './domain'
import { useAccess } from './Access'
import './mapping-matrix.css'

type Book = { name: string; sheets: { name: string; rows: string[][] }[] }
type Table = {
  id: string
  table: string
  name: string
  fields: number
  scenes: number
  line: number
  owner: string
}
type Branch = {
  id: string
  name: string
  line: number
  owner: string
  where: string
  systems: string[]
  ready: boolean
  reason: string
  alerts: string[]
  gaps: number
  hints: number
  sources: { system: string; table: string; columns: number; role: string }[]
}
type Cell = {
  parts?: {
    row: number
    source: string
    table: string
    alias: string
    op: string
    field: string
    unit: string
    to: string
    sign: number
    missing: string
    group: string
    join: string[]
    dedup: string[]
    where: string
  }[]
  lines: number[]
  flags: string[]
  hint?: boolean
}
type Field = {
  id: string
  line: number
  field: string
  name: string
  key: boolean
  type: string
  required: string
  variant: boolean
  gaps: number
  hint: boolean
  cells: Cell[]
}
type Matrix = {
  tables: Table[]
  table: Table
  fields: Field[]
  branches: Branch[]
  systems: string[]
  date: string
  digest: string
  stats: Record<string, number>
}
type Props = {
  book: Book
  date: string
  revision: string
  current: string
  update: (book: Book) => void
  activate: (id: string) => void
  work: (sheet: number, n: number) => void
  edit: (id: string, n: number) => void
  call: <T>(op: string, params: object) => Promise<T>
}
type Spot = { s: Branch; f: Field; c: Cell }
const part = (book: Book, line: number) => book.sheets[3].rows[line - 1].map((v) => v.trim())
const words = (l: string[]) => [l[2], l.slice(3, 5).filter(Boolean).join('.')].filter(Boolean).join(' / ')
const short = (a: string, n = 65) => (a.length > n ? a.slice(0, n) + '…' : a)

function Details({
  spot,
  book,
  close,
  work,
  edit,
}: {
  spot: Spot
  book: Book
  close: () => void
  work: Props['work']
  edit: Props['edit']
}) {
  const { f, s, c } = spot
  return (
    <Overlay
      title={f.name + ' · ' + (s.name || s.id)}
      size="mmx-dialog"
      onClose={close}
      footer={
        <>
          <button className="secondary" onClick={close}>
            返回矩阵
          </button>
          {c.lines.length === 1 ? (
            <button className="primary" onClick={() => edit(s.id, c.lines[0])}>
              进入字段设计
              <ArrowUpRight size={15} />
            </button>
          ) : (
            <button className="primary" onClick={() => work(3, c.lines[0] || 1)}>
              核对字段映射
            </button>
          )}
        </>
      }
    >
      <div className="mmx-detail">
        <p>
          <b>
            {f.field} · {f.type}
          </b>
          　{f.key ? '业务主键' : f.required === 'Y' ? '必填' : '必填标识 ' + (f.required || '待核')}　{f.id}
        </p>
        <p>
          {s.owner || '负责人待定'}　{s.where || '未限定取数条件'}
        </p>
        {!!c.flags.length && <p className="mmx-risk">{c.flags.join(' · ')}</p>}
        {c.hint && (
          <p className="mmx-risk">
            文字提及汇总。请核实参与系统、汇总粒度、流水防重、币种单位和无明细时的处理。
          </p>
        )}
        {c.lines.map((line) => {
          const a = part(book, line),
            evidence = book.sheets.findIndex((v) => v.name === a[13])
          return (
            <section key={line}>
              <button className="link" onClick={() => work(3, line)}>
                字段映射第 {line} 行<ArrowUpRight size={14} />
              </button>
              <strong>{c.parts?.length ? c.parts.length + ' 项组合' : words(a) || '未指定来源列'}</strong>
              {c.parts?.map((p) => (
                <div key={p.row}>
                  <button
                    className="link"
                    onClick={() =>
                      work(
                        book.sheets.findIndex((v) => v.name === '字段组成'),
                        p.row,
                      )
                    }
                  >
                    组成第 {p.row} 行 <ArrowUpRight size={13} />
                  </button>
                  <p>
                    {p.sign > 0 ? '加' : '减'}　{p.source} / {p.table}
                    {p.field && '.' + p.field} · {p.op} · {p.unit} → {p.to}
                  </p>
                  <p>
                    {p.where || '全量'}　{p.join.join(' → ')}
                    {p.missing && ' · 未命中' + p.missing}
                  </p>
                  {!!p.dedup.length && (
                    <p>
                      流水键　{p.dedup.join('、')}　{p.group && '跨源防重组 ' + p.group}
                    </p>
                  )}
                </div>
              ))}
              <p>
                加工　{a[5] || '待核实'}　{a[6] && '默认值 ' + a[6]}　{a[7] && '码表 ' + a[7]}
              </p>
              {a[8] && (
                <p>
                  关联　{a[8]}
                  {a[9] && '.' + a[9]}　{a[10]} → {a[11]}
                </p>
              )}
              <p>访谈记录　{a[12] || '未填写'}</p>
              {a[13] && evidence >= 0 && Number(a[14]) > 0 && (
                <button className="link" onClick={() => work(evidence, Number(a[14]))}>
                  {a[13]} · 原第 {a[14]} 行<ArrowUpRight size={14} />
                </button>
              )}
            </section>
          )
        })}
        <div className="mmx-row">
          <button className="link" onClick={() => work(1, f.line)}>
            目标字段第 {f.line} 行
          </button>
          <button className="link" onClick={() => work(2, s.line)}>
            场景条件第 {s.line} 行
          </button>
        </div>
      </div>
    </Overlay>
  )
}

function Add({
  table,
  close,
  submit,
}: {
  table: Table
  close: () => void
  submit: (rows: string[][]) => Promise<void>
}) {
  const [rows, set] = useState([['', '', '', '']])
  const [busy, lock] = useState(false),
    [error, fail] = useState('')
  const leave = () => {
    if (!busy) close()
  }
  const fields = ['场景ID', '场景名称', '过滤条件', '负责人']
  const ready = rows.every(([a, b, , c]) => a.trim() && b.trim() && c.trim())
  function paste(text: string, i: number, j: number) {
    const list = text
      .replace(/\r\n?/g, '\n')
      .replace(/\n+$/, '')
      .split('\n')
      .map((s) => s.split('\t'))
    if (list[0].join('') === fields.join('')) list.shift()
    if (i + list.length > 50 || list.some((r) => r.length + j > 4)) {
      fail('粘贴范围超出四列或五十行，未写入')
      return
    }
    const next = rows.map((r) => [...r])
    list.forEach((r, k) => {
      next[k + i] ??= ['', '', '', '']
      r.forEach((v, n) => (next[k + i][j + n] = v.trim()))
    })
    fail('')
    set(next)
  }
  return (
    <Overlay
      title="批量建场景"
      onClose={leave}
      size="mmx-dialog mmx-wide"
      footer={
        <>
          {error && (
            <span className="mmx-risk" role="alert">
              {error}
            </span>
          )}
          <button className="secondary" disabled={busy} onClick={leave}>
            取消
          </button>
          <button
            className="primary"
            disabled={busy || !ready}
            onClick={async () => {
              lock(true)
              fail('')
              try {
                await submit(rows)
              } catch (e) {
                fail((e as Error).message)
              } finally {
                lock(false)
              }
            }}
          >
            新增 {rows.length} 场 · {rows.length * table.fields} 条映射
          </button>
        </>
      }
    >
      <div className="mmx-detail">
        <b>
          {table.name} · {table.table}
        </b>
        <p>
          每个独立产出一批业务记录的分支填一行。可从 Excel 粘贴下列四列，最多 50
          行。为同一笔记录补充属性的系统应做关联。
        </p>
        <div className="mmx-overflow">
          <table className="mmx-add">
            <thead>
              <tr>
                {fields.map((v) => (
                  <th key={v}>{v}</th>
                ))}
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i}>
                  {r.map((v, j) => (
                    <td key={j}>
                      <input
                        value={v}
                        disabled={busy}
                        aria-label={fields[j] + (i + 1)}
                        onPaste={(e) => {
                          const data = e.clipboardData.getData('text')
                          if (/[\t\n\r]/.test(data)) {
                            e.preventDefault()
                            paste(data, i, j)
                          }
                        }}
                        onChange={(e) => {
                          const next = rows.map((v) => [...v])
                          next[i][j] = e.target.value
                          set(next)
                        }}
                      />
                    </td>
                  ))}
                  <td>
                    <button
                      className="link"
                      disabled={rows.length === 1 || busy}
                      onClick={() => set(rows.filter((_, k) => k !== i))}
                    >
                      移除
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <button
          className="link"
          disabled={rows.length >= 50 || busy}
          onClick={() => set([...rows, ['', '', '', '']])}
        >
          <Plus size={14} />
          再加一行
        </button>
        <small>
          每场继承相同的目标字段，来源、规则和访谈证据留空。新建内容保存在当前工作稿，可撤销，需另行保存版本。
        </small>
      </div>
    </Overlay>
  )
}

function Tile({ book, spot, open }: { book: Book; spot: Spot; open: () => void }) {
  const { s, f, c } = spot
  const row = c.lines.length === 1 ? part(book, c.lines[0]) : []
  const label =
    c.lines.length > 1
      ? '映射行重复'
      : c.parts?.length
        ? c.parts.length + ' 项组合 · ' + c.parts.map((p) => p.source).join(' / ')
        : words(row) || row[5] || '来源待确认'
  return (
    <button
      aria-label={s.id + ' · ' + (f.field || f.id)}
      className={'mmx-tile' + (c.flags.length ? ' mmx-gap' : '')}
      onClick={open}
    >
      <b title={label}>{short(label)}</b>
      <span>
        {c.flags.length
          ? c.flags.join(' · ')
          : [words(row) && row[5], row[6], row[7] && '码表 ' + row[7], row[8] && '关联 ' + row[8]]
              .filter(Boolean)
              .join(' · ') || '已填写'}
      </span>
      {c.hint && <em>汇总线索</em>}
    </button>
  )
}

function Range({ matrix, work, edit }: { matrix: Matrix; work: Props['work']; edit: Props['edit'] }) {
  return (
    <div className="mmx-overflow">
      <table className="mmx-range">
        <thead>
          <tr>
            {['场景 / 负责人', '来源与角色', '场景条件', '结构检查', '范围待办'].map((v) => (
              <th key={v}>{v}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {matrix.branches.map((s) => (
            <tr key={s.id}>
              <td>
                <button className="link" onClick={() => edit(s.id, 0)}>
                  {s.name || s.id}
                  <ArrowUpRight size={14} />
                </button>
                <small>
                  {s.id} · {s.owner || '负责人待定'}
                </small>
              </td>
              <td>
                {s.sources.map((v, i) => (
                  <div key={i}>
                    <span>{v.role}</span> {v.system || '系统待定'} / {v.table}
                  </div>
                ))}
                {!s.sources.length && '未确定'}
              </td>
              <td>
                <button className="link" onClick={() => work(2, s.line)}>
                  {s.where || '未设过滤'}
                  <ArrowUpRight size={14} />
                </button>
              </td>
              <td>
                {s.ready ? <span className="mmx-ok">可联调</span> : s.reason}
                <small>
                  缺口 {s.gaps} · 汇总线索 {s.hints}
                </small>
              </td>
              <td>
                {s.alerts.map((v, i) => (
                  <div className="mmx-risk" key={i}>
                    {v}
                  </div>
                ))}
                {!s.alerts.length && '核实业务键粒度与场景边界'}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

const limit = 50
export default function MappingMatrix({
  book,
  date,
  revision,
  current,
  update,
  activate,
  work,
  edit,
  call,
}: Props) {
  const { can } = useAccess()
  const [id, select] = useState(current || book.sheets[0].rows[1]?.[0]?.trim() || '')
  const [error, fail] = useState(''),
    [loaded, show] = useState<{ input: Book; matrix: Matrix }>()
  const matrix =
    loaded?.input === book && loaded.matrix.table.id === id && loaded.matrix.date === date
      ? loaded.matrix
      : undefined
  const [picking, add] = useState(false),
    [loading, busy] = useState(false)
  const [spot, inspect] = useState<Spot>()
  const [range, view] = useState(false)
  const [filter, set] = useState('全部'),
    [q, query] = useState(''),
    [start, skip] = useState(0)
  const [column, shift] = useState(0)
  const scroller = useRef<HTMLDivElement>(null)
  const args = { book, table: id, date, revision }
  const options = book.sheets[0].rows.slice(1).filter((v) => v[0]?.trim())
  const [change, reload] = useState(0)
  useEffect(() => {
    show(undefined)
    fail('')
    inspect(undefined)
    let active = true
    if (id)
      call<Matrix>('matrix', { book, table: id, date })
        .then((v) => {
          if (active) show({ input: book, matrix: v })
        })
        .catch((e) => {
          if (active) fail(e.message)
        })
    return () => {
      active = false
    }
  }, [book, id, date, change])
  useEffect(() => {
    skip(0)
    shift(0)
    if (scroller.current) {
      scroller.current.scrollTop = 0
      scroller.current.scrollLeft = 0
    }
  }, [id, book, range, filter, q])
  async function exportAll() {
    fail('')
    busy(true)
    try {
      const { encoded } = await call<{ encoded: string }>('matrixSheet', args)
      saveBlob(
        new Blob([Uint8Array.from(atob(encoded), (c) => c.charCodeAt(0))], {
          type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        }),
        '取数矩阵-' + (matrix?.table.table || id).replace(/[^\w.-]+/g, '_') + '.xlsx',
      )
    } catch (e) {
      fail((e as Error).message)
    } finally {
      busy(false)
    }
  }
  const key = q.trim().toLowerCase()
  const rows =
    matrix?.fields.filter((f) => {
      if (filter.startsWith('问题:') && !f.cells.some((c) => c.flags.includes(filter.slice(3)))) return false
      if (
        (filter === '缺口' && !f.gaps) ||
        (filter === '有差别' && !f.variant) ||
        (filter === '汇总线索' && !f.hint) ||
        (filter === '主键' && !f.key)
      )
        return false
      return (
        !key ||
        [f.field, f.id, f.name, f.type].join(' ').toLowerCase().includes(key) ||
        f.cells.some((c) =>
          c.lines.some((n) => book.sheets[3].rows[n - 1].join(' ').toLowerCase().includes(key)),
        )
      )
    }) || []
  const to = Math.min(start + limit, rows.length)
  const segments = matrix?.branches.slice(column, column + 12) || []
  return (
    <div className="mmx">
      <div className="mmx-bar">
        <label className="mmx-title">
          <TableProperties size={16} />
          目标表
          <select
            aria-label="矩阵目标表"
            value={id}
            onChange={(e) => {
              const v = e.target.value
              select(v)
              query('')
              set('全部')
              const sid = book.sheets[2].rows.slice(1).find((r) => r[1]?.trim() === v)?.[0]
              if (sid) activate(sid)
            }}
          >
            {options.map((r, i) => (
              <option key={i} value={r[0].trim()}>
                {r[2] || r[0]} · {r[1]}
              </option>
            ))}
          </select>
          <ChevronDown size={14} />
        </label>
        <div className="mmx-row">
          <button
            className="secondary"
            disabled={!matrix || !can('mapping') || loading}
            onClick={() => add(true)}
          >
            <Plus size={14} />
            批量建场景
          </button>
          <button className="secondary" disabled={!matrix || !can('internal') || loading} onClick={exportAll}>
            {loading ? <Spinner /> : <FileSpreadsheet size={14} />}导出核对表
          </button>
        </div>
      </div>
      {error && (
        <div className="mmx-row mmx-risk" role="alert">
          <AlertCircle size={16} />
          {error}
          <button className="link" onClick={() => reload(change + 1)}>
            重新读取
          </button>
        </div>
      )}
      {!id ? (
        <p className="mmx-empty">先在字段设计中建立目标表与字段。</p>
      ) : !matrix ? (
        !error && (
          <p className="mmx-empty">
            <Spinner />
            正在核实各场景取数关系…
          </p>
        )
      ) : (
        <>
          <div className="mmx-band">
            <strong>{matrix.table.fields} 个目标字段</strong>
            <span>{matrix.branches.length} 个场景</span>
            <span>{matrix.systems.length} 个系统</span>
            <span>
              结构通过 {matrix.stats.ready} / {matrix.branches.length}
            </span>
            <span className={matrix.stats.gaps ? 'mmx-risk' : 'mmx-ok'}>待核实 {matrix.stats.gaps} 格</span>
            <span>汇总线索 {matrix.stats.hints} 格</span>
          </div>
          <div className="mmx-switch">
            <button className={!range ? 'on' : ''} onClick={() => view(false)}>
              字段矩阵
            </button>
            <button className={range ? 'on' : ''} onClick={() => view(true)}>
              <GitFork size={14} />
              来源与边界{matrix.stats.coverage > 0 && <em>{matrix.stats.coverage}</em>}
            </button>
            {!range && (
              <>
                <label className="mmx-query">
                  <Search size={14} />
                  <input
                    type="search"
                    value={q}
                    onChange={(e) => query(e.target.value)}
                    placeholder="字段、源表、访谈记录"
                    aria-label="搜索矩阵"
                  />
                </label>
                <label className="mmx-filter">
                  <ListFilter size={14} />
                  <select aria-label="筛选矩阵字段" value={filter} onChange={(e) => set(e.target.value)}>
                    {['全部', '有差别', '缺口', '汇总线索', '主键'].map((t) => (
                      <option key={t} value={t}>
                        {t === '全部' ? '全部字段' : t}
                      </option>
                    ))}
                    {matrix.stats.gaps > 0 && (
                      <optgroup label="按问题筛选">
                        {[...new Set(matrix.fields.flatMap((f) => f.cells.flatMap((c) => c.flags)))].map(
                          (k) => (
                            <option value={'问题:' + k} key={k}>
                              {k}
                            </option>
                          ),
                        )}
                      </optgroup>
                    )}
                  </select>
                </label>
              </>
            )}
          </div>
          {range ? (
            <Range matrix={matrix} work={work} edit={edit} />
          ) : (
            <>
              <div className="mmx-overflow" ref={scroller}>
                <table className="mmx-grid">
                  <thead>
                    <tr>
                      <th>
                        <b>目标字段</b>
                        <small>类型 · 约束</small>
                      </th>
                      {segments.map((s) => (
                        <th key={s.id}>
                          <button onClick={() => edit(s.id, 0)}>
                            <strong>{s.name || s.id}</strong>
                            <ArrowUpRight size={13} />
                          </button>
                          <small>
                            {s.id} · {s.systems.join(' / ') || '系统待核'}
                          </small>
                          <span>{s.owner || '负责人待定'}</span>
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {rows.slice(start, to).map((f) => (
                      <tr key={f.id}>
                        <th>
                          <button onClick={() => work(1, f.line)}>
                            {f.key && <KeyRound size={13} />}
                            {f.name || f.field || f.id}
                          </button>
                          <small>
                            {f.field}　{f.type}
                          </small>
                          {f.variant && (
                            <i
                              className="mmx-mark"
                              title="各场景取数定义有差别"
                              aria-label="各场景取数定义有差别"
                            />
                          )}
                        </th>
                        {segments.map((s, i) => {
                          const c = f.cells[column + i]
                          return (
                            <td key={s.id}>
                              <Tile book={book} spot={{ s, f, c }} open={() => inspect({ s, f, c })} />
                            </td>
                          )
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
                {!rows.length && <p className="mmx-empty">当前范围没有匹配的字段</p>}
              </div>
              <div className="mmx-foot">
                <span>
                  {rows.length ? start + 1 : 0}–{to} / {rows.length} 个字段
                </span>
                {rows.length > limit && (
                  <>
                    <button aria-label="上一页字段" disabled={!start} onClick={() => skip(start - limit)}>
                      <ChevronLeft size={15} />
                    </button>
                    <button
                      aria-label="下一页字段"
                      disabled={to >= rows.length}
                      onClick={() => skip(start + limit)}
                    >
                      <ChevronRight size={15} />
                    </button>
                  </>
                )}
                {matrix.branches.length > 12 && (
                  <>
                    <button className="link" disabled={!column} onClick={() => shift(column - 12)}>
                      前 12 场
                    </button>
                    <span>
                      第 {column + 1}–{column + segments.length} 场
                    </span>
                    <button
                      className="link"
                      disabled={column + 12 >= matrix.branches.length}
                      onClick={() => shift(column + 12)}
                    >
                      后 12 场
                    </button>
                  </>
                )}
                <small>
                  <i className="mmx-mark" /> 各场景取数有差别　点击单元格查看规则和凭据
                </small>
              </div>
            </>
          )}
          {picking && (
            <Add
              table={matrix.table}
              close={() => add(false)}
              submit={async (pending) => {
                const result = await call<Book>('matrixAdd', { ...args, rows: pending })
                update(result)
                set('全部')
                query('')
                view(false)
                add(false)
              }}
            />
          )}
          {spot && <Details {...{ book, spot, work, edit }} close={() => inspect(undefined)} />}
        </>
      )}
    </div>
  )
}
