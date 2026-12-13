import { useEffect, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, ClipboardCopy, FileSearch2, Search } from 'lucide-react'
import { useAccess } from '../Access'
import { binary, type Context, type Detail, type Page, type Reader } from './reference'
import { copy, Loading, useQuery } from './Shared'
import type { Pdf } from '../pdf'

function PdfView({ c, d, n }: { c: Context; d: Detail; n: number }) {
  const [pdf, load] = useState<Pdf>()
  const [error, fail] = useState('')
  const canvas = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const abort = new AbortController()

    async function fetchPdf() {
      const { readPdf } = await import('../pdf')
      const { blob } = await binary(c.project, c.actor, 'original', { id: d.doc.id })
      if (abort.signal.aborted) return
      const v = await readPdf(new File([blob], d.doc.filename), d.doc.sha, abort.signal)

      if (abort.signal.aborted) return
      load(v.pdf)
    }
    fetchPdf().catch((e) => {
      if (!abort.signal.aborted) fail(e.message)
    })
    return () => abort.abort()
  }, [c.project, c.actor, d.doc.id])
  useEffect(() => {
    if (!pdf || !canvas.current) return
    const abort = new AbortController()
    const el = canvas.current
    import('../pdf')
      .then(({ drawPage }) => drawPage(pdf, n, el, abort.signal))
      .catch((e) => {
        if (!abort.signal.aborted) fail(e.message)
      })
    return () => abort.abort()
  }, [pdf, n])
  if (error)
    return (
      <div className="ref-error" role="alert">
        {error}
      </div>
    )
  return (
    <div className="ref-pdf">
      {!pdf && <Loading label="核对 PDF 指纹" />}
      <canvas ref={canvas} key={n} aria-label={'PDF 原件第 ' + n + ' 页'} />
    </div>
  )
}

