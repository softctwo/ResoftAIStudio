/** Mapping 工作簿的类型、导入编码和字段汇总。作者：张彦龙 */

export type Sheet = {
  name: string
  rows: string[][]
  headerRow?: number
  merges?: string[]
  hidden?: boolean
}
export type Book = { name: string; sheets: Sheet[] }
export type Row = { n: number; v: string[] }
export type CanonicalField = {
  m: Row
  f: Row | undefined
  t: string[]
  v: string[]
  row: {
    sheet: string
    rowNo: number
    targetTable: string
    targetField: string
    targetName: string
    targetType: string
    key: string
    required: string
    sourceTable: string
    sourceField: string
    sourceName: string
    sourceType: string
    rule: string
    defaultValue: string
    dictionary: string
    codes: Record<string, string>
    relatedTable: string
    relatedField: string
    joinKey: string
    relatedKey: string
    remark: string
    filter: string
  }
}

export const operations = [
  '直取',
  '去空格',
  '转大写',
  '转小写',
  '日期转换',
  '当期日期',
  '分转元',
  '常量',
  '字典转换',
  '优先级',
  '置空',
  '组合取值',
]
export const items = (sheet?: Sheet): Row[] => sheet?.rows.slice(1).map((v, i) => ({ n: i + 1, v })) || []
export const blank = (n: number) => Array<string>(n).fill('')
export const defaultBook: Book = { name: '', sheets: [] }
export const getError = (e: unknown) => (e as Error).message

export async function encodeFile(file: File) {
  if (file.size > 16 * 1024 * 1024) throw Error('文件超过 16 MiB')
  const encoded = await new Promise<string>((ok, fail) => {
    const r = new FileReader()
    r.onload = () => ok(String(r.result).split(',')[1])
    r.onerror = () => fail(Error('文件读取失败'))
    r.readAsDataURL(file)
  })
  return { encoded, name: file.name }
}

export function isStandardBook(book: Book) {
  const [tables, , scenes, mappings] = book.sheets
  return (
    book.sheets.length >= 7 &&
    tables?.name === '目标表目录' &&
    scenes?.name === '取数场景' &&
    mappings?.name === '字段映射'
  )
}

export function mappingCanonical(
  book: Book,
  scene: Row | undefined,
  date: string,
  tablename: string,
  standard = isStandardBook(book),
): CanonicalField[] {
  if (!standard || !scene) return []
  const [, targets, , mappings, sources, codes] = book.sheets
  const src = items(sources)
  const fields = new Map(
    items(targets)
      .filter((r) => r.v[0] === scene.v[1])
      .map((r) => [r.v[1], r]),
  )
  const sourceMap = new Map(src.map((r) => [r.v.slice(0, 3).join('\0').toLowerCase(), r.v]))
  return items(mappings)
    .filter((r) => r.v[0] === scene.v[0])
    .map((m) => {
      const v = m.v
      const f = fields.get(v[1])
      const t = f?.v || blank(9)
      const s = sourceMap.get(v.slice(2, 5).join('\0').toLowerCase())
      const dict = v[7] ? items(codes).filter((r) => r.v[0] === v[7]) : []
      const row = {
        sheet: '字段映射',
        rowNo: m.n + 1,
        targetTable: tablename,
        targetField: t[2],
        targetName: t[3],
        targetType: t[4],
        key: t[5],
        required: t[6],
        sourceTable: v[3],
        sourceField: v[4],
        sourceName: s?.[3] || '',
        sourceType: s?.[4] || '',
        rule: v[5],
        defaultValue: !v[6] && /当期|数据日期/.test(v[5]) ? date.replaceAll('-', '') : v[6],
        dictionary: v[7],
        codes: Object.fromEntries(dict.map((r) => [r.v[1], r.v[2]])),
        relatedTable: v[8],
        relatedField: v[9],
        joinKey: v[10],
        relatedKey: v[11],
        remark: v[12],
        filter: scene.v[3] ? '待核对场景条件' : '',
      }
      return { m, f, t, v, row }
    })
}

export function mappingCombined(book: Book, scene: Row | undefined, canonical: CanonicalField[]) {
  return (
    !!scene &&
    (canonical.some((c) => c.v[5]?.trim() === '组合取值') ||
      book.sheets.some(
        (s) =>
          ['取数来源', '字段组成'].includes(s.name) &&
          s.rows.slice(1).some((v) => v[0]?.trim() === scene.v[0]?.trim()),
      ))
  )
}

export function mappingCandidates(selected: CanonicalField | undefined, src: Row[]) {
  if (!selected) return []
  const norm = (x: string) => x.toUpperCase().replaceAll('_', '')
  return src
    .map(({ v }) => ({
      v,
      score:
        (v[3] && v[3] === selected.t[3] ? 5 : 0) +
        (v[2] && norm(v[2]) === norm(selected.t[2]) ? 4 : 0) +
        (v[3] && selected.t[3].includes(v[3]) ? 1 : 0),
    }))
    .filter((x) => x.score)
    .sort((a, b) => b.score - a.score)
    .slice(0, 6)
}

export function mappingIntegrity(
  book: Book,
  canonical: CanonicalField[],
  standard: boolean,
  scene: Row | undefined,
  table: Row | undefined,
) {
  if (!standard) return ''
  const [, targets] = book.sheets
  const keys = [new Set(), new Set(), new Set(), new Set(), new Set(), new Set()]
  const cols = [1, 2, 1, 2, 3, 2]
  for (let i = 0; i < 6; i++)
    for (const { n, v } of items(book.sheets[i])) {
      if (!v.some(Boolean)) continue
      const id = i === 1 ? v[1] : v.slice(0, cols[i]).join('\0')
      if (!id || keys[i].has(id)) return book.sheets[i].name + ' 第 ' + (n + 1) + ' 行的标识为空或重复'
      keys[i].add(id)
    }
  if (!scene) return '请新增目标表并配置首个取数场景'
  if (!table) return '场景所引用的表ID不存在'
  const ids = new Set(canonical.map((c) => c.v[1]))
  const missed = items(targets).filter((f) => f.v[0] === scene.v[1] && !ids.has(f.v[1]))
  if (missed.length) return '此场景尚缺 ' + missed.length + ' 个目标字段的映射行，请补齐字段ID'
  if (canonical.some((c) => !c.f)) return '存在未关联的字段ID，请核对目标字段表'
  return ''
}
