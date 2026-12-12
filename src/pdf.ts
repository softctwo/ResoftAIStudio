import {
  getDocument,
  GlobalWorkerOptions,
  AnnotationMode,
  type PDFDocumentProxy,
  type PDFPageProxy,
} from 'pdfjs-dist'
import { clean, digest, textLength, type DraftPage } from './notice'
type Found = { text: string; x: number; y: number; height: number; width?: number; confidence?: number }
declare global {
  interface Window {
    regpilotOCR?: { page: (bytes: Uint8Array) => Promise<Found[]> }
  }
}

const root = new URL('/pdfjs/', location.href).href
GlobalWorkerOptions.workerSrc = root + 'pdf.worker.js'
export type Pdf = PDFDocumentProxy

export async function readPdf(file: File, expected: string | undefined, signal: AbortSignal) {
  if (!/\.pdf$/i.test(file.name) || textLength(file.name) > 180 || /[\\/\r\n]/.test(file.name))
    throw Error('请选择文件名在 180 字以内的 PDF 文件')
  if (!file.size || file.size > 32 * 1024 * 1024) throw Error('仅支持 32 MB 以内、非空的 PDF 文件')
  const bytes = await file.arrayBuffer()
  const sha = await digest(bytes)
  if (expected && sha !== expected) throw Error('原件摘要不一致。请重新选择该次发文解读时使用的 PDF。')
  if (!new TextDecoder().decode(new Uint8Array(bytes, 0, Math.min(bytes.byteLength, 1024))).includes('%PDF-'))
    throw Error('未检测到 PDF 文件头，请核实文件格式')
  signal.throwIfAborted()
  const task = getDocument({
    data: new Uint8Array(bytes),
    cMapUrl: root + 'cmaps/',
    cMapPacked: true,
    standardFontDataUrl: root + 'standard_fonts/',
    wasmUrl: root + 'wasm/',
    useWasm: false,
    maxImageSize: 32_000_000,
    canvasMaxAreaInBytes: 32 * 1024 * 1024,
    useSystemFonts: true,
    enableXfa: false,
    stopAtErrors: true,
    verbosity: 0,
  })
  const stop = () => {
    void task.destroy().catch(() => {})
  }
  signal.addEventListener('abort', stop, { once: true })
  const pdf = await task.promise.catch((e) => {
    stop()
    throw Error(
      e.name === 'PasswordException'
        ? '加密 PDF 无法直接读取，请在获授权后使用可读版本'
        : 'PDF 读取失败，请核实原件是否完整或使用可读版本',
    )
  })
  if (pdf.numPages < 1 || pdf.numPages > 1000) {
    stop()
    throw Error('支持 1 至 1000 页 PDF，请分册处理')
  }
  return { pdf, sha }
}

function viewport(page: PDFPageProxy, scan = false) {
  const { width, height } = page.getViewport({ scale: 1 })
  if (![width, height].every((v) => Number.isFinite(v) && v > 0)) throw Error('页面尺寸异常')
  const scale = Math.min(
    (scan ? 4000 : 2050) / Math.max(width, height),
    Math.sqrt((scan ? 5000000 : 3000000) / (width * height)),
  )
  return page.getViewport({ scale })
}
// No links, forms, annotations, document actions, attachments or HTML are rendered.
export async function drawPage(
  pdf: Pdf,
  n: number,
  canvas: HTMLCanvasElement,
  signal: AbortSignal,
  scan = false,
) {
  const page = await pdf.getPage(n)
  signal.throwIfAborted()
  const view = viewport(page, scan)
  canvas.width = Math.ceil(view.width)
  canvas.height = Math.ceil(view.height)
  const render = page.render({ canvas, viewport: view, annotationMode: AnnotationMode.DISABLE })
  const cancel = () => render.cancel()
  signal.addEventListener('abort', cancel, { once: true })
  try {
    await render.promise
  } finally {
    signal.removeEventListener('abort', cancel)
    page.cleanup()
  }
}