export default function SourcePages({
  d,
  c,
  target,
  change,
}: {
  d: Detail
  c: Context
  target: Reader
  change: (v: Reader) => void
}) {
  const access = useAccess()
  const n = target.n || 1
  const [visual, open] = useState(false)
  const [q, search] = useState('')
  const [inside, find] = useState('')
  const ref = useRef<HTMLDivElement>(null)
  const state = useQuery<Page>(c.request, 'page', { id: d.doc.id, n })
  const v = state.value
  const outline = d.tree.filter((t) => t.title.toLowerCase().includes(q.trim().toLowerCase()))
  const pages = d.pages
  const next = (i: number) => change({ id: d.doc.id, n: i })
  const lines = v?.text.split('\n') || []
  const needle = inside.toLowerCase().trim()
  const matches = needle
    ? lines.reduce<number[]>((acc, s, i) => {
        if (s.toLowerCase().includes(needle)) acc.push(i)
        return acc
      }, [])
    : []
  const [spot, point] = useState<{ loc: string; index: number }>()
  const loc = JSON.stringify([n, target.line, needle])
  const index =
    spot?.loc === loc ? spot.index : needle ? matches[0] || 0 : Math.max(0, (target.line || 1) - 1)
  const size = 200
  const from = Math.floor(index / size) * size
  const jump = (i: number) => point({ loc, index: i })
  useEffect(() => {
    const el = ref.current
    if (el && v) {
      const active = el.querySelector('[data-active]') as HTMLElement | null
      el.scrollTop = active ? Math.max(0, active.offsetTop - el.clientHeight / 3) : 0
    }
  }, [v, target.line, inside, index])
  const max = d.pages.length
  const pdf = d.doc.filename.toLowerCase().endsWith('.pdf')
  return (
    <div className="ref-split ref-pages-desk">
      <div className="ref-block">
        <div className="ref-cap">
          <FileSearch2 size={15} />
          章节目录
          <span className="ref-grow" />
          {d.tree.length}
        </div>
        <label className="ref-input">
          <Search size={14} />
          <input value={q} onChange={(e) => search(e.target.value)} placeholder="目录内查找" />
        </label>
        <div className="ref-list">
          {outline.slice(0, 400).map((t, i) => (
            <button
              key={i}
              style={{ paddingLeft: 10 + Math.min(4, t.depth) * 12 }}
              onClick={() => next(t.start)}
              aria-pressed={n >= t.start && n <= t.end}
            >
              <span>{t.title}</span>
              <em>
                {t.start}
                {t.end !== t.start ? '–' + t.end : ''}
              </em>
            </button>
          ))}
          {outline.length > 400 && <small>显示前 400 个节点，输入目录关键词可继续筛选</small>}
        </div>
      </div>
      <div className="ref-page-view">
        <div className="ref-line">
          <button className="ref-icon" disabled={n === 1} title="上一单元" onClick={() => next(n - 1)}>
            <ChevronLeft size={16} />
          </button>
          <select value={n} onChange={(e) => next(Number(e.target.value))} aria-label="原文索引单元">
            {pages.map((p) => (
              <option key={p.n} value={p.n}>
                {p.n} · {p.label}
              </option>
            ))}
          </select>
          <button className="ref-icon" disabled={n === max} title="下一单元" onClick={() => next(n + 1)}>
            <ChevronRight size={16} />
          </button>
          <span className="ref-grow" />
          {pdf && access.can('internal') && (
            <button aria-pressed={visual} className="ref-secondary" onClick={() => open(!visual)}>
              {visual ? '收起原页' : '对照 PDF 原页'}
            </button>
          )}
        </div>
        {!v ? (
          <Loading error={state.error} />
        ) : target.sha && target.sha !== v.sha ? (
          <div className="ref-error">引用页指纹已改变，请重新检索原件。</div>
        ) : (
          <>
            <div className="ref-line">
              <b>{v.label}</b>
              <small title={v.sha}>
                {v.method} · SHA-256 {v.sha.slice(0, 12)}…
              </small>
              <span className="ref-grow" />
              <label className="ref-input">
                <Search size={14} />
                <input value={inside} placeholder="单元内定位" onChange={(e) => find(e.target.value)} />
              </label>
            </div>
            {(lines.length > size || needle) && (
              <div className="ref-line">
                {lines.length > size && (
                  <>
                    <button
                      className="ref-icon"
                      title="上一段"
                      disabled={!from}
                      onClick={() => jump(from - size)}
                    >
                      <ChevronLeft size={16} />
                    </button>
                    <small>
                      第 {from + 1}–{Math.min(lines.length, from + size)} 行，共 {lines.length} 行
                    </small>
                    <button
                      className="ref-icon"
                      title="下一段"
                      disabled={from + size >= lines.length}
                      onClick={() => jump(from + size)}
                    >
                      <ChevronRight size={16} />
                    </button>
                  </>
                )}
                {needle && (
                  <>
                    <span className="ref-grow" />
                    <small>命中 {matches.length} 行</small>
                    <button
                      className="ref-link"
                      disabled={!matches.length}
                      onClick={() => jump(matches.find((i) => i > index) ?? matches[0])}
                    >
                      定位下一处
                    </button>
                  </>
                )}
              </div>
            )}
            <div className={'ref-page-pair' + (visual ? ' compare' : '')}>
              {visual && <PdfView c={c} d={d} n={n} />}
              <div className="ref-source" ref={ref}>
                {v.text ? (
                  lines.slice(from, from + size).map((s, j) => {
                    const i = from + j
                    return (
                      <div
                        data-active={i === index ? 'true' : undefined}
                        key={i}
                        className={
                          (needle ? s.toLowerCase().includes(needle) : target.line === i + 1)
                            ? 'ref-highlight'
                            : ''
                        }
                      >
                        <span>{i + 1}</span>
                        <span>{s || ' '}</span>
                        {!!s.trim() && (
                          <button
                            className="ref-icon"
                            title={'复制第 ' + (i + 1) + ' 行及出处'}
                            onClick={() =>
                              void copy(
                                s +
                                  '\n《' +
                                  d.doc.title +
                                  '》' +
                                  d.doc.meta.release +
                                  ' · ' +
                                  v.label +
                                  ' · 单元内第 ' +
                                  (i + 1) +
                                  ' 行 · SHA-256 ' +
                                  d.doc.sha,
                                c.toast,
                              )
                            }
                          >
                            <ClipboardCopy size={14} />
                          </button>
                        )}
                      </div>
                    )
                  })
                ) : (
                  <p>此页未读出文字，请查看原件。</p>
                )}
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
