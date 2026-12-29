import { useMemo, useRef, useState, type ClipboardEvent, type KeyboardEvent } from 'react'
import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  FileText,
  Plus,
  Search,
  Table2,
  Trash2,
  Undo2,
} from 'lucide-react'
import { TEXT_MAX_COLS } from './batch'
import { COL_PAGE, colRange } from './columnWindow'
import { ColPager } from './ColPager'
import './data-grid.css'

type DataGridProps = { value: string; label: string; onChange?: (value: string) => void; id?: string }
const PAGE_SIZE = 20

// CSV and Excel's plain-text clipboard format differ only in the column separator.
// Never coerce field values to numbers, dates or formulas.
export function parseRows(text: string, separator = ',') {
  const rows: string[][] = []
  let row: string[] = []
  let field = ''
  let quoted = false
  let closed = false
  let line = 1
  let quoteStart = 0
  let eol = ''
  const finishField = () => {
    row.push(field)
    field = ''
    closed = false
  }
  for (let i = text.startsWith('\uFEFF') ? 1 : 0; i < text.length; i++) {
    const c = text[i]
    if (c === '\r' || c === '\n') {
      const newline = c === '\r' && text[i + 1] === '\n' ? '\r\n' : c
      i += newline.length - 1
      line++
      if (quoted) {
        field += newline
      } else {
        eol ||= newline
        // The sandbox skips blank lines. A quoted "" is an actual empty field.
        if (row.length || field || closed || separator === '\t') {
          finishField()
          rows.push(row)
          row = []
        }
      }
    } else if (quoted) {
      if (c !== '"') field += c
      else if (text[i + 1] === '"') {
        field += '"'
        i++
      } else {
        quoted = false
        closed = true
      }
    } else if (c === separator) {
      finishField()
    } else if (closed) {
      throw new Error(`第 ${line} 行的结束引号后有多余字符`)
    } else if (c === '"' && !field) {
      quoted = true
      quoteStart = line
    } else {
      field += c
    }
  }
  if (quoted) throw new Error(`第 ${quoteStart} 行的双引号未闭合`)
  if (row.length || field || closed) {
    finishField()
    rows.push(row)
  }
  const width = rows[0]?.length
  const ragged = rows.findIndex((r) => r.length !== width)
  if (ragged !== -1) throw new Error(`第 ${ragged + 1} 条记录有 ${rows[ragged].length} 列，应为 ${width} 列`)
  return { rows, eol: eol || '\n' }
}

