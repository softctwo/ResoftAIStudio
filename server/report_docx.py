"""周报与交付文档的文本清洗、Markdown 和 Word 封装。

作者：张彦龙
"""

import base64
import datetime as dt
import io
import re
import sys
import zipfile
from xml.sax.saxutils import escape

CST = dt.timezone(dt.timedelta(hours=8))
CJK_FONT = "Heiti SC" if sys.platform == "darwin" else "Microsoft YaHei"
STATUS = {"done": "已完成", "running": "执行中", "waiting": "待处理", "failed": "失败"}
STAGES = {
    "发文与业务分析": ("policy", "metadata"),
    "ETL 与造数": ("etl",),
    "测试与数据比对": ("test", "compare", "detail"),
    "归因与合规校验": ("cause", "compliance", "cross"),
    "部署验证": ("deploy", "ssh", "package"),
}
TITLES = {"weekly": "监管报送项目周报", "delivery": "监管报送项目实施交付文档"}


def _date(value, label):
    try:
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            return dt.date.fromisoformat(value)
    except ValueError:
        pass
    raise ValueError(f"{label}应为有效的 YYYY-MM-DD 日期")


def _text(value):
    """Collapse whitespace and strip characters prohibited in XML 1.0."""
    clean = re.sub(r"[\x00-\x08\x0b-\x1f\ud800-\udfff\ufffe\uffff]", " ", str(value or ""))
    return " ".join(clean.split())


def _md(value):
    return re.sub(r"([\\|`*_\[\]#!~])", r"\\\1", escape(value))


def _markdown(blocks):
    def row(items):
        return "| " + " | ".join(_md(x) for x in items) + " |"

    chunks = []
    for style, value in blocks:
        if style == "table":
            header, records, _ = value
            chunks.append("\n".join([row(header), row(["---"] * len(header)), *map(row, records)]))
        else:
            prefix = {"title": "# ", "section": "## ", "item": "- "}.get(style, "")
            chunks.append(prefix + _md(value))
    return "\n\n".join(chunks) + "\n"


def _paragraph(style, text):
    # Font sizes are half-points, spacing is in twips.
    with_next = style.startswith("keep-")
    style = style.removeprefix("keep-")
    size, color, before, after = {
        "title": (36, "112D4E", 0, 140),
        "section": (27, "164883", 220, 100),
        "meta": (19, "536A84", 0, 95),
        "p": (21, "263C56", 0, 110),
        "item": (21, "263C56", 0, 70),
        "header": (19, "FFFFFF", 40, 40),
        "cell": (19, "263C56", 42, 42),
    }[style]
    bold = "<w:b/>" if style in {"title", "section", "header"} else ""
    keep = "<w:keepNext/>" if with_next or style in {"title", "section", "header"} else ""
    outline = '<w:outlineLvl w:val="0"/>' if style == "section" else ""
    if style == "item":
        text = "•  " + text
    return (
        f'<w:p><w:pPr>{keep}<w:spacing w:before="{before}" w:after="{after}" w:line="300" w:lineRule="auto"/>'
        f'{outline}</w:pPr><w:r><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="{CJK_FONT}"/>'
        f'{bold}<w:color w:val="{color}"/><w:sz w:val="{size}"/><w:lang w:eastAsia="zh-CN"/></w:rPr>'
        f'<w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'
    )


def _word_table(header, records, widths):
    table = [
        '<w:tbl><w:tblPr><w:tblW w:w="9700" w:type="dxa"/><w:tblLayout w:type="fixed"/>',
        '<w:tblCellMar><w:left w:w="100" w:type="dxa"/><w:right w:w="100" w:type="dxa"/></w:tblCellMar>',
        "</w:tblPr><w:tblGrid>",
        *(f'<w:gridCol w:w="{w}"/>' for w in widths),
        "</w:tblGrid>",
    ]
    for index, row in enumerate([header, *records]):
        fill = "214B78" if not index else ("F0F5FA" if index % 2 else "FAFCFE")
        repeat = "<w:tblHeader/>" if not index else ""
        table.append(f"<w:tr><w:trPr><w:cantSplit/>{repeat}</w:trPr>")
        for text, width in zip(row, widths):
            table.extend(
                [
                    f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/><w:shd w:val="clear" w:fill="{fill}"/></w:tcPr>',
                    _paragraph("cell" if index else "header", text),
                    "</w:tc>",
                ]
            )
        table.append("</w:tr>")
    return "".join(table) + "</w:tbl>"


