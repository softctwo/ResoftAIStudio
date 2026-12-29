import { useLayoutEffect, useMemo, useRef, useState, type ClipboardEvent, type KeyboardEvent } from 'react'
import { ChevronDown, ChevronUp, Columns2, Rows2, X } from 'lucide-react'
import { parseRows, toCSV } from './DataGrid'
import { XLSX_MAX_COLS } from './batch'
import './sheet-grid.css'

type Props = {
  sheet: { name: string; rows: string[][]; merges?: string[]; widths?: number[]; freeze?: string }
  change: (rows: string[][]) => void
  headerRow: number
  focusRow?: number
}
type Point = { r: number; c: number }
type Range = Point & { end: number; right: number }
const ROW = 34
const LETTER = 27
const INDEX = 47
const MAX_ROWS = 25000
const MAX_COLS = () => XLSX_MAX_COLS
const first = { r: 0, c: 0 }

function letters(column: number) {
  let text = ''
  for (let n = column + 1; n; n = Math.floor((n - 1) / 26))
    text = String.fromCharCode(65 + ((n - 1) % 26)) + text
  return text
}

function position(ref: string) {
  const match = /^\$?([A-Z]{1,3})\$?([1-9]\d{0,5})$/.exec(ref.trim().toUpperCase())
  if (!match) return
  let c = 0
  for (const letter of match[1]) c = c * 26 + letter.charCodeAt(0) - 64
  return { r: Number(match[2]) - 1, c: c - 1 }
}

function address({ r, c }: Point) {
  return letters(c) + (r + 1)
}

// Keep row intervals instead of allocating an object for every covered cell.
function rangesByRow(merges?: string[]) {
  const byRow = new Map<number, Range[]>()
  for (const ref of merges || []) {
    const [a, b] = ref.split(':')
    const start = position(a)
    const end = position(b || '')
    if (!start || !end || end.r >= MAX_ROWS || end.c >= MAX_COLS()) continue
    const range = { ...start, end: end.r, right: end.c }
    for (let i = range.r; i <= range.end; i++) {
      if (!byRow.has(i)) byRow.set(i, [])
      byRow.get(i)!.push(range)
    }
  }
  return byRow
}

export function SheetGrid(props: Props) {
  return <Sheet key={props.sheet.name} {...props} />
}

