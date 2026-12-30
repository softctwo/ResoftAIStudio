export type PageMethod = 'text' | 'manual' | 'ocr'
export type NoticeMark = {
  task: string
  number: number
  total: number
  line: number
  method: PageMethod
  edited: boolean
  sha: string
  name: string
}
export type NoticeSource = {
  name: string
  total: number
  sha: string
  textSha: string
  confirmed: true
  pages: Array<{
    number: number
    lines: number
    method: PageMethod
    edited: boolean
    sha: string
    start?: number
  }>
}
export type ApplyNotice = (text: string, source: NoticeSource) => void
export type Proof = { mark: NoticeMark; text: string }
export type NoticeCover = {
  sha: string
  name: string
  total: number
  covered: number[]
  remaining: number[]
  slices: Array<{
    task: string
    pages: number[]
    skipped: number[]
    actor: string
    created: number
  }>
}
export type ReadProps = { file: File; close: () => void; project?: string } & (
  | { proof: Proof; apply?: never }
  | { apply: ApplyNotice; proof?: never }
)
export const methodTitle = { text: '文字层', manual: '人工录入', ocr: '本机识别' }
export const isPdf = (f: File) => /\.pdf$/i.test(f.name) || f.type === 'application/pdf'
export const textLength = (s: string) => Array.from(s).length
export const clean = (s: string) =>
  s
    .replace(/\r\n?/g, '\n')
    .replace(/[\u2028\u2029]/g, '\n')
    .replace(/[\x00-\x09\x0b-\x1f\x7f-\x9f\ufffe\uffff]/g, ' ')
    .trim()
export function parsePages(input: string, total: number) {
  const result = new Set<number>()
  if (input.length > 1500) throw Error('选页内容过长，请使用页码范围')
  for (const part of input.trim().split(/[,，、]/)) {
    const match = part.trim().match(/^(\d{1,4})(?:\s*[-—–~至]\s*(\d{1,4}))?$/)
    if (!match) throw Error('用逗号分隔页码或范围，例如 1-4,6')
    const from = Number(match[1]),
      to = Number(match[2] || from)
    if (from < 1 || from > to || to > total) throw Error('页码须在 1 至 ' + total + ' 之间，按从小到大填范围')
    for (let n = from; n <= to; n++) result.add(n)
    if (result.size > 200) throw Error('每批最多选择 200 页，请分段导入')
  }
  return [...result].sort((a, b) => a - b)
}
export function pageSummary(numbers: number[]) {
  const blocks: string[] = []
  for (let i = 0; i < numbers.length; i++) {
    const start = numbers[i]
    while (numbers[i + 1] === numbers[i] + 1) i++
    blocks.push(numbers[i] === start ? String(start) : start + '-' + numbers[i])
  }
  return blocks.join(', ')
}
export async function digest(data: string | ArrayBuffer) {
  if (!globalThis.crypto?.subtle) throw Error('文件核验需要安全连接，请使用桌面端、localhost 或 HTTPS')
  return Array.from(
    new Uint8Array(
      await crypto.subtle.digest('SHA-256', typeof data === 'string' ? new TextEncoder().encode(data) : data),
    ),
    (b) => b.toString(16).padStart(2, '0'),
  ).join('')
}
export type DraftPage = { raw: string; text: string; method: PageMethod; edited: boolean; warnings: string[] }
export async function verifyPages(
  name: string,
  sha: string,
  total: number,
  pages: number[],
  drafts: Record<number, DraftPage>,
) {
  const parts = pages.map((n) => clean(drafts[n].text))
  const text = parts.join('\n')
  const source: NoticeSource = {
    name,
    total,
    sha,
    textSha: await digest(text),
    confirmed: true,
    pages: await Promise.all(
      pages.map(async (number, i) => {
        const { method, edited } = drafts[number]
        return { number, method, edited, lines: parts[i].split('\n').length, sha: await digest(parts[i]) }
      }),
    ),
  }
  return { text, source }
}