export function toCSV(rows: string[][], eol = '\n', separator = ',') {
  return rows
    .map((row) =>
      row
        .map((cell) =>
          cell.includes(separator) || /["\r\n]/.test(cell) || (row.length === 1 && !cell)
            ? '"' + cell.replaceAll('"', '""') + '"'
            : cell,
        )
        .join(separator),
    )
    .join(eol)
}

function readTable(value: string) {
  try {
    const {
      rows: [columns, ...rows],
      eol,
    } = parseRows(value)
    if (!columns) throw new Error('请在首行填写列名，或粘贴包含表头的 Excel 数据')
    if (columns.length > TEXT_MAX_COLS) throw new Error(`列数超过 ${TEXT_MAX_COLS}，请检查分隔符`)
    const names = columns.map((c) => c.trim())
    if (names.includes('')) throw new Error(`第 ${names.indexOf('') + 1} 列缺少列名`)
    const duplicate = names.find((c, i) => names.indexOf(c) !== i)
    if (duplicate) throw new Error(`列名「${duplicate}」重复`)
    return { columns, rows, eol, error: '' }
  } catch (error) {
    return { columns: [], rows: [], eol: '\n', error: (error as Error).message }
  }
}

export function DataGrid({ value, label, onChange, id }: DataGridProps) {
  const { columns, rows, error, eol } = useMemo(() => readTable(value), [value])
  const [raw, setRaw] = useState(false)
  const [filter, setFilter] = useState('')
  const [page, setPage] = useState(0)
  const [colPage, setColPage] = useState(0)
  const [editing, setEditing] = useState(-1)
  const [notice, setNotice] = useState('')
  const [undo, setUndo] = useState<{ before: string; after: string } | null>(null)
  const body = useRef<HTMLDivElement>(null)
  const query = filter.trim().toLowerCase()
  const matched = rows
    .map((_, i) => i)
    .filter((i) => !query || i === editing || rows[i].some((cell) => cell.toLowerCase().includes(query)))
  const pages = Math.max(1, Math.ceil(matched.length / PAGE_SIZE))
  const current = Math.min(page, pages - 1)
  const visible = matched.slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE)
  const cols = colRange(columns.length, colPage, COL_PAGE)
  const showRaw = raw || !!error

  function goToPage(index: number) {
    setPage(index)
    if (body.current) body.current.scrollTop = 0
  }

  function focusCell(i: number, j: number) {
    if (j < cols.start || j >= cols.end) setColPage(Math.floor(j / COL_PAGE))
    requestAnimationFrame(() => {
      const cell = body.current?.querySelector<HTMLTextAreaElement>(`[data-cell="${i}-${j}"]`)
      cell?.focus()
      cell?.select()
    })
  }

  function change(next: string[][], structural = false) {
    const csv =
      (value.startsWith('\uFEFF') ? '\uFEFF' : '') +
      toCSV([columns, ...next], eol) +
      (/[\r\n]$/.test(value) ? eol : '')
    setUndo(structural ? { before: value, after: csv } : null)
    setNotice('')
    onChange?.(csv)
  }

  function addRow() {
    change([...rows, columns.map(() => '')], true)
    setFilter('')
    goToPage(Math.floor(rows.length / PAGE_SIZE))
    focusCell(rows.length, 0)
  }

  function paste(event: ClipboardEvent<HTMLTextAreaElement>, i: number, j: number) {
    const text = event.clipboardData.getData('text/plain')
    if (!/[\t\r\n]/.test(text)) return
    event.preventDefault()
    try {
      const { rows: block } = parseRows(text, '\t')
      if (
        !i &&
        !j &&
        block.length > 1 &&
        block[0].length === columns.length &&
        block[0].every((cell, n) => cell.trim() === columns[n].trim())
      )
        block.shift()
      if (!block.length) return
      if (j + block[0].length > columns.length) {
        throw new Error(`粘贴区域有 ${block[0].length} 列，从当前单元格起仅剩 ${columns.length - j} 列`)
      }
      if (query && block.length > 1) throw new Error('请清空筛选后再粘贴多行，以免覆盖隐藏行')
      const next = [...rows]
      block.forEach((fields, offset) => {
        const row = next[i + offset]?.slice() ?? columns.map(() => '')
        row.splice(j, fields.length, ...fields)
        next[i + offset] = row
      })
      change(next, true)
    } catch (error) {
      setNotice((error as Error).message)
    }
  }

  function navigate(event: KeyboardEvent<HTMLTextAreaElement>, i: number, j: number) {
    if (event.nativeEvent.isComposing || event.altKey) return
    if (!['Enter', 'ArrowUp', 'ArrowDown'].includes(event.key)) return
    if (event.key !== 'Enter' && event.currentTarget.value.includes('\n')) return
    event.preventDefault()
    const up = event.key === 'ArrowUp' || (event.key === 'Enter' && event.shiftKey)
    const index = matched.indexOf(i) + (up ? -1 : 1)
    if (index < 0 || index >= matched.length) return
    if (Math.floor(index / PAGE_SIZE) !== current) goToPage(Math.floor(index / PAGE_SIZE))
    focusCell(matched[index], j)
  }

  return (
    <div className="dg-root" role="group" aria-label={label}>
      <div className="dg-toolbar">
        <div className="dg-views">
          <button type="button" aria-pressed={!showRaw} disabled={!!error} onClick={() => setRaw(false)}>
            <Table2 size={14} />
            表格
          </button>
          <button
            type="button"
            aria-pressed={showRaw}
            onClick={() => {
              setNotice('')
              setRaw(true)
            }}
          >
            <FileText size={14} />
            原文
          </button>
        </div>
        {!error && (
          <span className="dg-count">
            {query && !showRaw ? matched.length + ' / ' : ''}
            {rows.length} 行 · {columns.length} 列
          </span>
        )}
        {!showRaw && (
          <div className="dg-tools">
            <label className="dg-search">
              <Search size={14} />
              <input
                type="search"
                value={filter}
                placeholder="筛选数据"
                aria-label={label + '筛选数据'}
                onChange={(event) => {
                  setFilter(event.target.value)
                  goToPage(0)
                  setNotice('')
                }}
              />
            </label>
            {onChange && (
              <button type="button" className="dg-add" onClick={addRow}>
                <Plus size={15} />
                新增行
              </button>
            )}
          </div>
        )}
      </div>
      {((value.trim() && error) || notice) && (
        <div className="dg-alert" role="alert">
          <AlertCircle size={14} />
          {notice || error}
        </div>
      )}
      {showRaw ? (
        <textarea
          className="dg-raw"
          placeholder="在此粘贴包含表头的 Excel 数据或 CSV，编号请保留前导零"
          id={id}
          rows={6}
          spellCheck={false}
          value={value}
          aria-label={label + ' CSV 原文'}
          readOnly={!onChange}
          onChange={(event) => {
            setRaw(true)
            setNotice('')
            setUndo(null)
            onChange?.(event.target.value)
          }}
          onPaste={(event) => {
            const target = event.currentTarget
            const text = event.clipboardData.getData('text/plain')
            if (
              !onChange ||
              !text.includes('\t') ||
              target.selectionStart !== 0 ||
              target.selectionEnd !== target.value.length
            )
              return
            event.preventDefault()
            try {
              const next = toCSV(parseRows(text, '\t').rows)
              onChange(next)
              setNotice('')
              setRaw(false)
              setFilter('')
              goToPage(0)
            } catch (error) {
              setNotice((error as Error).message)
            }
          }}
        />
      ) : (
        <>
          <div className="dg-scroll" ref={body}>
            <table aria-label={label}>
              <thead>
                <tr>
                  <th className="dg-index" scope="col">
                    #
                  </th>
                  {columns.slice(cols.start, cols.end).map((column, n) => (
                    <th scope="col" key={cols.start + n}>
                      {column}
                    </th>
                  ))}
                  {onChange && <th scope="col" className="dg-option" aria-label="删除行" />}
                </tr>
              </thead>
              <tbody>
                {visible.map((i) => (
                  <tr key={i}>
                    <th className="dg-index" scope="row">
                      {i + 1}
                    </th>
                    {rows[i].slice(cols.start, cols.end).map((cell, n) => {
                      const j = cols.start + n
                      return (
                      <td key={j}>
                        {onChange ? (
                          <textarea
                            className="dg-cell"
                            rows={1}
                            spellCheck={false}
                            value={cell}
                            id={i === visible[0] && !j ? id : undefined}
                            data-cell={i + '-' + j}
                            aria-label={`第 ${i + 1} 行 ${columns[j]}`}
                            onFocus={() => setEditing(i)}
                            onBlur={() => setEditing(-1)}
                            onKeyDown={(event) => navigate(event, i, j)}
                            onPaste={(event) => paste(event, i, j)}
                            onChange={(event) => {
                              const next = [...rows]
                              next[i] = [...rows[i]]
                              next[i][j] = event.target.value
                              change(next)
                            }}
                          />
                        ) : (
                          <div className="dg-value">{cell}</div>
                        )}
                      </td>
                      )
                    })}
                    {onChange && (
                      <td className="dg-option">
                        <button
                          type="button"
                          aria-label={`删除第 ${i + 1} 行`}
                          onClick={() =>
                            change(
                              rows.filter((_, n) => n !== i),
                              true,
                            )
                          }
                        >
                          <Trash2 size={14} />
                        </button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
            {!visible.length && (
              <div className="dg-empty">
                {query ? '没有匹配的记录' : onChange ? '请新增行或在原文中粘贴带表头的数据' : '无数据记录'}
              </div>
            )}
          </div>
          {(onChange || pages > 1 || cols.pages > 1) && (
            <div className="dg-footer">
              {onChange &&
                (undo?.after === value ? (
                  <button
                    type="button"
                    onClick={() => {
                      onChange(undo.before)
                      setUndo(null)
                      setNotice('')
                    }}
                  >
                    <Undo2 size={13} />
                    撤销上次操作
                  </button>
                ) : (
                  <span>可直接粘贴 Excel 区域，回车移至下一行</span>
                ))}
              <ColPager count={columns.length} page={cols.current} size={COL_PAGE} onPage={setColPage} />
              {pages > 1 && (
                <div className="dg-pages">
                  <button
                    type="button"
                    aria-label="上一页"
                    disabled={!current}
                    onClick={() => goToPage(current - 1)}
                  >
                    <ChevronLeft size={15} />
                  </button>
                  {current + 1} / {pages}
                  <button
                    type="button"
                    aria-label="下一页"
                    disabled={current === pages - 1}
                    onClick={() => goToPage(current + 1)}
                  >
                    <ChevronRight size={15} />
                  </button>
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  )
}