def _docx(blocks, running_title):
    body = "".join(
        _word_table(*value) if style == "table" else _paragraph(style, value) for style, value in blocks
    )
    return base64.b64encode(word_package(body, running_title)).decode("ascii")


def word_package(body, running_title, *, header=None, footer=None):
    """Package fixed Word XML parts. All free text must be escaped before rendering."""
    namespace = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    relations = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    package = "http://schemas.openxmlformats.org/package/2006"
    mime = "application/vnd.openxmlformats-officedocument.wordprocessingml"
    files = {
        "[Content_Types].xml": (
            f'<Types xmlns="{package}/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/word/document.xml" ContentType="{mime}.document.main+xml"/>'
            f'<Override PartName="/word/header.xml" ContentType="{mime}.header+xml"/>'
            f'<Override PartName="/word/footer.xml" ContentType="{mime}.footer+xml"/></Types>'
        ),
        "_rels/.rels": (
            f'<Relationships xmlns="{package}/relationships">'
            f'<Relationship Id="main" Type="{relations}/officeDocument" Target="word/document.xml"/></Relationships>'
        ),
        "word/_rels/document.xml.rels": (
            f'<Relationships xmlns="{package}/relationships">'
            f'<Relationship Id="header" Type="{relations}/header" Target="header.xml"/>'
            f'<Relationship Id="footer" Type="{relations}/footer" Target="footer.xml"/></Relationships>'
        ),
        "word/header.xml": (
            f'<w:hdr xmlns:w="{namespace}"><w:p><w:pPr><w:pBdr>'
            '<w:bottom w:val="single" w:sz="8" w:space="5" w:color="6BA5CB"/></w:pBdr>'
            '</w:pPr><w:r><w:rPr><w:color w:val="3B668F"/><w:sz w:val="17"/></w:rPr>'
            f"<w:t>{escape(running_title)}</w:t></w:r></w:p></w:hdr>"
        ),
        "word/footer.xml": (
            f'<w:ftr xmlns:w="{namespace}"><w:p><w:pPr><w:jc w:val="right"/></w:pPr>'
            '<w:r><w:rPr><w:color w:val="536A84"/><w:sz w:val="17"/></w:rPr><w:t>第 </w:t></w:r>'
            '<w:fldSimple w:instr="PAGE"><w:r><w:t>1</w:t></w:r></w:fldSimple>'
            '<w:r><w:t xml:space="preserve"> 页 / 共 </w:t></w:r>'
            '<w:fldSimple w:instr="NUMPAGES"><w:r><w:t>1</w:t></w:r></w:fldSimple>'
            "<w:r><w:t> 页</w:t></w:r></w:p></w:ftr>"
        ),
        "word/document.xml": (
            f'<w:document xmlns:w="{namespace}" xmlns:r="{relations}"><w:body>{body}'
            '<w:sectPr><w:headerReference w:type="default" r:id="header"/>'
            '<w:footerReference w:type="default" r:id="footer"/><w:pgSz w:w="11906" w:h="16838"/>'
            '<w:pgMar w:top="1150" w:right="1100" w:bottom="1150" w:left="1100" '
            'w:header="540" w:footer="540" w:gutter="0"/></w:sectPr></w:body></w:document>'
        ),
    }
    if header:
        files["word/header.xml"] = f'<w:hdr xmlns:w="{namespace}">{header}</w:hdr>'
    if footer:
        files["word/footer.xml"] = f'<w:ftr xmlns:w="{namespace}">{footer}</w:ftr>'
    binary = io.BytesIO()
    with zipfile.ZipFile(binary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, xml in files.items():
            archive.writestr(
                zipfile.ZipInfo(name),
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + xml,
                compress_type=zipfile.ZIP_DEFLATED,
            )
    return binary.getvalue()


def _table_block(blocks, sections, title, columns, rows, widths):
    if not rows:
        return
    text_rows = [[str(value) for value in row] for row in rows]
    sections.append(dict(title=title, columns=columns, rows=text_rows[:100], total=len(rows)))
    blocks.append(("table", (columns, text_rows, widths)))
