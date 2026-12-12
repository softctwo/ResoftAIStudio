/** Small, synthetic text-layer PDF. No client documents or remote font dependencies. */
function notice(pages) {
  const items = []
  const hex = (value) => Buffer.from(value, 'utf16le').swap16().toString('hex')
  const ref = (n) => n + ' 0 R'
  const ids = pages.map((_, i) => 5 + i * 2)
  items.push('<< /Type /Catalog /Pages 2 0 R >>')
  items.push('<< /Type /Pages /Kids [' + ids.map(ref).join(' ') + '] /Count ' + pages.length + ' >>')
  items.push(
    '<< /Type /Font /Subtype /Type0 /BaseFont /STSong-Light /Encoding /UniGB-UCS2-H /DescendantFonts [4 0 R] >>',
  )
  items.push(
    '<< /Type /Font /Subtype /CIDFontType0 /BaseFont /STSong-Light /CIDSystemInfo << /Registry (Adobe) /Ordering (GB1) /Supplement 4 >> >>',
  )
  for (const [i, lines] of pages.entries()) {
    const body =
      lines === null
        ? '0.85 g 30 40 300 350 re f\n'
        : lines
            .map(
              ([text, sz, left, y]) =>
                'BT /F1 ' + sz + ' Tf ' + left + ' ' + y + ' Td <' + hex(text) + '> Tj ET\n',
            )
            .join('')
    items.push(
      '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents ' +
        ref(ids[i] + 1) +
        ' >>',
    )
    items.push('<< /Length ' + body.length + ' >>\nstream\n' + body + 'endstream')
  }
  let text = '%PDF-1.5\n'
  const offsets = items.map((s, i) => {
    const pos = text.length
    text += i + 1 + ' 0 obj\n' + s + '\nendobj\n'
    return String(pos).padStart(10, '0') + ' 00000 n \n'
  })
  const start = text.length
  text +=
    'xref\n0 ' +
    (items.length + 1) +
    '\n0000000000 65535 f \n' +
    offsets.join('') +
    'trailer\n<< /Size ' +
    (items.length + 1) +
    ' /Root 1 0 R >>\nstartxref\n' +
    start +
    '\n%%EOF\n'
  return Buffer.from(text, 'ascii')
}
const pages = [
  [
    ['信贷报送口径说明', 20, 211, 739],
    ['内部演练材料', 11, 261, 701],
    ['第一条　各机构应按月核对贷款明细。', 14, 82, 628],
    ['第二条　贷款余额以人民币元为单位，', 14, 82, 574],
    ['保留两位小数。', 14, 60, 548],
    ['第三条　合同号与借据号的组合不得重复。', 14, 82, 494],
    ['1', 11, 290, 41],
  ],
  [
    ['附录　核验条件', 19, 219, 739],
    ['第四条　机构代码不能为空。', 14, 82, 661],
    ['第五条　币种应与报表汇总使用的币种保持一致。', 14, 82, 612],
    ['2', 11, 290, 41],
  ],
  null,
]
module.exports = { notice, pages }