function Sheet({ sheet, change, headerRow, focusRow }: Props) {
  const { rows } = sheet
  const merges = useMemo(() => rangesByRow(sheet.merges), [sheet.merges])
  const height = Math.max(1, rows.length)
  const width = useMemo(() => rows.reduce((max, row) => Math.max(max, row.length), 1), [rows])
  const viewport = useRef<HTMLDivElement>(null)
  const [bounds, setBounds] = useState({ height: 400, width: 900 })
  const [top, setTop] = useState(0)
  const [left, setLeft] = useState(0)
  const [start, setStart] = useState(first)
  const [end, setEnd] = useState(first)
  const [expanded, setExpanded] = useState(false)
  const [original, setOriginal] = useState<string | null>(null)
  const [notice, setNotice] = useState('')
  const columns = Array.from({ length: width }, (_, i) => i)
  const widths = columns.map((c) =>
    Math.max(80, Math.min(460, Math.round((sheet.widths?.[c] || 17) * 7.5 + 12))),
  )
  const xs = [INDEX]
  widths.forEach((w) => xs.push(xs[xs.length - 1] + w))
  const freeze = position(sheet.freeze || '') || first
  const pinnedCols = xs[freeze.c] < bounds.width * 0.52 ? freeze.c : 0
  const header = Math.max(0, Math.min(headerRow || freeze.r, height))
  const pinnedRows = Math.min(header, Math.max(1, Math.floor((bounds.height - LETTER) / ROW / 2)))
  const pinnedStart = header - pinnedRows
  const dataTop = Math.min(height - 1, Math.max(0, top - 5))
  const dataEnd = Math.min(height, top + Math.ceil(bounds.height / ROW) + 5)
  const visible = new Set<number>()
  for (let r = pinnedStart; r < header; r++) visible.add(r)
  for (let r = dataTop; r < dataEnd; r++) visible.add(r)
  // Anchor merges that begin above the virtual window but are still on screen.
  for (const merge of merges.get(dataTop) || []) visible.add(merge.r)

  function region({ r, c }: Point): Range {
    r = Math.min(height - 1, Math.max(0, r))
    c = Math.min(width - 1, Math.max(0, c))
    return merges.get(r)?.find((m) => m.c <= c && c <= m.right) || { r, c, end: r, right: c }
  }

  const active = region(start)
  const tail = region(end)
  const area = {
    r: Math.min(active.r, tail.r),
    c: Math.min(active.c, tail.c),
    end: Math.max(active.end, tail.end),
    right: Math.max(active.right, tail.right),
  }
  const value = rows[active.r]?.[active.c] || ''
  const addressLabel = address(active)

  function reveal({ r, c }: Point) {
    const el = viewport.current!
    const left = xs[c] ?? xs[width]
    const right = left + (widths[c] || 140)
    if (r * ROW < el.scrollTop + pinnedRows * ROW) el.scrollTop = Math.max(0, (r - pinnedRows) * ROW)
    else if (LETTER + (r + 1) * ROW > el.scrollTop + el.clientHeight)
      el.scrollTop = LETTER + (r + 1) * ROW - el.clientHeight
    if (left < el.scrollLeft + xs[pinnedCols]) el.scrollLeft = Math.max(0, left - xs[pinnedCols])
    else if (right > el.scrollLeft + el.clientWidth) el.scrollLeft = right - el.clientWidth
    setTop(Math.floor(el.scrollTop / ROW))
  }

  function select(point: Point, extend = false, scroll = true) {
    if (!extend) setStart(point)
    setEnd(point)
    setOriginal(null)
    setNotice('')
    viewport.current?.focus({ preventScroll: true })
    if (scroll) reveal(point)
  }

  useLayoutEffect(() => {
    const el = viewport.current!
    const resize = new ResizeObserver(() => setBounds({ height: el.clientHeight, width: el.clientWidth }))
    resize.observe(el)
    return () => resize.disconnect()
  }, [])

  useLayoutEffect(() => {
    if (focusRow && focusRow > 0 && focusRow <= height) select({ r: focusRow - 1, c: 0 })
  }, [focusRow])

  function write(block: string[][]) {
    const last = active.r + block.length
    const right = active.c + block[0].length
    if (last > MAX_ROWS || right > MAX_COLS()) {
      setNotice(`区域超出工作表上限，每表最多 25000 行、${MAX_COLS()} 列。`)
      return false
    }
    const next = rows.slice()
    for (let r = active.r; r < last; r++) {
      const row = (next[r] || []).slice()
      while (row.length < right) row.push('')
      for (let c = active.c; c < right; c++) {
        const text = block[r - active.r][c - active.c]
        const merge = merges.get(r)?.find((m) => m.c <= c && c <= m.right)
        if (merge && (r !== merge.r || c !== merge.c)) {
          if (!text) continue
          setNotice(`${address({ r, c })} 属于合并区域，请从 ${address(merge)} 写入单个值。未更改工作表。`)
          return false
        }
        if (text.length > 32767) {
          setNotice(`${address({ r, c })} 超过 32767 个字符，未更改工作表。`)
          return false
        }
        row[c] = text
      }
      next[r] = row
    }
    for (const list of merges.values()) {
      for (const merge of list) {
        const origin = next[merge.r]?.[merge.c] || ''
        for (let r = merge.r; r <= merge.end; r++) {
          const row = (next[r] || []).slice()
          while (row.length <= merge.right) row.push('')
          for (let c = merge.c; c <= merge.right; c++) row[c] = origin
          next[r] = row
        }
      }
    }
    setNotice('')
    change(next)
    return true
  }

  function add(row: boolean) {
    const next = rows.slice()
    const point = row ? { r: rows.length, c: 0 } : { r: 0, c: width }
    if (row) next.push(Array(width).fill(''))
    else next[0] = Array.from({ length: width + 1 }, (_, j) => next[0]?.[j] || '')
    change(next)
    select(point, false, false)
    requestAnimationFrame(() => reveal(point))
  }

  function copy(event: ClipboardEvent<HTMLDivElement>) {
    if (event.target !== event.currentTarget) return
    event.preventDefault()
    const block = []
    for (let r = area.r; r <= area.end; r++) {
      const fields = []
      for (let c = area.c; c <= area.right; c++) {
        const m = region({ r, c })
        fields.push(m.r === r && m.c === c ? rows[r]?.[c] || '' : '')
      }
      block.push(fields)
    }
    event.clipboardData.setData('text/plain', toCSV(block, '\r\n', '\t'))
  }

  function paste(event: ClipboardEvent<HTMLDivElement>) {
    if (event.target !== event.currentTarget) return
    event.preventDefault()
    try {
      const block = parseRows(event.clipboardData.getData('text/plain'), '\t').rows
      if (block.length && write(block)) {
        setEnd({ r: active.r + block.length - 1, c: active.c + block[0].length - 1 })
      }
    } catch (error) {
      setNotice((error as Error).message)
    }
  }

  function clear() {
    const next = rows.slice()
    for (let i = area.r; i <= area.end; i++) {
      if (next[i]) next[i] = next[i].slice().fill('', area.c, area.right + 1)
    }
    change(next)
  }

  function edit() {
    setOriginal(value)
    setEnd(active)
    reveal(active)
  }

  function keydown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.nativeEvent.isComposing) return
    const { key, shiftKey: shift } = event
    const ctrl = event.ctrlKey || event.metaKey
    if (event.target !== event.currentTarget) {
      if (key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        if (original !== null) write([[original]])
        select(active)
        return
      }
      if (key !== 'Tab' && (key !== 'Enter' || shift || event.altKey)) return
    }
    const from = shift && key.startsWith('Arrow') ? tail : active
    const { r, c } = from
    let next: Point | undefined
    if (key === 'Tab') next = { r, c: shift ? c - 1 : from.right + 1 }
    else if (key === 'Enter') next = { r: shift ? r - 1 : from.end + 1, c }
    else if (key === 'ArrowDown') next = { r: ctrl ? height - 1 : from.end + 1, c }
    else if (key === 'ArrowUp') next = { r: ctrl ? 0 : r - 1, c }
    else if (key === 'ArrowRight') next = { r, c: ctrl ? width - 1 : from.right + 1 }
    else if (key === 'ArrowLeft') next = { r, c: ctrl ? 0 : c - 1 }
    else if (ctrl && key.toLowerCase() === 'a') {
      setStart(first)
      setEnd({ r: height - 1, c: width - 1 })
    } else if (key === 'F2') edit()
    else if (key === 'Delete' || key === 'Backspace') clear()
    else if (key.length === 1 && !ctrl && !event.altKey) {
      edit()
      write([[key]])
    } else return
    event.preventDefault()
    if (next) select(region(next), shift && key.startsWith('Arrow'))
  }

  const overscan = 160
  const colOnScreen = (c: number) =>
    c < pinnedCols ||
    (c >= area.c && c <= area.right) ||
    (xs[c + 1] >= left - overscan && xs[c] <= left + bounds.width + overscan)
  const visibleCols: number[] = []
  for (let c = 0; c < width; c++) if (colOnScreen(c)) visibleCols.push(c)
  for (const r of visible) {
    for (const merge of merges.get(r) || []) {
      const spanOn = xs[merge.right + 1] >= left - overscan && xs[merge.c] <= left + bounds.width + overscan
      if (spanOn && !visibleCols.includes(merge.c)) visibleCols.push(merge.c)
    }
  }
  visibleCols.sort((a, b) => a - b)
  const template = [INDEX, ...widths].map((w) => w + 'px').join(' ')
  return (
    <div className="sg-root">
      <div className="sg-formula">
        <input
          key={addressLabel}
          className="sg-address"
          aria-label="跳转到单元格"
          title="输入单元格地址并回车"
          defaultValue={addressLabel}
          onFocus={(e) => e.currentTarget.select()}
          onBlur={(e) => {
            e.currentTarget.value = addressLabel
          }}
          onKeyDown={(e) => {
            if (e.key !== 'Enter') return
            e.preventDefault()
            const p = position(e.currentTarget.value)
            if (p && p.r < height && p.c < width) select(region(p))
            else setNotice(`请输入 A1 至 ${address({ r: height - 1, c: width - 1 })} 范围内的地址。`)
          }}
        />
        <i aria-hidden="true">fx</i>
        <textarea
          className="sg-text"
          aria-label={addressLabel + ' 单元格内容'}
          value={value}
          spellCheck={false}
          rows={expanded ? 5 : 1}
          maxLength={32767}
          onChange={(e) => write([[e.target.value]])}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.nativeEvent.isComposing && !e.shiftKey && !e.altKey && !expanded) {
              e.preventDefault()
              select(active)
            }
          }}
        />
        <button
          type="button"
          aria-label={expanded ? '收起编辑栏' : '展开编辑栏'}
          aria-expanded={expanded}
          onClick={() => setExpanded(!expanded)}
        >
          {expanded ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
        </button>
        <button type="button" aria-label="新增行" disabled={height >= MAX_ROWS} onClick={() => add(true)}>
          <Rows2 size={15} />
          <span>新增行</span>
        </button>
        <button type="button" aria-label="新增列" disabled={width >= MAX_COLS()} onClick={() => add(false)}>
          <Columns2 size={15} />
          <span>新增列</span>
        </button>
      </div>
      {notice && (
        <div className="sg-warning" role="alert">
          {notice}
          <button type="button" aria-label="关闭提示" onClick={() => setNotice('')}>
            <X size={14} />
          </button>
        </div>
      )}
      <div
        ref={viewport}
        className="sg-viewport"
        tabIndex={0}
        role="grid"
        aria-rowcount={height + 1}
        aria-colcount={width + 1}
        aria-label={sheet.name}
        onScroll={(e) => {
          setTop(Math.floor(e.currentTarget.scrollTop / ROW))
          setLeft(e.currentTarget.scrollLeft)
        }}
        onCopy={copy}
        onPaste={paste}
        onKeyDown={keydown}
      >
        <div className="sg-sheet" style={{ width: xs[width], height: height * ROW + LETTER }}>
          <div
            role="row"
            className="sg-row sg-letters"
            style={{ height: LETTER, gridTemplateColumns: template }}
          >
            <div className="sg-corner" role="columnheader" />
            {visibleCols.map((c) => (
              <div
                key={c}
                role="columnheader"
                className={c >= area.c && c <= area.right ? 'sg-mark' : ''}
                style={{
                  gridColumn: c + 2,
                  ...(c < pinnedCols ? { position: 'sticky', left: xs[c], zIndex: 3 } : {}),
                }}
              >
                {letters(c)}
              </div>
            ))}
          </div>
          {[...visible]
            .sort((a, b) => a - b)
            .map((r) => {
              const pinned = r >= pinnedStart && r < header
              const rowTop = LETTER + r * ROW
              return (
                <div
                  key={r}
                  role="row"
                  aria-rowindex={r + 2}
                  className={'sg-row' + (r < header ? ' sg-heading' : '')}
                  style={{
                    height: ROW,
                    gridTemplateColumns: template,
                    ...(pinned
                      ? {
                          position: 'sticky',
                          top: LETTER + (r - pinnedStart) * ROW,
                          marginTop: r === pinnedStart ? pinnedStart * ROW : 0,
                          zIndex: 20 + header - r,
                        }
                      : { position: 'absolute', top: rowTop }),
                  }}
                >
                  <div
                    role="rowheader"
                    className={'sg-index' + (r >= area.r && r <= area.end ? ' sg-mark' : '')}
                  >
                    {r + 1}
                  </div>
                  {visibleCols.map((c) => {
                    const merge = merges.get(r)?.find((m) => m.c <= c && c <= m.right)
                    if (merge && (merge.r !== r || merge.c !== c)) return null
                    const right = merge?.right ?? c
                    const bottom = merge?.end ?? r
                    const current = active.r === r && active.c === c
                    const selected = r <= area.end && bottom >= area.r && c <= area.right && right >= area.c
                    const content = rows[r]?.[c] || ''
                    const editing = current && original !== null
                    return (
                      <div
                        key={c}
                        role="gridcell"
                        aria-colindex={c + 2}
                        aria-selected={selected}
                        aria-colspan={right - c + 1}
                        aria-rowspan={bottom - r + 1}
                        data-ref={address({ r, c })}
                        title={content}
                        className={[
                          'sg-cell',
                          merge && 'sg-merged',
                          selected && 'sg-selected',
                          current && 'sg-current',
                          c < pinnedCols && 'sg-frozen',
                          editing && 'sg-editing',
                        ]
                          .filter(Boolean)
                          .join(' ')}
                        style={{
                          gridColumn: `${c + 2} / span ${right - c + 1}`,
                          height: (bottom - r + 1) * ROW,
                          left: c < pinnedCols ? xs[c] : undefined,
                        }}
                        onMouseDown={(e) => {
                          if (e.button || editing) return
                          e.preventDefault()
                          select({ r, c }, e.shiftKey, false)
                        }}
                        onMouseEnter={(e) => {
                          if (e.buttons === 1 && !editing && viewport.current === document.activeElement)
                            setEnd({ r, c })
                        }}
                        onDoubleClick={() => {
                          if (!editing) edit()
                        }}
                      >
                        {editing ? (
                          <textarea
                            autoFocus
                            className="sg-editor"
                            value={value}
                            spellCheck={false}
                            aria-label={'编辑 ' + addressLabel}
                            maxLength={32767}
                            onChange={(e) => write([[e.target.value]])}
                            onBlur={() => setOriginal(null)}
                            onFocus={(e) => e.currentTarget.setSelectionRange(value.length, value.length)}
                          />
                        ) : (
                          <span>{content}</span>
                        )}
                      </div>
                    )
                  })}
                </div>
              )
            })}
        </div>
      </div>
    </div>
  )
}
