"""Generate Markdown and DOCX from project task metadata, without private row data."""

import base64
import datetime as dt
import io
import re
import sys
import zipfile
from collections import Counter
from xml.sax.saxutils import escape

CST = dt.timezone(dt.timedelta(hours=8))
CJK_FONT = "Heiti SC" if sys.platform == "darwin" else "Microsoft YaHei"
STATUS = {"done": "已完成", "running": "执行中", "waiting": "待处理", "failed": "失败"}
STAGES = {
    "发文与业务分析": ("policy", "metadata"),
    "ETL 与造数": ("etl",),
    "测试与数据比对": ("test", "compare", "detail"),
    "归因与合规校验": ("cause", "compliance", "cross"),
    "部署验证": ("deploy", "ssh"),
}
TITLES = {"weekly": "监管报送项目周报", "delivery": "监管报送项目实施交付文档"}


def templates():
    today = dt.datetime.now(CST).date()
    monday = today - dt.timedelta(days=today.weekday())
    result = {}
    for name in TITLES:
        weekly = name == "weekly"
        result[name] = [
            {
                "key": "start",
                "label": "开始日期",
                "value": monday.isoformat() if weekly else "",
                "help": "YYYY-MM-DD，按北京时间筛选任务创建日期。"
                + ("" if weekly else "留空则包含项目早期任务。"),
            },
            {
                "key": "end",
                "label": "结束日期",
                "value": (monday + dt.timedelta(days=6) if weekly else today).isoformat(),
                "help": "YYYY-MM-DD，含结束日全天。",
            },
            {
                "key": "owner",
                "label": "编制人",
                "value": "",
                "help": "可选，填写负责人姓名或实施团队名称。",
            },
            {
                "key": "notes",
                "label": "下周计划" if weekly else "交接说明",
                "value": "",
                "help": "可选，按行补充计划及协作事项。"
                if weekly
                else "可选，填写交接对象、验收范围或待确认事项。",
            },
        ]
    return result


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
    keep = "<w:keepNext/>" if style in {"title", "section", "header"} else ""
    if style == "item":
        text = "•  " + text
    return (
        f'<w:p><w:pPr>{keep}<w:spacing w:before="{before}" w:after="{after}" w:line="300" w:lineRule="auto"/>'
        f'</w:pPr><w:r><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="{CJK_FONT}"/>'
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


def _docx(blocks):
    body = "".join(
        _word_table(*value) if style == "table" else _paragraph(style, value) for style, value in blocks
    )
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
            f'<Override PartName="/word/footer.xml" ContentType="{mime}.footer+xml"/></Types>'
        ),
        "_rels/.rels": (
            f'<Relationships xmlns="{package}/relationships">'
            f'<Relationship Id="main" Type="{relations}/officeDocument" Target="word/document.xml"/></Relationships>'
        ),
        "word/_rels/document.xml.rels": (
            f'<Relationships xmlns="{package}/relationships">'
            f'<Relationship Id="footer" Type="{relations}/footer" Target="footer.xml"/></Relationships>'
        ),
        "word/footer.xml": (
            f'<w:ftr xmlns:w="{namespace}"><w:p><w:pPr><w:jc w:val="right"/></w:pPr>'
            '<w:fldSimple w:instr="PAGE"><w:r><w:t>1</w:t></w:r></w:fldSimple></w:p></w:ftr>'
        ),
        "word/document.xml": (
            f'<w:document xmlns:w="{namespace}" xmlns:r="{relations}"><w:body>{body}'
            '<w:sectPr><w:footerReference w:type="default" r:id="footer"/><w:pgSz w:w="11906" w:h="16838"/>'
            '<w:pgMar w:top="1150" w:right="1100" w:bottom="1150" w:left="1100" '
            'w:header="540" w:footer="540" w:gutter="0"/></w:sectPr></w:body></w:document>'
        ),
    }
    binary = io.BytesIO()
    with zipfile.ZipFile(binary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, xml in files.items():
            archive.writestr(name, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + xml)
    return base64.b64encode(binary.getvalue()).decode("ascii")


def _filter(tasks, start, end):
    selected = []
    for task in tasks:
        if task["kind"] in TITLES:
            continue
        created = dt.datetime.fromtimestamp(task["created"], CST)
        if not start <= created.date() <= end:
            continue
        if task["status"] not in STATUS:
            raise ValueError("项目中包含无法识别的任务状态，请核对任务记录")
        selected.append(
            {
                "id": _text(task["id"]),
                "created": created,
                "kind": task["kind"],
                "title": _text(task["title"]),
                "agent": _text(task["agent"]),
                "status": task["status"],
                "reviewed": bool(task.get("reviewed")) and task["kind"] != "ssh",
                "issues": int(task.get("issues") or 0),
                "summary": _text(task.get("summary")),
                "filename": _text(task.get("filename")),
            }
        )
    return sorted(selected, key=lambda t: (t["created"], t["id"]), reverse=True)


def _review(task):
    if task["status"] == "failed":
        return "核对失败日志及输入，修复后重新执行"
    if task["status"] == "running":
        return "跟进执行结果并归档"
    if task["kind"] == "ssh" and "预检通过" in task["summary"]:
        return "仅完成本地预检，实际发布需操作人确认"
    if task["status"] == "done" and task["reviewed"]:
        return ""
    if task["issues"]:
        return {
            "policy": "对照原文复核影响范围",
            "metadata": "补全数据字典及映射依据",
            "etl": "复核转换逻辑并重新造数验证",
            "compare": "核实历史基期、币种及汇总维度",
            "detail": "按主键追溯明细差异",
            "cause": "验证归因假设，修正源数据或转换逻辑",
            "compliance": "提交业务负责人复核命中规则",
            "cross": "对齐两套制度的报告日和汇总范围",
            "deploy": "核实本地版本与应用文件",
            "ssh": "核实目标授权及制品状态，暂缓远程变更",
        }.get(task["kind"], "复核命中规则并记录复测结果")
    return "确认待办条件与负责人" if task["status"] == "waiting" else ""


def run(kind, payload, context):
    if kind not in TITLES:
        raise ValueError("未知文档类型")
    fields = {f["key"]: f["value"] for f in templates()[kind]}
    for key in fields:
        value = payload.get(key, fields[key])
        if not isinstance(value, str):
            raise ValueError("日期、编制人及补充说明须为文本")
        fields[key] = value.strip()
    weekly = kind == "weekly"
    start = _date(fields["start"], "开始日期") if weekly or fields["start"] else dt.date.min
    end = _date(fields["end"], "结束日期")
    if start > end:
        raise ValueError("开始日期不能晚于结束日期")
    owner = _text(fields["owner"]) or "待填写"
    if len(owner) > 80 or len(fields["notes"]) > 4000:
        raise ValueError("编制人最多 80 字，补充说明最多 4000 字")
    project = _text(context["project"])
    tasks = _filter(context["tasks"], start, end)
    counts = Counter(t["status"] for t in tasks)
    reviews = [(t, followup) for t in tasks if (followup := _review(t))]
    period = f"{fields['start'] or '项目开始'} 至 {end}"
    total_issues = sum(t["issues"] for t in tasks)
    summary = (
        f"共纳入 {len(tasks)} 项任务，已完成 {counts['done']} 项，执行中 {counts['running']} 项，"
        f"待处理 {counts['waiting']} 项，失败 {counts['failed']} 项。"
    )
    metrics = [("纳入任务", len(tasks)), ("已完成", counts["done"]), ("需跟进", len(reviews))]
    blocks = [
        ("title", TITLES[kind]),
        ("p", project),
        ("meta", f"统计区间　{period}　　 编制人　{owner}"),
        ("section", "一、本周进展" if weekly else "一、实施范围与进展"),
        ("p", summary),
        (
            "meta",
            "按北京时间和任务创建日期统计，不含文档生成任务。任务完成仅代表执行结束，验收结论由项目人员确认。",
        ),
    ]
    if context.get("project_id") == "huadong":
        blocks.append(("meta", "演示项目含合成样例，交付前请核对入选记录的数据来源。"))
    if tasks:
        phases = []
        for label, kinds in STAGES.items():
            group = [t for t in tasks if t["kind"] in kinds]
            if group:
                phases.append(
                    [
                        label,
                        str(len(group)),
                        str(sum(t["status"] == "done" for t in group)),
                        str(sum(bool(_review(t)) for t in group)),
                    ]
                )
        if phases:
            blocks.append(
                ("table", (["工作阶段", "任务数", "已完成", "需跟进"], phases, [4000, 1900, 1900, 1900]))
            )
    else:
        blocks.append(("p", "本期未找到实施任务记录，请核对项目和统计区间。"))
    blocks.append(("section", "二、执行记录与成果" if weekly else "二、交付物与执行记录"))
    columns = ["创建时间", "实施任务", "智能体", "状态", "问题数", "输出文件"]
    rows, ledger = [], []
    for t in tasks:
        status = STATUS[t["status"]]
        if t["reviewed"] and t["status"] == "done":
            status = "已复核"
        elif t["status"] == "waiting":
            status = "待确认" if t["kind"] == "ssh" else "待复核"
        filename = t["filename"] or "—"
        rows.append(
            [
                t["created"].strftime("%Y-%m-%d %H:%M"),
                t["title"],
                t["agent"],
                status,
                str(t["issues"]),
                filename,
            ]
        )
        evidence = t["summary"] or "暂无执行摘要"
        if t["filename"]:
            evidence += "　文件 " + t["filename"]
        ledger.append(
            [
                str(t["created"].date()),
                f"{t['title']} · {t['agent']} · {t['id']}",
                f"{status} / {t['issues']}",
                evidence,
            ]
        )
    if ledger:
        blocks.append(
            (
                "table",
                (
                    ["日期", "任务、智能体与编号", "状态 / 提示", "摘要及文件"],
                    ledger,
                    [1650, 2900, 1400, 3750],
                ),
            )
        )
    else:
        blocks.append(("p", "暂无可列示的成果文件。"))
    blocks.extend(
        [
            ("section", "三、风险与跟进建议"),
            (
                "p",
                f"需跟进 {len(reviews)} 项任务。累计记录 {total_issues} 条问题提示，含已复核记录，跨任务未去重。修复状态需另行确认。",
            ),
        ]
    )
    for task, action in reviews:
        blocks.append(("item", f"{task['title']}（{task['id']}）　{action}。"))
    blocks.append(("section", "四、下周计划" if weekly else "四、交接与验收"))
    notes = [_text(line) for line in fields["notes"].splitlines() if _text(line)]
    if notes:
        blocks.extend(("item", line) for line in notes)
    elif weekly:
        blocks.append(
            (
                "p",
                "建议优先安排第三节所列任务，逐项确认责任人和复测时间。"
                if reviews
                else "请项目负责人补充下周任务、责任人和计划完成日期。",
            )
        )
    else:
        blocks.append(("p", "交接说明待补充。请逐项核对文件、适用版本、测试证据和遗留问题。"))
    if not weekly:
        blocks.append(("p", "交接人 __________　接收人 __________　验收意见 __________　日期 __________"))
    return {
        "summary": f"{TITLES[kind]}已生成。{summary}",
        "metrics": [{"label": label, "value": str(value)} for label, value in metrics],
        "columns": columns,
        "rows": rows,
        "content": _markdown(blocks),
        "filename": f"{kind}-{end.isoformat()}.md",
        "docxBase64": _docx(blocks),
        "steps": [
            f"筛选 {period} 的项目记录",
            f"汇总 {len(tasks)} 项实施任务",
            "生成 Markdown 和 Word 文档",
        ],
        "issues": 0,
    }
