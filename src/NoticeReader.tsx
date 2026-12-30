import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Check,
  ChevronLeft,
  ChevronRight,
  FileCheck2,
  FileSearch,
  Minus,
  Plus,
  ScanText,
  ShieldCheck,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import { api } from './domain'
import {
  clean,
  methodTitle,
  pageSummary,
  parsePages,
  textLength,
  verifyPages,
  type DraftPage,
  type NoticeCover,
  type ReadProps,
} from './notice'
import { drawPage, extract, readPdf, scanPage, tidy, type Pdf } from './pdf'
import './notice.css'

function PageImage({ pdf, number, zoom }: { pdf: Pdf; number: number; zoom: number }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const [status, set] = useState('加载原页')
  useEffect(() => {
    const signal = new AbortController()
    drawPage(pdf, number, canvas.current!, signal.signal).then(
      () => {
        if (!signal.signal.aborted) set('')
      },
      () => {
        if (!signal.signal.aborted) set('无法绘制此页，请用本地阅读器核对原件')
      },
    )
    return () => signal.abort()
  }, [pdf, number])
  return (
    <div className="pf-paper">
      {status && <div className="pf-loading">{status}</div>}
      <canvas
        ref={canvas}
        hidden={!!status}
        aria-label={'PDF 原件第 ' + number + ' 页'}
        style={{ width: zoom + '%' }}
      />
    </div>
  )
}