function ordered(items: Found[]) {
  if (items.length > 30000) throw Error('页面元素过多')
  const rows: Found[][] = []
  for (const item of items.sort((a, b) => a.y - b.y)) {
    const row = rows.at(-1)
    if (!row || Math.abs(item.y - row[0].y) > Math.max(row[0].height, item.height) * 0.45) rows.push([item])
    else row.push(item)
  }
  return rows
    .map((row) => {
      let text = '',
        last: Found | undefined
      for (const item of row.sort((a, b) => a.x - b.x)) {
        if (
          last &&
          !/\s$/.test(text) &&
          !/^\s/.test(item.text) &&
          (last.width === undefined || item.x - last.x - last.width > item.height * 0.23)
        )
          text += ' '
        text += item.text
        last = item
      }
      return clean(text)
    })
    .filter(Boolean)
}
// Treat line joining as a suggestion. Keep the unmerged extraction available on each page.
export function tidy(raw: string) {
  const original = raw.split('\n'),
    lines: string[] = []
  for (const [i, line] of original.entries()) {
    if (
      (i === 0 || i === original.length - 1) &&
      /^(?:[-—–]\s*)?(?:第\s*)?\d{1,4}\s*(?:页|[-—–])?$/.test(line)
    )
      continue
    const last = lines.at(-1)
    if (
      last &&
      !/[。；？！：:!?]$/.test(last) &&
      (last.length >= 18 || /^第[零一二三四五六七八九十百千万〇\d]+条/.test(last)) &&
      !/^(?:第[零一二三四五六七八九十百千万〇\d]+[章节条款]|[（(][零一二三四五六七八九十百千万〇\d]+[）)]|[零一二三四五六七八九十百千万〇\d]+[.、]|附件|附录)/.test(
        line,
      )
    ) {
      lines[lines.length - 1] += (/[A-Za-z]$/.test(last) && /^[A-Za-z]/.test(line) ? ' ' : '') + line
    } else lines.push(line)
  }
  return lines.join('\n')
}

function prepare(items: Found[], ocr = false): DraftPage {
  const lines = ordered(items)
  const raw = lines.join('\n')
  if (raw.length > 60000) throw Error('单页文字超出限额')
  const warnings = []
  if (items.some((i) => (i.confidence ?? 1) < 0.8)) warnings.push('部分识别结果置信度偏低，请重点核实。')
  if (/[\ufffd\ue000-\uf8ff]/.test(raw)) warnings.push('可能含未识别字形，请逐句校正。')
  return { raw, text: tidy(raw), method: ocr ? 'ocr' : raw ? 'text' : 'manual', edited: false, warnings }
}
export async function extract(pdf: Pdf, n: number, signal: AbortSignal): Promise<DraftPage> {
  try {
    const page = await pdf.getPage(n)
    signal.throwIfAborted()
    const view = page.getViewport({ scale: 1 }),
      items: Found[] = []
    const content = await page.getTextContent()
    if (content.items.length > 60000) throw Error('页面元素过多')
    for (const item of content.items) {
      if (!('str' in item) || !item.str.trim()) continue
      const [x, y] = view.convertToViewportPoint(item.transform[4], item.transform[5])
      items.push({ text: item.str, x, y, width: item.width, height: Math.max(1, item.height) })
    }
    page.cleanup()
    return prepare(items)
  } catch {
    signal.throwIfAborted()
    return {
      raw: '',
      text: '',
      method: 'manual',
      edited: false,
      warnings: ['本页未能提取文字，请对照原件处理。'],
    }
  }
}
export async function scanPage(pdf: Pdf, n: number, signal: AbortSignal) {
  if (!window.regpilotOCR) throw Error('此客户端不支持本机识别')
  const canvas = document.createElement('canvas')
  try {
    await drawPage(pdf, n, canvas, signal, true)
    const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/png'))
    if (!blob || blob.size > 20 * 1024 * 1024) throw Error('本页图像太大，请人工录入')
    signal.throwIfAborted()
    const lines = await window.regpilotOCR.page(new Uint8Array(await blob.arrayBuffer()))
    signal.throwIfAborted()
    return prepare(lines, true)
  } finally {
    canvas.width = 0
    canvas.height = 0
  }
}
