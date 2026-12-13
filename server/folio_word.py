"""A4 Word documents using only text, tables and page fields; never copy XML from templates."""

from xml.sax.saxutils import escape
import re
from . import report, folio_plan as plan

THEMES = {
    "blue": ("173C68", "1165AA", "EDF4FB", "CEDDEC", "334761"),
    "teal": ("125254", "06776B", "EBF6F3", "C5E3DD", "254B49"),
    "ink": ("161A20", "383838", "F4F4F4", "C7C7C7", "1D2129"),
}


def run(value, size=21, color="283849", bold=False):
    label = escape(re.sub(r"[\x00-\x1f\ud800-\udfff\ufffe\uffff]", " ", str(value)))
    return (
        f'<w:r><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="{report.CJK_FONT}"/>'
        + ("<w:b/>" if bold else "")
        + f'<w:color w:val="{color}"/><w:sz w:val="{size}"/><w:lang w:eastAsia="zh-CN"/></w:rPr>'
        f'<w:t xml:space="preserve">{label}</w:t></w:r>'
    )


def paragraph(inner, *, before=0, after=100, line=327, keep=False, heading=False, extra="", center=False):
    return (
        "<w:p><w:pPr>"
        + ("<w:keepNext/>" if keep or heading else "")
        + "<w:widowControl/>"
        + extra
        + f'<w:spacing w:before="{before}" w:after="{after}" w:line="{line}" w:lineRule="auto"/>'
        + ('<w:jc w:val="center"/>' if center else "")
        + ('<w:outlineLvl w:val="0"/>' if heading else "")
        + "</w:pPr>"
        + inner
        + "</w:p>"
    )


def grid(section, theme):
    main, accent, tint, rule, ink = theme
    widths = [n * 97 for n in section["widths"]]
    edges = "".join(
        f'<w:{key} w:val="single" w:sz="4" w:color="{rule}"/>' for key in ("bottom", "insideH", "insideV")
    )
    out = [
        '<w:tbl><w:tblPr><w:tblW w:w="9700" w:type="dxa"/>',
        "<w:tblBorders>" + edges + '</w:tblBorders><w:tblLayout w:type="fixed"/>',
        '<w:tblCellMar><w:top w:w="66" w:type="dxa"/><w:left w:w="96" w:type="dxa"/><w:bottom w:w="56" w:type="dxa"/><w:right w:w="96" w:type="dxa"/></w:tblCellMar>',
        "</w:tblPr><w:tblGrid>",
        *(f'<w:gridCol w:w="{n}"/>' for n in widths),
        "</w:tblGrid>",
    ]
    for i, row in enumerate([section["labels"], *section["rows"]]):
        out.append("<w:tr><w:trPr><w:cantSplit/>" + ("<w:tblHeader/>" if not i else "") + "</w:trPr>")
        color = "FFFFFF" if not i else ink
        fill = main if not i else tint if i % 2 == 0 else "FFFFFF"
        for v, width in zip(row, widths, strict=True):
            out.append(
                f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/><w:shd w:val="clear" w:fill="{fill}"/><w:vAlign w:val="center"/></w:tcPr>'
            )
            out.append(
                paragraph(
                    run(v, 18, color, i == 0), after=0, line=278, keep=i == 0, extra='<w:wordWrap w:val="0"/>'
                )
            )
            out.append("</w:tc>")
        out.append("</w:tr>")
    out.append("</w:tbl>")
    return "".join(out)


def line(color, edge="bottom"):
    return f'<w:pBdr><w:{edge} w:val="single" w:sz="8" w:space="5" w:color="{color}"/></w:pBdr>'


def page_field(field):
    return f'<w:fldSimple w:instr="{field}">' + run(1, 18) + "</w:fldSimple>"


def render(doc, ref, *, draft=False):
    theme = THEMES[doc["style"]]
    main, accent, tint, rule, ink = theme
    head = doc["header"]
    subtitle = doc["subtitle"]
    marker = "待审草稿 · 仅限内部" if draft else "交接记录"
    lead = marker + "　/　" + ref[:20]
    header = paragraph(
        run(head[:34] + ("…" if len(head) > 34 else ""), 18, main, True)
        + "<w:r><w:tab/></w:r>"
        + run(marker + "　" + doc["no"], 17, ink),
        after=0,
        line=260,
        extra=line(accent) + '<w:tabs><w:tab w:val="right" w:pos="9650"/></w:tabs>',
    )
    footer = paragraph(
        run(lead, 16, ink)
        + "<w:r><w:tab/></w:r>"
        + run("第", 17, ink)
        + page_field("PAGE")
        + run("页　/　共", 17, ink)
        + page_field("NUMPAGES")
        + run("页", 17, ink),
        after=0,
        extra=line(rule, "top") + '<w:tabs><w:tab w:val="right" w:pos="9650"/></w:tabs>',
    )
    body = [
        *([paragraph(run(head, 19, accent, True), keep=True, after=60)] if len(head) > 34 else []),
        paragraph(run(doc["title"], 39, main, True), keep=True, after=72, line=283),
        paragraph(run(subtitle, 19, ink), keep=True, after=128, extra=line(rule)),
    ]
    for n, s in enumerate(doc["sections"], 1):
        body.append(
            paragraph(
                run(f"{n:02}　", 22, accent, True) + run(s["heading"], 25, main, True),
                before=113,
                after=52,
                heading=True,
            )
        )
        if s.get("note"):
            parts = s["note"].splitlines()
            for i, piece in enumerate(parts):
                if piece.strip():
                    body.append(
                        paragraph(
                            run(piece, 21, ink),
                            keep=bool(s.get("rows"))
                            and i == len(parts) - 1
                            or i < len(parts) - 1
                            and len(parts) <= 3,
                            after=65,
                            line=291,
                        )
                    )
        if s.get("rows"):
            body.append(grid(s, theme))
    body.extend(
        [
            paragraph(
                run("交接确认", 23, main, True), before=178, after=65, keep=True, extra=line(rule, "top")
            ),
            paragraph(
                run("请核对本册的适用范围与例外。签收记录由双方另行确认。", 19, ink), keep=True, after=120
            ),
            paragraph(
                run("交接人　____________　　　接收人　____________　　　日期　____________", 20, ink),
                after=0,
            ),
        ]
    )
    return report.word_package("".join(body), head, header=header, footer=footer)


def attach(archive, docs, digest):
    for v in docs:
        no, topic, *_ = plan.SPECS[v["code"]]
        archive.data(f"交付文档/{no}_{topic}.docx", render(v, digest))
