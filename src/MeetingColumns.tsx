import { useState, type ClipboardEvent } from 'react'
import { Plus, Trash2, Table2 } from 'lucide-react'
import { Overlay } from './common'
import { newTable, type Inputs } from './meeting'
import { SCENE_MAX_FIELDS, TEXT_MAX_COLS } from './batch'
import { COL_PAGE, colRange } from './columnWindow'
import { ColPager } from './ColPager'

export function MeetingColumns({
  value,
  target,
  save,
  close,
}: {
  value: Inputs
  target: boolean
  save: (x: Partial<Inputs>) => void
  close: () => void
}) {
  const [t, editT] = useState(value.table || newTable())
  const [s, editS] = useState(value.source)
  const headers = target
    ? ['目标字段', '中文名', '数据类型', '主键', '必填', '值域说明']
    : ['源字段', '中文名', '源类型', '可空', '主键']
  const limit = target ? SCENE_MAX_FIELDS : TEXT_MAX_COLS
  const [rowPage, setRowPage] = useState(0)
  const blank = () => headers.map(() => '')
  const [list, set] = useState<string[][]>(() => {
    const values = target ? t.fields : s.columns || []
    return values.length ? values.map((r) => headers.map((_, i) => r[i] || '')) : [blank(), blank()]
  })
  const [error, fail] = useState('')
  const edit = (i: number, j: number, v: string) =>
    set(list.map((r, k) => (k !== i ? r : r.map((x, m) => (m === j ? v : x)))))
  function paste(e: ClipboardEvent<HTMLInputElement>, i: number, j: number) {
    const text = e.clipboardData.getData('text/plain').replace(/\r/g, '').replace(/\n+$/, '')
    if (!/[\t\n]/.test(text)) return
    e.preventDefault()
    let cells = text.split('\n').map((row) => row.split('\t').map((v) => v.trim()))
    if (cells[0]?.[0] === headers[0]) cells = cells.slice(1)
    if (cells.length + i > limit || cells.some((row) => row.length + j > headers.length))
      return fail('粘贴范围超出表格，请从第一列开始，按表头顺序粘贴')
    const result = list.map((r) => r.slice())
    cells.forEach((row, a) => {
      result[i + a] ??= blank()
      row.forEach((v, b) => {
        result[i + a][j + b] = [3, 4].includes(j + b) ? v.toUpperCase() : v
      })
    })
    set(result)
    fail('')
  }
  const commit = () => {
    const rows = list.filter((r) => r.some((v) => v.trim())).map((r) => r.map((v) => v.trim()))
    if (!rows.length) return fail('请填入字段，或取消编辑')
    if (target && rows.length < 2) return fail('每个目标接口至少需要两行字段')
    if (!target && (!s.table?.trim() || !s.system?.trim())) return fail('请填写系统名称和源表')
    if (target && (!t.table.trim() || !t.label.trim() || !t.sceneName.trim()))
      return fail('请补齐物理表名、中文名和取数场景')
    const unique = new Set<string>()
    for (const [i, row] of rows.entries()) {
      const bad = (msg: string) => fail('第 ' + (i + 1) + ' 行 · ' + msg)
      if (!row[0] || !row[2] || (target && !row[1])) return bad('请填写字段、类型和必要的中文名')
      if (unique.has(row[0].toLowerCase())) return bad('字段名重复')
      unique.add(row[0].toLowerCase())
      if ((row[3] && !/^[YN]$/.test(row[3])) || (row[4] && !(target ? /^[YNC]$/ : /^[YN]$/).test(row[4])))
        return bad('请按表头填入单个标志')
      if (target && (!row[3] || !row[4] || (row[3] === 'Y' && row[4] !== 'Y')))
        return bad('请填写主键和必填属性，主键必须为必填')
    }
    if (target && !rows.some((r) => r[3] === 'Y')) return fail('至少设置一个主键，复合主键可勾选多个')
    save(
      target
        ? { table: { ...t, fields: rows }, scene: '' }
        : { source: { asset: '', table: s.table, system: s.system, columns: rows } },
    )
    close()
  }
  return (
    <Overlay
      title={
        <>
          <Table2 size={18} />
          {target ? '编辑目标接口' : '登记访谈提供的源字段'}
        </>
      }
      size="mt-dialog"
      onClose={close}
      footer={
        <>
          <button className="secondary" onClick={close}>
            取消
          </button>
          <button className="primary" onClick={commit}>
            使用字段定义
          </button>
        </>
      }
    >
      <div className="mt-work mt-columns">
        {target ? (
          <div className="mt-inline">
            {(
              [
                ['table', '目标表'],
                ['label', '表中文名'],
                ['domain', '主题域（选填）'],
                ['sceneName', '取数场景'],
              ] as const
            ).map(([k, title]) => (
              <label key={k}>
                {title}
                <input value={t[k]} onChange={(e) => editT({ ...t, [k]: e.target.value })} />
              </label>
            ))}
          </div>
        ) : (
          <div className="mt-inline">
            <label>
              源系统
              <input value={s.system || ''} onChange={(e) => editS({ ...s, system: e.target.value })} />
            </label>
            <label>
              源表
              <input value={s.table || ''} onChange={(e) => editS({ ...s, table: e.target.value })} />
            </label>
          </div>
        )}
        <div className="mt-subhead">
          <div>
            <b>字段清单</b>
            <small>
              在任意单元格粘贴 Excel 矩形区域。标志填 Y 或 N{target ? '，条件必填可填 C' : '，不明确可留空'}。
            </small>
          </div>
          <button className="link" onClick={() => set([blank(), blank()])}>
            清空字段
          </button>
        </div>
        <div className="mt-scroll">
          <table className="mt-table mt-grid">
            <thead>
              <tr>
                <th>#</th>
                {headers.map((h) => (
                  <th key={h}>{h}</th>
                ))}
                <th />
              </tr>
            </thead>
            <tbody>
              {list
                .slice(colRange(list.length, rowPage, COL_PAGE).start, colRange(list.length, rowPage, COL_PAGE).end)
                .map((r, n) => {
                const i = colRange(list.length, rowPage, COL_PAGE).start + n
                return (
                <tr key={i}>
                  <td>{i + 1}</td>
                  {headers.map((h, j) => (
                    <td key={h}>
                      <input
                        onPaste={(e) => paste(e, i, j)}
                        aria-label={h + ' ' + (i + 1)}
                        value={r[j]}
                        onChange={(e) =>
                          edit(i, j, j === 3 || j === 4 ? e.target.value.toUpperCase() : e.target.value)
                        }
                        placeholder={
                          i === 0
                            ? ['ACCT_NO', '账户编号', 'VARCHAR(40)', target ? 'Y' : 'N', 'Y', '可选'][j]
                            : ''
                        }
                      />
                    </td>
                  ))}
                  <td>
                    <button
                      aria-label={'删除第 ' + (i + 1) + ' 行'}
                      onClick={() => set(list.length === 1 ? [blank()] : list.filter((_, n) => n !== i))}
                    >
                      <Trash2 size={14} />
                    </button>
                  </td>
                </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        <div className="mt-subhead">
          <button className="link" disabled={list.length >= limit} onClick={() => set([...list, blank()])}>
            <Plus size={15} />
            添加一行
          </button>
          <small>
            {list.length} / {limit} 行
          </small>
          <ColPager count={list.length} page={rowPage} size={COL_PAGE} onPage={setRowPage} />
        </div>
        {error && (
          <div role="alert" className="mt-alert">
            {error}
          </div>
        )}
      </div>
    </Overlay>
  )
}
