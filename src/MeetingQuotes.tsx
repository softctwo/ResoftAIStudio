import { useState } from 'react'
import { ChevronLeft, ChevronRight, Quote, Search, Sparkles } from 'lucide-react'
import { type Analysis, type Field, type Choice, type Call, type Action } from './meeting'

type Suggestion = { field: string; line: number; model: string }
export function MeetingQuotes({
  a,
  f,
  d,
  patch,
  call,
  act,
  model,
  readOnly = false,
}: {
  a: Analysis
  f: Field
  d: Choice
  patch: (change: Partial<Choice>) => void
  call: Call
  act: Action
  model: boolean
  readOnly?: boolean
}) {
  const [term, q] = useState('')
  const [mode, set] = useState<'auto' | 'all' | 'refs'>(f.suggestion.lines.length ? 'auto' : 'all')
  const [page, turn] = useState(0)
  const [advice, advise] = useState<Suggestion>()
  const options = a.lines.map((_, i) => i + 1).filter((n) => !readOnly || d.refs.includes(n))
  const shown = options.filter(
    (n) =>
      (mode === 'all' ||
        readOnly ||
        (mode === 'auto' && f.suggestion.lines.includes(n)) ||
        d.refs.includes(n)) &&
      (!term || ('P' + n + ' ' + a.lines[n - 1]).toLowerCase().includes(term.toLowerCase().trim())),
  )
  const size = 12
  const index = Math.min(Math.max(0, Math.ceil(shown.length / size) - 1), page)
  const pageLines = shown.slice(index * size, index * size + size)
  const modelAction = () =>
    act(async () => {
      const prediction = await call<Suggestion>('advise', {
        stamp: a.stamp,
        input: a.source,
        field: f.id,
        refs: pageLines,
      })
      advise(prediction)
    })
  const pair = (n: number) => f.suggestion.quotes.find((q) => q.prompt && (q.line === n || q.prompt === n))
  const linked = (n: number) => {
    const q = pair(n)
    return q?.prompt ? [q.line, q.prompt] : [n]
  }
  const include = (n: number) => [...new Set([...d.refs, ...linked(n)])].sort((a, b) => a - b)
  const select = (n: number, on: boolean) =>
    patch({ refs: on ? include(n) : d.refs.filter((k) => !linked(n).includes(k)) })
  return (
    <div className="mt-quotes">
      <div className="mt-card-head">
        <div>
          <Quote size={15} />
          <h3>访谈原话</h3>
          <small>引用 {d.refs.length} / 12</small>
        </div>
        {!readOnly && (
          <button
            className="mt-model"
            title={model ? '仅将本页原话与候选列发给本机模型' : '在系统设置启用本地模型'}
            disabled={!model || !pageLines.length}
            onClick={modelAction}
          >
            <Sparkles size={14} />
            AI 查证
          </button>
        )}
      </div>
      {!readOnly && (
        <>
          <div className="mt-line-tools">
            <div className="mt-tabs">
              {(
                [
                  ['auto', '命中段落'],
                  ['all', '全部'],
                  ['refs', '已引用'],
                ] as const
              ).map(([k, name]) => (
                <button
                  key={k}
                  className={k === mode ? 'on' : ''}
                  onClick={() => {
                    set(k)
                    turn(0)
                    q('')
                    advise(undefined)
                  }}
                >
                  {name}
                </button>
              ))}
            </div>
            <label className="mt-search">
              <Search size={14} />
              <input
                value={term}
                onChange={(e) => {
                  q(e.target.value)
                  turn(0)
                  advise(undefined)
                }}
                placeholder="段号或关键词"
              />
            </label>
          </div>
          {advice && (
            <div className="mt-ai-hint">
              <Sparkles size={13} /> {advice.model} ·{' '}
              {advice.line
                ? '建议复核 P' + advice.line + (advice.field ? ' / ' + advice.field : '，物理来源待核')
                : '未找到能相互印证的段落和来源，保留原选择'}
            </div>
          )}
        </>
      )}
      <div className="mt-line-entries">
        {pageLines.map((n) => (
          <label key={n} className={d.refs.includes(n) ? 'mt-ref chosen' : 'mt-ref'}>
            {!readOnly && (
              <input
                type="checkbox"
                checked={d.refs.includes(n)}
                onChange={(e) => select(n, e.target.checked)}
                disabled={include(n).length > 12 && !d.refs.includes(n)}
              />
            )}
            <b>P{n}</b>
            <span>
              {pair(n) && (
                <small className="mt-label">
                  问答 · P{pair(n)!.prompt}
                  {pair(n)!.prompt !== pair(n)!.line ? ' / P' + pair(n)!.line : ''}　
                </small>
              )}
              {a.lines[n - 1]}
            </span>
          </label>
        ))}
        {!shown.length && (
          <small>{readOnly ? '未关联原话' : '没有匹配的段落，可在全部原话中自行选择。'}</small>
        )}
      </div>
      {shown.length > size && (
        <div className="mt-opts">
          <button
            aria-label="前一页原话"
            className="mt-nudge"
            disabled={!index}
            onClick={() => {
              turn(index - 1)
              advise(undefined)
            }}
          >
            <ChevronLeft size={14} />
          </button>
          <small>
            {index + 1} / {Math.ceil(shown.length / size)}
          </small>
          <button
            aria-label="后一页原话"
            className="mt-nudge"
            disabled={(index + 1) * size >= shown.length}
            onClick={() => {
              turn(index + 1)
              advise(undefined)
            }}
          >
            <ChevronRight size={14} />
          </button>
        </div>
      )}
    </div>
  )
}
