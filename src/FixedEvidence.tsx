import { useEffect, useState } from 'react'
import { ArrowLeft, ArrowRight, Search, FileSearch2, Rows3 } from 'lucide-react'
import { batchApi, label, sides, count, type Batch, type Side } from './batch'
import { type WireSource } from './wire'
import { pads, units, where, describe, type Slice } from './fixed'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import './fixed.css'

export type Locate = { side: Side; line: number; name?: string }
export function FixedSummary({ run, select }: { run: Batch; select: (v: Locate) => void }) {
  const { can } = useAccess()
  const evidence = run.summary.wire?.fixed
  if (!evidence) return null
  return (
    <div className="wf-summary">
      {sides.map((side) => {
        const t = evidence[side]
        if (!t) return null
        const spec = run.config[side] as WireSource
        return (
          <div className="wf-heading" key={side}>
            <Rows3 size={15} />
            <b>
              {label(side)} · {describe(spec.fixed!)}
            </b>
            <small>{count(t.rows)} 笔</small>
            {t.controls.length ? (
              t.controls.map((c) => (
                <span key={c.kind}>
                  {where[c.kind]} {count(c.rows)} 笔吻合
                </span>
              ))
            ) : (
              <small>未设控制记录</small>
            )}
            <small>按约定去空格 {count(t.padded.reduce((a, b) => a + b, 0))} 处</small>
            <span className="wf-gap" />
            {can('batch') && (
              <button className="link" onClick={() => select({ side, line: spec.header })}>
                <FileSearch2 size={14} />
                查看{label(side)}布局
              </button>
            )}
          </div>
        )
      })}
    </div>
  )
}

export function FixedEvidence({
  project,
  run,
  current,
  select,
  close,
}: {
  project: string
  run: Batch
  current: Locate
  select: (v: Locate) => void
  close: () => void
}) {
  const { side, line, name } = current
  const spec = run.config[side] as WireSource
  const summary = run.summary.wire!.fixed![side]!
  const fixed = spec.fixed!
  const min = spec.header,
    max = min + summary.rows - 1
  const [word, search] = useState('')
  const [field, mark] = useState(name || fixed.fields[0].name)
  const [input, write] = useState(String(line))
  const [data, show] = useState<Slice>()
  const [error, fail] = useState('')
  const i = fixed.fields.findIndex((f) => f.name === field)
  const pos = Math.max(0, i)
  const f = data?.fields[pos]
  const controls = summary.controls
  useEffect(() => {
    let active = true
    show(undefined)
    fail('')
    write(String(line))
    batchApi<Slice>(project, 'wireSlice', { id: run.id, side, line })
      .then((v) => {
        if (active) show(v)
      })
      .catch((e) => {
        if (active) fail((e as Error).message)
      })
    return () => {
      active = false
    }
  }, [project, run.id, side, line])
  function locate(line: number) {
    if (line >= min && line <= max && Number.isInteger(line)) select({ side, line, name: field })
  }
  const shown = fixed.fields
    .map((f, n) => ({ f, n }))
    .filter(({ f }) => f.name.toLowerCase().includes(word.trim().toLowerCase()))
  return (
    <Overlay
      title={
        <>
          <Rows3 size={17} />
          {label(side)}定长报文 · 原始行 {line}
        </>
      }
      size="gs-window wf-pop"
      onClose={close}
      footer={
        <>
          <small>
            {min} – {max} 行明细　·　{fixed.fields.length} 列　·　{describe(fixed)}
          </small>
          <button className="secondary" onClick={close}>
            返回字段核对
          </button>
        </>
      }
    >
      <div className="wf-form">
        <div className="wf-heading">
          <b>{run.docs[side].name}</b>
          <span className="wf-gap" />
          <button className="link" disabled={line <= min} onClick={() => locate(line - 1)}>
            <ArrowLeft size={14} />
            前一行
          </button>
          <label className="wf-locate">
            定位原行
            <input
              type="number"
              min={min}
              max={max}
              value={input}
              onChange={(e) => write(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') locate(Number(input))
              }}
            />
          </label>
          <button
            className="link"
            disabled={!Number.isInteger(Number(input)) || Number(input) < min || Number(input) > max}
            onClick={() => locate(Number(input))}
          >
            <Search size={14} />
            定位
          </button>
          <button className="link" disabled={line >= max} onClick={() => locate(line + 1)}>
            后一行
            <ArrowRight size={14} />
          </button>
        </div>
        {!!controls.length && (
          <div className="wf-heading">
            {controls.map((c) => (
              <span key={c.kind}>
                {where[c.kind]} · 第 {c.line} 行 · {c.rows} 笔 {c.date}
              </span>
            ))}
            <span className="wf-gap" />
            <small>声明笔数与 {count(summary.rows)} 笔明细一致</small>
          </div>
        )}
        {error ? (
          <div role="alert" className="wm-warning">
            {error}
          </div>
        ) : !f || !data ? (
          <Spinner />
        ) : (
          <>
            <div className="wf-focus">
              <div className="wf-heading">
                <b>{field}</b>
                <span>
                  {f.start} – {f.end} {units[data.unit]}
                </span>
                <span>{pads[f.pad]}</span>
                <small>原文中的半角空格以「␠」显示</small>
              </div>
              <div className="wf-raw">
                <code>{f.raw.replaceAll(' ', '␠')}</code>
                <ArrowRight size={16} />
                <code>{JSON.stringify(f.value)}</code>
              </div>
            </div>
            <div className="wf-heading">
              <input
                type="search"
                aria-label="筛选定长字段"
                placeholder="按字段名筛选"
                value={word}
                onChange={(e) => search(e.target.value)}
              />
              <small>点击字段查看原文和比对输入值</small>
            </div>
            <div className="wf-list wf-evidence">
              <div>
                <div>
                  {['字段', '位置', '宽度', '处理', '原文', '比对输入', '全批去空格笔数'].map((s) => (
                    <span key={s}>{s}</span>
                  ))}
                </div>
                {shown.map(({ f, n }) => (
                  <button key={n} aria-pressed={n === pos} onClick={() => mark(f.name)}>
                    <b>{f.name}</b>
                    <span>
                      {f.start} – {f.end}
                    </span>
                    <span>{f.width}</span>
                    <span>{pads[f.pad]}</span>
                    <code>{data.fields[n].raw.replaceAll(' ', '␠')}</code>
                    <code>{JSON.stringify(data.fields[n].value)}</code>
                    <span>{count(summary.padded[n])}</span>
                  </button>
                ))}
              </div>
              {!shown.length && <p>没有匹配字段</p>}
            </div>
            <small>原件校验值　{data.sha}</small>
          </>
        )}
      </div>
    </Overlay>
  )
}