export default function NoticeReader({ file, apply, proof, close, project }: ReadProps) {
  const [pdf, doc] = useState<Pdf>()
  const [sha, hash] = useState('')
  const [drafts, write] = useState<Record<number, DraftPage>>({})
  const [number, move] = useState(proof?.mark.number || 1)
  const [pages, select] = useState<number[]>([])
  const [range, setRange] = useState('')
  const [error, fail] = useState('')
  const [busy, doing] = useState('校验文件')
  const [agreed, confirm] = useState(false)
  const [zoom, scale] = useState(100)
  const [cover, setCover] = useState<NoticeCover>()
  const current = drafts[number]
  const total = pdf?.numPages || 0
  const ocr = !!window.regpilotOCR
  const selected = pages.includes(number)
  const rangeDirty = pageSummary(pages) !== range
  const work = useRef<AbortController | undefined>(undefined)
  const available = useMemo(() => pages.filter((n) => !clean(drafts[n]?.text || '')), [pages, drafts])
  const [chars, clauses] = useMemo(() => {
    const all = pages.map((n) => clean(drafts[n]?.text || '')).join('\n')
    return [textLength(all), all.split(/(?<=[。！？；])|\n/).filter((s) => s.trim()).length]
  }, [pages, drafts])
  const warning = !pages.length
    ? '请选择需要解读的页面'
    : rangeDirty
      ? '请先应用新页码'
      : available.length
        ? '第 ' +
          pageSummary(available.slice(0, 5)) +
          (available.length > 5 ? ' 等' : '') +
          ' 页待补文字或移出'
        : chars > 50000 || clauses > 500
          ? '超过 5 万字或 500 个片段，请缩小范围'
          : ''
  function change(n: number, next: DraftPage) {
    write((d) => ({ ...d, [n]: next }))
    confirm(false)
  }
  async function load(source: Pdf, numbers: number[], cache: Record<number, DraftPage>, signal: AbortSignal) {
    select(numbers)
    setRange(pageSummary(numbers))
    confirm(false)
    fail('')
    if (numbers.length && !numbers.includes(number)) move(numbers[0])
    const pending = numbers.filter((n) => !cache[n])
    let size = Object.values(cache).reduce((a, p) => a + p.raw.length, 0)
    try {
      for (const [i, n] of pending.entries()) {
        doing('提取文字 ' + (i + 1) + ' / ' + pending.length)
        const data = await extract(source, n, signal)
        if (signal.aborted) return
        size += data.raw.length
        if (size > 2000000) throw Error('累计文字量过大，请关闭窗口后分批选择页面')
        change(n, data)
      }
    } catch (e) {
      if (!signal.aborted) fail((e as Error).message)
    } finally {
      if (!signal.aborted) doing('')
    }
  }
  useEffect(() => {
    const controller = new AbortController()
    const signal = controller.signal
    work.current = controller
    readPdf(file, proof?.mark.sha, signal)
      .then(async ({ pdf, sha }) => {
        if (signal.aborted) return
        doc(pdf)
        hash(sha)
        if (proof) {
          doing('')
          return
        }
        let initial = Array.from({ length: Math.min(20, pdf.numPages) }, (_, i) => i + 1)
        if (project) {
          try {
            const listed = await api<{ notices?: NoticeCover[] }>(
              'catalog?project=' + encodeURIComponent(project),
            )
            const found = listed.notices?.find((item) => item.sha === sha)
            if (found) {
              setCover(found)
              if (found.remaining.length) initial = found.remaining.slice(0, 20)
            }
          } catch {
            /* 目录暂不可用时仍按本批选页 */
          }
        }
        if (signal.aborted) return
        work.current = new AbortController()
        await load(pdf, initial, {}, work.current.signal)
      })
      .catch((e) => {
        if (!signal.aborted) {
          doing('')
          fail(e.message)
        }
      })
    return () => {
      controller.abort()
      work.current?.abort()
    }
  }, [file, proof?.mark.sha, project])
  function revise(numbers?: number[]) {
    try {
      const next = numbers ?? parsePages(range, total)
      if (next.length > 200) throw Error('每批最多选择 200 页')
      work.current = new AbortController()
      void load(pdf!, next, drafts, work.current.signal)
    } catch (e) {
      fail((e as Error).message)
    }
  }
  function edit(text: string) {
    if (!current) return
    fail('')
    change(number, { ...current, text, edited: text !== tidy(current.raw) })
  }
  function stop() {
    work.current?.abort()
    work.current = new AbortController()
    doing('')
    fail('已停止。已处理的页面会保留，待补页面可重新应用页码。')
  }
  async function scan(numbers: number[]) {
    if (!pdf || !numbers.length) return
    if (
      numbers.some((n) => clean(drafts[n]?.text || '')) &&
      !window.confirm('本机识别结果将替换当前页文字，请先确认。')
    )
      return
    const controller = new AbortController()
    work.current = controller
    const failed: number[] = []
    fail('')
    confirm(false)
    for (const [i, n] of numbers.entries()) {
      if (controller.signal.aborted) return
      doing('本机识别 ' + (i + 1) + ' / ' + numbers.length)
      try {
        const result = await scanPage(pdf, n, controller.signal)
        if (controller.signal.aborted) return
        if (!result.text) failed.push(n)
        else change(n, result)
      } catch {
        failed.push(n)
      }
    }
    if (!controller.signal.aborted) {
      doing('')
      if (failed.length) fail('第 ' + pageSummary(failed.slice(0, 8)) + ' 页未识别到可用文字，请手动核对。')
    }
  }
  async function useText() {
    if (!apply || !agreed || warning || busy) return
    doing('核验文字')
    try {
      const { text, source } = await verifyPages(file.name, sha, total, pages, drafts)
      if (!work.current?.signal.aborted) apply(text, source)
    } catch (e) {
      doing('')
      fail((e as Error).message)
    }
  }
  const title = proof ? '核对 PDF 原页' : '发文原件核对'
  return (
    <Overlay
      title={
        <>
          <FileSearch size={21} />
          {title}
        </>
      }
      size="results pf-window"
      onClose={close}
      footer={
        <>
          {pdf && !proof ? (
            <>
              <label className="pf-agree">
                <input
                  type="checkbox"
                  checked={agreed}
                  onChange={(e) => confirm(e.target.checked)}
                  disabled={!!busy || !!warning}
                />
                已核对所选页文字、数字和条款边界
              </label>
              {busy && busy !== '核验文字' ? (
                <button className="secondary" onClick={stop}>
                  停止处理
                </button>
              ) : (
                <button className="secondary" onClick={close}>
                  取消
                </button>
              )}
              <button className="primary" onClick={useText} disabled={!!busy || !!warning || !agreed}>
                <Check size={16} />
                使用核对文字
              </button>
            </>
          ) : (
            <button className="secondary" onClick={close}>
              返回
            </button>
          )}
        </>
      }
    >
      {!pdf ? (
        <div className="pf-loading">
          {busy && <Spinner />}
          {error || busy}
        </div>
      ) : (
        <>
          <div className="pf-head">
            <div className="pf-info">
              <strong title={file.name}>{file.name}</strong>
              <small title={'SHA-256 ' + sha}>
                共 {total} 页　·　SHA-256　{sha.slice(0, 14)}…
              </small>
            </div>
            {!proof && (
              <div className="pf-range">
                <label htmlFor="pf-range">解读页码</label>
                <input
                  id="pf-range"
                  placeholder="1-4, 6"
                  value={range}
                  maxLength={1500}
                  onChange={(e) => {
                    setRange(e.target.value)
                    fail('')
                    confirm(false)
                  }}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') revise()
                  }}
                  disabled={!!busy}
                />
                <button className="secondary" disabled={!!busy} onClick={() => revise()}>
                  应用页码
                </button>
              </div>
            )}
            {proof ? (
              <strong className="pf-good">
                <ShieldCheck size={17} />
                原件摘要一致
              </strong>
            ) : (
              <div className="pf-summary">
                <strong>{pages.length} 页</strong>
                <span>
                  {chars.toLocaleString()} 字　·　{clauses} 个片段
                  {cover
                    ? cover.remaining.length
                      ? '　·　已归档 ' + cover.covered.length + ' 页，剩余可续做'
                      : '　·　原件页已全部归档'
                    : ''}
                </span>
              </div>
            )}
          </div>
          <section className="pf-grid">
            <div className="pf-viewer">
              <div className="pf-controls">
                <button aria-label="上一页" disabled={number <= 1} onClick={() => move(number - 1)}>
                  <ChevronLeft size={17} />
                </button>
                <select aria-label="定位原页" value={number} onChange={(e) => move(+e.target.value)}>
                  {Array.from({ length: total }, (_, i) => i + 1).map((n) => (
                    <option key={n} value={n}>
                      第 {n} 页
                      {proof
                        ? ''
                        : !pages.includes(n)
                          ? ' · 未选'
                          : available.includes(n)
                            ? ' · 待补'
                            : ' · 已选'}
                    </option>
                  ))}
                </select>
                <button aria-label="下一页" disabled={number >= total} onClick={() => move(number + 1)}>
                  <ChevronRight size={17} />
                </button>
                <span />
                <button aria-label="缩小原页" disabled={zoom === 60} onClick={() => scale(zoom - 20)}>
                  <Minus size={16} />
                </button>
                <button onClick={() => scale(100)} aria-label="适应宽度">
                  {zoom}%
                </button>
                <button aria-label="放大原页" disabled={zoom === 220} onClick={() => scale(zoom + 20)}>
                  <Plus size={16} />
                </button>
              </div>
              <PageImage key={number} pdf={pdf} number={number} zoom={zoom} />
            </div>
            <div className="pf-correct">
              {proof ? (
                <div className="pf-proof">
                  <small>归档条款　·　{proof.mark.name}</small>
                  <h3>
                    第 {proof.mark.number} 页　第 {proof.mark.line} 行
                  </h3>
                  <span>
                    {methodTitle[proof.mark.method]}
                    {proof.mark.edited ? ' · 有人工修改' : ''}
                  </span>
                  <p>{proof.text}</p>
                  {number !== proof.mark.number && (
                    <button className="link" onClick={() => move(proof.mark.number)}>
                      返回条款所在页
                    </button>
                  )}
                  <small>行号按归档核对文字计算。请复核原件中的条号、上下文、单位和适用范围。</small>
                  <code>SHA-256　{sha}</code>
                </div>
              ) : (
                <>
                  <div className="pf-actions">
                    <strong>第 {number} 页</strong>
                    {selected && current && (
                      <span>
                        {methodTitle[current.method]}
                        {current.edited ? ' · 已修改' : ''}
                      </span>
                    )}
                    <button
                      className="link"
                      disabled={!!busy || rangeDirty}
                      onClick={() =>
                        revise(
                          selected
                            ? pages.filter((x) => x !== number)
                            : [...pages, number].sort((a, b) => a - b),
                        )
                      }
                    >
                      {selected ? '移出本页' : '加入本页'}
                    </button>
                  </div>
                  {selected && current ? (
                    <>
                      <div className="pf-edit-tools">
                        {ocr && (
                          <button onClick={() => scan([number])} disabled={!!busy}>
                            <ScanText size={15} />
                            本页识别
                          </button>
                        )}
                        {current.raw && (
                          <>
                            <button
                              onClick={() => edit(current.raw)}
                              disabled={!!busy || current.text === current.raw}
                            >
                              恢复原始分行
                            </button>
                            <button
                              onClick={() => edit(tidy(current.raw))}
                              disabled={!!busy || current.text === tidy(current.raw)}
                            >
                              整理断行
                            </button>
                          </>
                        )}
                        <small>{textLength(clean(current.text))} 字</small>
                      </div>
                      <textarea
                        aria-label="本页核对文字"
                        value={current.text}
                        readOnly={!!busy}
                        maxLength={60000}
                        spellCheck={false}
                        onChange={(e) => edit(e.target.value)}
                        placeholder={
                          ocr
                            ? '没有可用文字，请点本页识别或人工录入。'
                            : '没有可用文字。可在这里录入本页文字，或使用 Mac 本地桌面端识别扫描件。'
                        }
                      />
                      {current.warnings.map((x) => (
                        <small className="pf-alert" key={x}>
                          {x}
                        </small>
                      ))}
                      <small>
                        默认整理段内断行、去除独立页码。标题、表格、多栏及跨页条款请对照原件校正。按换行和句末标点拆分。
                      </small>
                    </>
                  ) : (
                    <div className="pf-loading">
                      {selected ? '等待提取，可重新应用页码。' : '此页不参与解读。'}
                    </div>
                  )}
                  <div className="pf-feedback">
                    {busy ? (
                      <span>
                        <Spinner />
                        {busy}
                      </span>
                    ) : (
                      <>
                        {error || warning ? (
                          <span className="pf-alert">{error || warning}</span>
                        ) : (
                          <span className="pf-good">
                            <FileCheck2 size={16} />
                            所选页均有文字
                          </span>
                        )}
                        {!!available.length && !rangeDirty && (
                          <div>
                            <button
                              className="link"
                              onClick={() => move(available.find((n) => n > number) || available[0])}
                            >
                              定位待补页
                            </button>
                            {ocr && (
                              <button className="link" onClick={() => scan(available)}>
                                识别待补页
                              </button>
                            )}
                          </div>
                        )}
                      </>
                    )}
                  </div>
                </>
              )}
            </div>
          </section>
          <div className="pf-note">
            <ShieldCheck size={16} />
            {proof
              ? '复核在本地完成，原件不会发送给沙箱。'
              : 'PDF 留在本机。执行时保存文件名、摘要、所选页码和核对文字。' +
                (cover
                  ? '同一原件可按剩余页续做；缺页或摘要不一致时不能引用条款。已记录 ' +
                    cover.slices.length +
                    ' 次选页。'
                  : total > 20
                    ? '默认仅选前 20 页。'
                    : '') +
                '每次最多 200 页、5 万字、500 个片段。' +
                (ocr ? '' : '当前环境没有本机识别。无文字页请人工录入，或改用打包的 Mac 客户端。')}
          </div>
        </>
      )}
    </Overlay>
  )
}
