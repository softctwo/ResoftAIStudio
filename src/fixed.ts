export type Pad = 'keep' | 'left' | 'right'
export type Slot = { name: string; width: number; pad: Pad; start?: number; end?: number }
export type Spec = { prefix: string; start: number; width: number; day: number }
export type Codec = 'auto' | 'utf-8' | 'gb18030' | 'utf-16'
export type Layout = {
  fields: Slot[]
  encoding: Codec
  unit: 'bytes' | 'chars'
  total?: number
  head?: Spec
  tail?: Spec
}
export type Totals = {
  padded: number[]
  controls: { line: number; date: string; kind: 'head' | 'tail'; rows: number }[]
  rows: number
}
export type Slice = {
  sha: string
  encoding: string
  line: number
  unit: Layout['unit']
  fields: (Slot & { raw: string; value: string })[]
}
export const pads = { keep: '原样', left: '去左侧空格', right: '去右侧空格' }
export const where = { head: '文件头', tail: '文件尾' }
export const units = { bytes: '字节', chars: '字符' }
export const layout = (s: Layout) => s.fields.map((f) => [f.name, f.width, pads[f.pad]].join('\t')).join('\n')
export function readSlots(value: string) {
  const fields: Slot[] = []
  let width = 0
  const names = new Set<string>()
  let error = ''
  const lines = value.split(/\r\n?|\n/)
  for (let n = 0; n < lines.length; n++) {
    const line = lines[n].trim()
    if (!line) continue
    const parts = line
      .split(line.includes('\t') ? /\t/ : /[,，]/.test(line) ? /[,，]/ : /\s+/)
      .map((v) => v.trim())
    const [name, w, pad = ''] = parts
    if (
      !fields.length &&
      /^(字段名|字段|物理名|物理字段名|name)$/i.test(name) &&
      /^(长度|宽度|width)$/i.test(w)
    )
      continue
    const p = pad.toLowerCase()
    const direction =
      !p || ['原样', '保留', 'keep'].includes(p)
        ? 'keep'
        : ['右', '右侧', '去右侧空格', 'right'].includes(p)
          ? 'right'
          : ['左', '左侧', '去左侧空格', 'left'].includes(p)
            ? 'left'
            : undefined
    const tag = '清单第 ' + (n + 1) + ' 行'
    if (!name || name.length > 128 || parts.length > 3 || parts.length < 2)
      error = tag + '请填写字段名、宽度和可选的空格处理方式。'
    else if (names.has(name.toLowerCase())) error = tag + '字段名重复。'
    else if (!/^[0-9]+$/.test(w) || Number(w) === 0 || Number(w) > 8192)
      error = tag + '宽度必须为 1 至 8192 的整数。'
    else if (!direction) error = tag + '空格处理仅支持原样、左或右。'
    if (error || !direction) break
    names.add(name.toLowerCase())
    fields.push({ name, width: Number(w), pad: direction, start: width + 1, end: width + Number(w) })
    width += Number(w)
    if (fields.length > 512 || width > 65536) {
      error = '每份报文最多 512 列，每行总宽不超过 65,536。'
      break
    }
  }
  if (!error && fields.length < 2) error = '请至少填写两行字段。'
  return { fields, width, error }
}
export const describe = (v: Layout) =>
  '定长 ' +
  (v.total || v.fields.reduce((a, f) => a + f.width, 0)) +
  ' ' +
  units[v.unit] +
  ' · ' +
  (v.encoding === 'auto' ? '自动识别' : v.encoding.toUpperCase())
