import { useRef, useState } from 'react'
import { FileSpreadsheet, LockKeyhole, Scan, Upload, Sparkles, ArrowRight, Check, FileUp } from 'lucide-react'
import { label, sizes, type Side, type Material } from './batch'
import {
  coord,
  letters,
  position,
  description,
  units,
  names,
  type Layout,
  type Inspection,
  type GridPlan,
} from './reportGrid'

function Matrix({
  data,
  layout,
  update,
  load,
  locked,
}: {
  data: Inspection
  layout: Layout
  update: (l: Layout) => void
  load: (r: number, c: number) => void
  locked: boolean
}) {
  const [picking, pick] = useState(false)
  const [anchor, mark] = useState('')
  const [jump, find] = useState('')
  const range = (layout.area || '').split(':')
  const first = position(range[0] || ''),
    last = position(range[1] || '')
  const pins = new Set(
    layout.kind === 'pins'
      ? layout.pins
          ?.trim()
          .split(/\r?\n/)
          .map((s) => s.split(/[\s,，]+/)[2]?.toUpperCase())
      : [],
  )
  function select(r: number, c: number) {
    const p = position(anchor)
    if (!p) {
      mark(coord(r, c))
      return
    }
    const area = coord(Math.min(r, p.r), Math.min(c, p.c)) + ':' + coord(Math.max(r, p.r), Math.max(c, p.c))
    update({ ...layout, area })
    pick(false)
    mark('')
  }
  const target = position(jump)
  const invalid = !target || target.r > data.height || target.c > data.width
  function goto() {
    if (!invalid) {
      load(target.r, target.c)
      find('')
    }
  }
  const area = layout.kind === 'area'
  const valid = first && last
  return (
    <>
      <div className="gs-mini">
        <span>
          {data.height} 行 × {data.width} 列{data.merges > 0 ? ' · ' + data.merges + ' 组合并' : ''}
        </span>
        {!locked && area && (
          <button
            className="link"
            aria-pressed={picking}
            onClick={() => {
              pick(!picking)
              mark('')
            }}
          >
            <Scan size={14} />
            {picking ? (anchor ? '已选 ' + anchor + '，点选对角格' : '请点选起始格') : '框选金额区'}
          </button>
        )}
        {(data.height > 40 || data.width > 20) && (
          <div className="gs-jump">
            <input
              placeholder="如 C9"
              aria-label="跳到原格"
              value={jump}
              onChange={(e) => find(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') goto()
              }}
            />
            <button title="定位原格" className="icon-btn" disabled={invalid} onClick={goto}>
              <ArrowRight size={14} />
            </button>
            {(data.start !== 1 || data.col !== 1) && (
              <button className="link" onClick={() => load(1, 1)}>
                回表头
              </button>
            )}
          </div>
        )}
      </div>
      <div className={'gs-scroller' + (picking ? ' choosing' : '')} key={data.start + '-' + data.col}>
        <table className="gs-table">
          <thead>
            <tr>
              <th></th>
              {data.rows[0].map((_, i) => (
                <th key={i}>{letters(i + data.col)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.rows.map((row, ri) => {
              const r = ri + data.start
              return (
                <tr key={r}>
                  <th>{r}</th>
                  {row.map((value, ci) => {
                    const c = ci + data.col
                    const addr = coord(r, c)
                    const isRow = valid && r >= first.r && r <= last.r
                    const isCol = valid && c >= first.c && c <= last.c
                    const amount = area ? isRow && isCol : pins.has(addr)
                    const axis =
                      area &&
                      ((isRow && letters(c) === layout.rowCode?.toUpperCase()) ||
                        (isCol && r === Number(layout.colCode)))
                    const tone =
                      anchor === addr
                        ? 'picked'
                        : amount
                          ? value.trim()
                            ? 'value'
                            : 'missing'
                          : axis
                            ? 'axis'
                            : ''
                    return (
                      <td key={c} className={tone} title={addr + '  ' + (value || '空白')}>
                        {picking ? (
                          <button aria-label={'选取 ' + addr} onClick={() => select(r, c)}>
                            {value || '·'}
                          </button>
                        ) : (
                          <span>{value || (amount ? '空白' : '')}</span>
                        )}
                      </td>
                    )
                  })}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </>
  )
}

type Props = {
  side: Side
  plan: GridPlan
  data?: Inspection
  materials: Material[]
  locked: boolean
  load: (side: Side, doc: Material | File, sheet?: string, start?: number, col?: number) => void
  update: (v: Partial<GridPlan>) => void
}

export default function GridSheet({ side, plan, data, materials, locked, load, update }: Props) {
  const input = useRef<HTMLInputElement>(null)
  const [drag, setDrag] = useState(false)
  const baseline = locked && side === 'right'
  const source = plan[side],
    layout = plan.layouts[side]
  const doc = materials.find((d) => d.id === source.id)
  const who = label(side)
  const axis = (value: Layout) => update({ layouts: { ...plan.layouts, [side]: value } })
  const resetInput = () => input.current?.click()
  const isArea = layout.kind === 'area'
  return (
    <section
      className={'gs-sheet ' + side + (drag ? ' drag' : '')}
      onDragOver={(e) => {
        e.preventDefault()
        if (!baseline) setDrag(true)
      }}
      onDragLeave={() => setDrag(false)}
      onDrop={(e) => {
        e.preventDefault()
        setDrag(false)
        if (!baseline && e.dataTransfer.files[0]) load(side, e.dataTransfer.files[0])
      }}
    >
      <header className="gs-cap">
        <strong>{side === 'left' ? '本次报表' : '基准报表'}</strong>
        {baseline ? (
          <small>
            <LockKeyhole size={13} />
            基准已锁定
          </small>
        ) : (
          <>
            {materials.length > 0 && (
              <select
                aria-label={who + '项目表样'}
                value={source.id}
                onChange={(e) => {
                  const chosen = materials.find((d) => d.id === e.target.value)
                  if (chosen) load(side, chosen)
                }}
              >
                <option value="" disabled>
                  从项目材料选择
                </option>
                {materials.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name} · {d.sha.slice(0, 6)}
                  </option>
                ))}
              </select>
            )}
            {doc && (
              <button className="link" onClick={resetInput}>
                <Upload size={13} />
                更换
              </button>
            )}
            <input
              type="file"
              accept=".xlsx"
              hidden
              ref={input}
              aria-label={'上传' + who + '表样'}
              onChange={(e) => {
                const file = e.target.files?.[0]
                e.target.value = ''
                if (file) load(side, file)
              }}
            />
          </>
        )}
      </header>
      {!doc || !data ? (
        <button className="gs-drop" onClick={resetInput} disabled={baseline}>
          <FileUp size={28} strokeWidth={1.6} />
          <b>{baseline ? '正在读取已锁定基准' : '选择或拖入' + who + '报表'}</b>
          <small>{side === 'left' ? '系统初始化结果或当期报表' : '历史留档或经确认的独立基准'}</small>
          <span>XLSX · 16 MB 以内</span>
        </button>
      ) : (
        <>
          <div className="gs-file">
            <FileSpreadsheet size={16} />
            <span title={doc.name + ' · ' + sizes(doc.size) + ' · ' + doc.sha}>{doc.name}</span>
            <select
              disabled={locked}
              aria-label={who + '工作表'}
              value={source.sheet}
              onChange={(e) => load(side, doc, e.target.value)}
            >
              {doc.sheets.map((s) => (
                <option key={s.name}>{s.name}</option>
              ))}
            </select>
            <select
              aria-label={who + '金额单位'}
              value={plan.units[side]}
              disabled={locked}
              onChange={(e) => update({ units: { ...plan.units, [side]: e.target.value } })}
            >
              <option value="" disabled>
                选单位
              </option>
              {units.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </div>
          <div className="gs-tools">
            {!locked ? (
              <div className="gs-switch">
                <button aria-pressed={isArea} onClick={() => axis({ ...layout, kind: 'area' })}>
                  行列取值
                </button>
                <button aria-pressed={!isArea} onClick={() => axis({ ...layout, kind: 'pins' })}>
                  逐格定位
                </button>
              </div>
            ) : (
              <span>
                <LockKeyhole size={13} />
                {description(layout)}
              </span>
            )}
            {!locked && isArea && data.options.length > 0 && (
              <div className="gs-propose">
                <Sparkles size={13} />
                {data.options.length > 1 ? (
                  <select
                    aria-label={who + '范围建议'}
                    value=""
                    onChange={(e) => axis(data.options[Number(e.target.value)].layout)}
                  >
                    <option value="" disabled>
                      候选区域 · {data.options.length}
                    </option>
                    {data.options.map((o, i) => (
                      <option key={i} value={i}>
                        {description(o.layout)} · 锚点 {o.anchor}
                      </option>
                    ))}
                  </select>
                ) : (
                  <button
                    className="link"
                    title={'编码锚点 ' + data.options[0].anchor}
                    onClick={() => axis(data.options[0].layout)}
                  >
                    使用建议 {data.options[0].layout.area}
                  </button>
                )}
              </div>
            )}
          </div>
          {isArea ? (
            !locked && (
              <div className="gs-layout">
                {(
                  [
                    ['area', '金额区', 'C6:D10'],
                    ['rowCode', '行码列', 'A'],
                    ['colCode', '列码行', '5'],
                    ['rowName', '行名列', '可选'],
                    ['colName', '列名行', '可选'],
                  ] as const
                ).map(([key, title, hint]) => (
                  <label key={key}>
                    {title}
                    <input
                      aria-label={who + title}
                      maxLength={key === 'area' ? 24 : 5}
                      autoComplete="off"
                      value={layout[key] || ''}
                      placeholder={hint}
                      onChange={(e) => axis({ ...layout, [key]: e.target.value.toUpperCase() })}
                    />
                  </label>
                ))}
              </div>
            )
          ) : (
            <label className="gs-pins">
              每行填写行码、列码、单元格和指标名，支持粘贴 Excel 四列
              <textarea
                disabled={locked}
                rows={3}
                aria-label={who + '定位清单'}
                placeholder={'01 A C6 贷款期末余额\n02 B E9 存款期初余额'}
                value={layout.pins || ''}
                onChange={(e) => axis({ ...layout, pins: e.target.value })}
              />
            </label>
          )}
          <Matrix
            data={data}
            key={doc.id + '-' + source.sheet + '-' + layout.kind}
            layout={layout}
            locked={locked}
            update={axis}
            load={(r, c) => load(side, doc, source.sheet, r, c)}
          />
          {Object.keys(data.markers).length > 0 && (
            <div className="gs-flags">
              <Check size={14} />
              表头
              {Object.entries(data.markers).map(([k, m]) => (
                <span key={k} title={names[k] + ' · ' + m.cell}>
                  {m.cell} {m.multiple ? '多值' : m.value}
                </span>
              ))}
            </div>
          )}
          {doc.warnings.map((w) => (
            <small key={w} className="gs-warning">
              {w}
            </small>
          ))}
        </>
      )}
    </section>
  )
}
