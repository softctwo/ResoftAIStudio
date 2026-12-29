/** Mapping 工作簿拆分后的字段汇总回归。只使用合成表。作者：张彦龙 */
import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  encodeFile,
  isStandardBook,
  items,
  mappingCandidates,
  mappingCanonical,
  mappingCombined,
  mappingIntegrity,
} from '../src/mappingBook.ts'

function sheet(name, header, rows) {
  return { name, rows: [header, ...rows] }
}

function sampleBook(overrides = {}) {
  const book = {
    name: '合成映射.xlsx',
    sheets: [
      sheet('目标表目录', ['表ID', '物理表', '中文名'], [['T01', 'LOAN_DTL', '贷款明细']]),
      sheet(
        '目标字段',
        ['表ID', '字段ID', '字段名', '中文名', '类型', '主键', '必填'],
        [
          ['T01', 'F1', 'loan_no', '借据号', 'VARCHAR(32)', 'Y', 'Y'],
          ['T01', 'F2', 'as_of', '数据日期', 'DATE', 'N', 'Y'],
        ],
      ),
      sheet('取数场景', ['场景ID', '表ID', '场景名', '过滤条件'], [['S1', 'T01', '合成场景', '']]),
      sheet(
        '字段映射',
        ['场景ID', '字段ID', '源系统', '源表', '源字段', '规则', '默认值', '字典'],
        [
          ['S1', 'F1', '合成源', 'LOAN_SRC', 'LOAN_NO', '直取', '', ''],
          ['S1', 'F2', '合成源', 'LOAN_SRC', 'DATA_DT', '当期日期', '', ''],
        ],
      ),
      sheet(
        '源字段目录',
        ['源系统', '源表', '源字段', '中文名', '类型'],
        [
          ['合成源', 'LOAN_SRC', 'LOAN_NO', '借据号', 'VARCHAR(32)'],
          ['合成源', 'LOAN_SRC', 'LOAN_REF', '借据', 'VARCHAR(32)'],
          ['合成源', 'LOAN_SRC', 'DATA_DT', '数据日期', 'DATE'],
        ],
      ),
      sheet('码值转换', ['字典ID', '源代码', '目标代码'], []),
      sheet('说明', ['项', '内容'], []),
    ],
  }
  return { ...book, ...overrides, sheets: overrides.sheets || book.sheets }
}

test('standard workbook detection stays tied to the seven-sheet layout', () => {
  const book = sampleBook()
  assert.equal(isStandardBook(book), true)
  assert.equal(isStandardBook({ name: '', sheets: book.sheets.slice(0, 3) }), false)
})

test('canonical rows keep source labels, date defaults and scene filters', () => {
  const book = sampleBook()
  const scene = items(book.sheets[2])[0]
  const rows = mappingCanonical(book, scene, '2026-12-29', 'LOAN_DTL')
  assert.equal(rows.length, 2)
  assert.equal(rows[0].row.targetField, 'loan_no')
  assert.equal(rows[0].row.sourceName, '借据号')
  assert.equal(rows[0].row.defaultValue, '')
  assert.equal(rows[1].row.rule, '当期日期')
  assert.equal(rows[1].row.defaultValue, '20261229')
  assert.equal(rows[1].row.filter, '')
  const filtered = mappingCanonical(
    sampleBook({
      sheets: sampleBook().sheets.map((item, index) =>
        index === 2
          ? sheet('取数场景', ['场景ID', '表ID', '场景名', '过滤条件'], [['S1', 'T01', '合成场景', 'status=1']])
          : item,
      ),
    }),
    { n: 1, v: ['S1', 'T01', '合成场景', 'status=1'] },
    '2026-12-29',
    'LOAN_DTL',
  )
  assert.equal(filtered[0].row.filter, '待核对场景条件')
})

test('integrity reports missing mapping rows and combined rules stay detectable', () => {
  const book = sampleBook()
  const scene = items(book.sheets[2])[0]
  const table = items(book.sheets[0])[0]
  const canonical = mappingCanonical(book, scene, '2026-12-29', 'LOAN_DTL')
  assert.equal(mappingIntegrity(book, canonical, true, scene, table), '')
  const missing = {
    ...book,
    sheets: book.sheets.map((item, index) =>
      index === 3
        ? sheet('字段映射', item.rows[0], [item.rows[1]])
        : item,
    ),
  }
  const partial = mappingCanonical(missing, scene, '2026-12-29', 'LOAN_DTL')
  assert.match(mappingIntegrity(missing, partial, true, scene, table), /尚缺 1 个目标字段/)
  assert.equal(mappingCombined(book, scene, canonical), false)
  const combinedBook = sampleBook({
    sheets: book.sheets.map((item, index) =>
      index === 3
        ? sheet('字段映射', item.rows[0], [
            ['S1', 'F1', '合成源', 'LOAN_SRC', 'LOAN_NO', '组合取值', '', ''],
            item.rows[2],
          ])
        : item,
    ),
  })
  assert.equal(
    mappingCombined(combinedBook, scene, mappingCanonical(combinedBook, scene, '2026-12-29', 'LOAN_DTL')),
    true,
  )
})

test('source candidates prefer the same Chinese name and field token', () => {
  const book = sampleBook()
  const scene = items(book.sheets[2])[0]
  const selected = mappingCanonical(book, scene, '2026-12-29', 'LOAN_DTL')[0]
  const ranked = mappingCandidates(selected, items(book.sheets[4]))
  assert.equal(ranked[0].v[2], 'LOAN_NO')
  assert.equal(ranked[1].v[2], 'LOAN_REF')
  assert.ok(ranked[0].score > ranked[1].score)
})

test('file encoding keeps the original size limit and base64 payload', async () => {
  const oversized = new File([new Uint8Array(16 * 1024 * 1024 + 1)], 'too-big.xlsx')
  await assert.rejects(() => encodeFile(oversized), /文件超过 16 MiB/)
  globalThis.FileReader = class {
    result = ''
    onload = null
    onerror = null
    readAsDataURL(file) {
      file.arrayBuffer().then((buffer) => {
        this.result = 'data:application/octet-stream;base64,' + Buffer.from(buffer).toString('base64')
        this.onload?.()
      }, this.onerror)
    }
  }
  const encoded = await encodeFile(new File([Uint8Array.from([1, 2, 3])], '合成.xlsx'))
  assert.equal(encoded.name, '合成.xlsx')
  assert.equal(encoded.encoded, Buffer.from([1, 2, 3]).toString('base64'))
})
