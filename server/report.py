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
    "部署验证": ("deploy", "ssh", "package"),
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


def _release_at(events, start, end):
    latest = {}
    for row in events:
        day = dt.datetime.fromtimestamp(row["created"], CST).date()
        if start <= day <= end:
            latest[row["id"]] = row
    return latest


def _release_block(latest, blocks, sections, stats):
    if not latest:
        return
    modes = {"ssh": "远程", "drill": "离线演练", "local": "本地沙箱", "package": "取数工程包"}
    rows = []
    signed = 0
    for r in sorted(latest.values(), key=lambda e: e["seq"], reverse=True):
        if r["state"] == "released" and r["mode"] == "ssh":
            signed += 1
        rows.append(
            [
                r["id"][:8].upper(),
                modes[r["mode"]],
                r["version"],
                dt.datetime.fromtimestamp(r["created"], CST).strftime("%m-%d %H:%M"),
                r["label"],
            ]
        )
    stats.update(releaseChanges=len(rows), releaseHealthy=signed)
    blocks.append(
        (
            "p",
            f"发布与演练共 {len(rows)} 项，期内收到远程健康回执 {signed} 项。列示本期最后操作，离线预检、回退和演练不计入远程发布成功。",
        )
    )
    _table_block(
        blocks,
        sections,
        "发布与演练",
        ["记录编号", "类型", "版本", "时间", "最后状态"],
        rows,
        [1500, 1550, 1870, 1800, 2980],
    )


def _with_release_state(tasks, events, end):
    latest = _release_at(events, dt.date.min, end)
    for task in tasks:
        item = latest.get(task["id"])
        if not item or item["mode"] not in ("ssh", "package"):
            yield task
            continue
        status = {
            "checking": "running",
            "deploying": "running",
            "waiting": "waiting",
            "released": "done",
        }.get(item["state"], "failed")
        # Never replace a historic preflight with a later publication or disclose host data.
        if item["mode"] == "package":
            label = "工程包预检通过，尚未切换。" if status == "waiting" else "工程包变更 · " + item["label"]
        else:
            label = "SSH 本地预检通过，尚未连接。" if status == "waiting" else "远程变更 · " + item["label"]
        yield task | dict(status=status, summary=label, filename="", issues=int(status == "failed"))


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
                "generated": bool(task.get("generated")),
            }
        )
    return sorted(selected, key=lambda t: (t["created"], t["id"]), reverse=True)


def _review(task):
    if task["status"] == "failed" and task["kind"] == "ssh":
        return "先核实远端版本和健康回执，确认恢复状态后再安排变更"
    if task["status"] == "failed":
        return "核对失败日志及输入，修复后重新执行"
    if task["status"] == "running":
        return "跟进执行结果并归档"
    if task["kind"] == "ssh" and "预检通过" in task["summary"]:
        return "仅完成本地预检，实际发布需操作人确认"
    if task["kind"] == "package" and "预检通过" in task["summary"]:
        return "仅完成工程包预检，确认后才会切换活动版本"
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
            "package": "核实工程包版本、摘要和回退记录",
        }.get(task["kind"], "复核命中规则并记录复测结果")
    return "确认待办条件与负责人" if task["status"] == "waiting" else ""


_CASE_STEPS = {
    "待处理": "核实范围并确定修复方案",
    "修复中": "提交修复版本、变更说明和自测记录",
    "待复测": "使用相同报告期和样本复测，登记复测结论",
    "已关闭": "归档复测结论",
}
_ACCEPTANCE = {
    "发文与业务分析": "核对原文条号、适用时间、字典定义与受影响字段",
    "ETL 与造数": "核对映射版本、SQL 和造数记录，复跑关键转换",
    "测试与数据比对": "复核报告期、主键、汇总口径和差异复测记录",
    "归因与合规校验": "确认命中规则、处理意见和跨制度勾稽依据",
    "部署验证": "核对环境、版本、发布回执和回退验证记录",
}


def _case_snapshot(items, start, end, cutoff):
    """Include in-period cases and unresolved earlier work; no source evidence rows."""
    selected = []
    for case in items:
        created = dt.datetime.fromtimestamp(case["created"], CST).date()
        if created > end:
            continue
        # New issues carry versioned events. Reconstruct the last state on the
        # requested date instead of treating later closures as already resolved.
        history = case.get("history") or []
        latest = case
        changed = created
        if history:
            events = [e for e in history if dt.datetime.fromtimestamp(e["time"], CST).date() <= end]
            if not events:
                continue
            latest = max(enumerate(events), key=lambda x: (x[1]["time"], x[0]))[1]
            changed = dt.datetime.fromtimestamp(latest["time"], CST).date()
        status = latest["status"]
        if status not in _CASE_STEPS:
            raise ValueError("问题台账含未识别的状态")
        closed = status == "已关闭"
        if closed and changed < start:
            continue
        due = _text(latest.get("due"))
        overdue = not closed and bool(due) and _date(due, "问题截止日期") < cutoff
        selected.append(
            dict(
                id=_text(case.get("id")),
                task=_text(case.get("task")),
                title=_text(latest.get("title")),
                category=_text(latest.get("category")) or "未分类",
                owner=_text(latest.get("owner")) or "待分派",
                priority=_text(latest.get("priority")) or "未分级",
                status=status,
                due=due,
                overdue=overdue,
                carried=created < start,
                closed=closed,
                retest=_text(latest.get("retest")),
                note=_text(latest.get("note")),
                action=_CASE_STEPS[status],
            )
        )
    return sorted(
        selected,
        key=lambda c: (
            c["closed"],
            not c["overdue"],
            {"高": 0, "中": 1, "低": 2}.get(c["priority"], 3),
            c["due"] or "9999",
            c["title"],
        ),
    )


def _phase_stats(tasks):
    phases = []
    for label, kinds in STAGES.items():
        group = [t for t in tasks if t["kind"] in kinds]
        if not group:
            continue
        counts = Counter(t["status"] for t in group)
        phases.append(
            dict(
                label=label,
                total=len(group),
                done=counts["done"],
                waiting=counts["waiting"],
                running=counts["running"],
                failed=counts["failed"],
                alerts=sum(t["issues"] for t in group),
                followUp=sum(bool(_review(t)) for t in group),
                outputs=sum(bool(t["filename"]) for t in group),
            )
        )
    return phases


def _stats(tasks, reviews, cases, counts):
    open_cases = [case for case in cases if not case["closed"]]
    return dict(
        total=len(tasks),
        done=counts["done"],
        running=counts["running"],
        failed=counts["failed"],
        waiting=counts["waiting"],
        followUp=len(reviews),
        alerts=sum(t["issues"] for t in tasks),
        reviewed=sum(t["reviewed"] and t["status"] == "done" for t in tasks),
        completionRate=round(100 * counts["done"] / len(tasks), 1) if tasks else None,
        artifacts=sum(bool(t["filename"]) for t in tasks),
        samples=sum(t["generated"] for t in tasks),
        openCases=len(open_cases),
        highPriority=sum(c["priority"] == "高" for c in open_cases),
        overdue=sum(c["overdue"] for c in open_cases),
        closedCases=len(cases) - len(open_cases),
        pendingRetest=sum(c["status"] == "待复测" for c in open_cases),
        carried=sum(c["carried"] for c in open_cases),
        unscheduled=sum(not c["due"] for c in open_cases),
        stages=_phase_stats(tasks),
    )


def _table_block(blocks, sections, title, columns, rows, widths):
    if not rows:
        return
    text_rows = [[str(value) for value in row] for row in rows]
    sections.append(dict(title=title, columns=columns, rows=text_rows[:100], total=len(rows)))
    blocks.append(("table", (columns, text_rows, widths)))


def _case_block(cases, stats, cutoff, blocks, sections):
    if not cases:
        return
    blocks.append(
        (
            "p",
            f"问题台账有 {stats['openCases']} 项未关闭，其中高优先级 {stats['highPriority']} 项、"
            f"待复测 {stats['pendingRetest']} 项、以前期间转入 {stats['carried']} 项。"
            f"截至 {cutoff} 逾期 {stats['overdue']} 项，未定期限 {stats['unscheduled']} 项。"
            f"本次列示的已关闭问题共 {stats['closedCases']} 项。",
        )
    )
    blocks.append(
        (
            "meta",
            "按问题编号独立列示，不与任务提示数相加。保留期前未结事项，按截止时可用的台账记录还原进展。",
        )
    )
    rows = []
    breakdown = Counter(c["category"] for c in cases)
    blocks.append(("p", "分类统计　" + "　".join(f"{k} {v} 项" for k, v in breakdown.items())))
    if len(cases) > 100:
        blocks.append(("meta", "以下明细与复测安排按优先顺序各列示前 100 项，完整记录见项目问题台账。"))
    for item in cases[:100]:
        title = item["title"]
        if item["task"]:
            title += f" · 任务 {item['task']}"
        if item["retest"]:
            title += f" · 复测 {item['retest']}"
        deadline = item["due"] or "待排期"
        if item["overdue"]:
            deadline += " · 已逾期"
        note = item["note"] or "暂无说明"
        if len(note) > 160:
            note = note[:160] + "…（详见问题台账）"
        rows.append([title, f"{item['priority']} · {item['status']}", item["owner"], deadline, note])
    _table_block(
        blocks,
        sections,
        "问题台账",
        ["问题与关联任务", "优先级与状态", "责任人", "截止日期", "进展或结论"],
        rows,
        [2500, 1500, 1050, 1500, 3150],
    )


def _next_steps(reviews, cases):
    actions = []
    for c in cases:
        if c["closed"]:
            continue
        actions.append(
            dict(
                kind="case",
                id=c["id"],
                title=c["title"],
                owner=c["owner"],
                due=c["due"],
                priority=c["priority"],
                status=c["status"],
                action=c["action"],
                task=c["task"],
            )
        )
    for t, advice in reviews:
        actions.append(
            dict(
                kind="task",
                id=t["id"],
                title=t["title"],
                owner="",
                due="",
                priority="",
                status=STATUS[t["status"]],
                action=advice,
                task=t["id"],
            )
        )
    return actions


def _trace_block(records, start, end, blocks, sections, stats):
    now = dt.datetime.now(CST).date()
    cutoff = min(end, now)
    latest = {}
    changed = set()
    for r in records:
        day = dt.datetime.fromtimestamp(r["created"], CST).date()
        if day > cutoff:
            continue
        latest[r["id"]] = r
        if day >= start:
            changed.add(r["id"])
    if not latest:
        return
    counts = {}
    for key, r in latest.items():
        c = counts.setdefault(r["source"], Counter())
        status = "待重验" if cutoff == now and r["stale"] else r["state"]
        c["total"] += 1
        c["changed"] += key in changed
        c[status] += 1
        c["late"] += bool(r["due"] and r["due"] < cutoff.isoformat() and status not in ("已验收", "不适用"))
    stats["requirements"] = len(latest)
    stats["acceptedRequirements"] = sum(c["已验收"] for c in counts.values())
    blocks.append(
        (
            "p",
            f"监管要求追踪截至 {cutoff}，已识别 {len(latest)} 个发文片段，本期新增或更新 {len(changed)} 个。"
            "不适用单独列示。历史区间按当时的评审记录统计，当前区间另核查引用是否有效。",
        )
    )
    _table_block(
        blocks,
        sections,
        "监管要求追踪",
        ["发文", "总数", "本期变动", "待研判", "实施中", "待验收", "通过", "不适用", "待重验", "逾期"],
        [
            [
                f"V{v}",
                c["total"],
                c["changed"],
                c["待研判"],
                c["实施中"] + c["已退回"],
                c["待验收"],
                c["已验收"],
                c["不适用"],
                c["待重验"],
                c["late"],
            ]
            for v, c in sorted(counts.items(), reverse=True)
        ],
        [900, 800, 1250, 1050, 1050, 1050, 800, 1050, 1050, 820],
    )


def _dictionary_block(records, start, end, blocks, sections, stats):
    scope = [
        item for item in records if start <= dt.datetime.fromtimestamp(item["created"], CST).date() <= end
    ]
    if not scope:
        return
    stats["dictionaryVersions"] = len(scope)
    stats["dictionaryRisks"] = sum(r["high"] for r in scope)
    blocks.append(
        (
            "p",
            f"本期归档客户字典 {len(scope)} 版，记录高风险变化 {stats['dictionaryRisks']} 项。按每次归档与前一版的差异计数，初版全部计为新增，风险提示需由项目组核实。",
        )
    )
    rows = [
        [
            dt.datetime.fromtimestamp(r["created"], CST).strftime("%m-%d"),
            r["system"],
            f"V{r['version']}",
            r["tables"],
            r["fields"],
            r["added"],
            r["modified"],
            r["removed"],
            r["high"],
        ]
        for r in scope
    ]
    _table_block(
        blocks,
        sections,
        "客户字典归档与变更",
        ["归档", "来源系统", "版本", "表", "字段", "新增", "变更", "移除", "高风险"],
        rows,
        [960, 2200, 850, 820, 1120, 920, 920, 920, 1000],
    )


def _diagnosis_block(records, start, end, blocks, sections, stats):
    def day(value):
        return dt.datetime.fromtimestamp(value, CST).date()

    last = {}
    for r in records:
        if day(r["created"]) <= end:
            last[r["record"]] = r
    rows = []
    for r in sorted(last.values(), key=lambda x: x["created"], reverse=True):
        stale = r["changed"] and day(r["changed"]) <= end
        if not stale and r["stage"] == "已复核" and day(r["created"]) < start:
            continue
        rows.append(
            [
                r["record"][:8].upper(),
                r["version"],
                r["theme"],
                r["layer"],
                r["total"],
                "待更新" if stale else r["stage"],
            ]
        )
    if not rows:
        return
    stats.update(diagnoses=len(rows), diagnosesReviewed=sum(r[-1] == "已复核" for r in rows))
    blocks.append(
        (
            "p",
            "复盘只汇总排查方向和处置进度。来源问题变化后需重新复核，同一问题可参与不同复盘，关联数不可相加。",
        )
    )
    _table_block(
        blocks,
        sections,
        "问题归因与防复发",
        ["编号", "版本", "信号", "根因环节", "关联问题", "复盘状态"],
        rows,
        [1600, 850, 2250, 2150, 1450, 1500],
    )


def _matrix_block(records, start, end, blocks, sections, stats):
    latest = {}
    runs = 0
    for r in sorted(records, key=lambda x: x["revision"], reverse=True):
        if start <= dt.datetime.fromtimestamp(r["completed"], CST).date() <= end:
            latest.setdefault(r["family"], r)
            runs += 1
    if not latest:
        return
    stats.update(crossPlans=len(latest), crossRuns=runs)
    rows = [
        [
            ("合成演练 · " if r["demo"] else "") + _text(r["title"]) + " · R" + str(r["revision"]),
            r["rules"],
            r["records"],
            r["groupsCount"],
            r["checks"],
            r["hits"],
            r["blockers"],
            "初检" if not r["priorRows"] else "完整" if r["covered"] else "缺组",
        ]
        for r in latest.values()
    ]
    blocks.append(
        (
            "p",
            f"本期完成 {runs} 轮跨表勾稽。每个计划展示本期最后一次完成的检查。覆盖仅针对分组，逐笔情况请回查明细。",
        )
    )
    _table_block(
        blocks,
        sections,
        "跨制度勾稽",
        ["计划与轮次", "规则", "明细", "维度组", "核对", "异常", "阻断", "复测覆盖"],
        rows,
        [2600, 750, 1150, 1050, 1200, 1050, 900, 1200],
    )


def _quality_block(records, start, end, blocks, sections, stats):
    latest = {}
    runs = 0
    for r in sorted(records, key=lambda item: item["revision"], reverse=True):
        if start <= dt.datetime.fromtimestamp(r["completed"], CST).date() <= end:
            latest.setdefault(r["family"], r)
            runs += 1
    if not latest:
        return
    stats.update(qualityPlans=len(latest), qualityRuns=runs)
    scoped = [r for r in latest.values() if r.get("perimeter")]
    if scoped:
        production = [r for r in scoped if not r["demo"]]
        stats["population"] = dict(
            plans=len(production),
            sample=len(scoped) - len(production),
            total=sum(r["fileRows"] for r in production),
            included=sum(r["records"] for r in production),
            outside=sum(r["excluded"] for r in production),
        )
    blocks.append(
        (
            "p",
            f"单表测试与复测共执行 {runs} 轮。每个计划仅列本期最后一次完成的结果，异常项按命中的规则和记录计数。",
        )
    )
    rows = []
    for r in sorted(latest.values(), key=lambda item: item["completed"], reverse=True):
        coverage = (
            "未完整覆盖"
            if r["unchecked"]
            else "初测"
            if not r["priorRows"]
            else "覆盖完整"
            if r["covered"]
            else "覆盖不足"
        )
        rows.append(
            [
                ("合成演练 · " if r["demo"] and not r["title"].startswith("合成演练 · ") else "")
                + _text(r["title"])
                + f" · R{r['revision']} · {r['family'][:8].upper()}",
                r["rules"],
                r["records"],
                r["affected"],
                r["hits"],
                r["blockers"],
                coverage,
            ]
        )
    _table_block(
        blocks,
        sections,
        "单表测试与复测",
        ["计划与轮次", "规则", "记录", "异常行", "异常项", "阻断项", "覆盖"],
        rows,
        [3050, 700, 1180, 1100, 1100, 1100, 1470],
    )
    if scoped:
        blocks.append(
            (
                "p",
                "下表按本期各计划最后一轮列出送测范围。范围外记录没有执行质量规则，同一材料用于多个计划时按计划分别计数。",
            )
        )
        _table_block(
            blocks,
            sections,
            "送测范围核对",
            ["计划与轮次", "核对方式", "逐行报告日", "原材料", "参检", "范围外"],
            [
                [
                    ("合成演练 · " if r["demo"] else "")
                    + _text(r["title"])
                    + f" · R{r['revision']} · {r['family'][:8].upper()}",
                    "整份核对" if r["perimeter"] == "strict" else "按范围取数",
                    r["checkedDay"] or "未核对",
                    r["fileRows"],
                    r["records"],
                    r["excluded"],
                ]
                for r in scoped
            ],
            [2960, 1300, 1520, 1360, 1280, 1280],
        )


def _batch_block(records, start, end, blocks, sections, stats):
    def day(timestamp):
        return dt.datetime.fromtimestamp(timestamp, CST).date()

    latest = {}
    versions = 0
    for b in sorted(records, key=lambda r: r["revision"], reverse=True):
        tested = start <= day(b["completed"]) <= end
        signed = b["signed"] and start <= day(b["signed"]) <= end
        if tested:
            versions += 1
        if tested or signed:
            latest.setdefault(b["family"], b)
    if not latest:
        return
    signed = sum(bool(r["signed"] and day(r["signed"]) <= end) for r in latest.values())
    gap_count = sum(bool(r.get("conditionGaps")) for r in latest.values())
    stats.update(
        batchCount=len(latest), batchVersions=versions, batchSigned=signed, batchConditionGaps=gap_count
    )
    blocks.append(
        (
            "p",
            f"交付批次 {len(latest)} 个，本期完成 {versions} 次核对，期末已有 {signed} 个批次签收。每批仅列本期完成核对或签收的最新版本。",
        )
    )
    if gap_count:
        blocks.append(
            (
                "p",
                f"有 {gap_count} 个批次的条件覆盖需要复核或保留人工依据，已按最新版本去重。触发值待核与历史未重验可能重叠，请结合逐笔底稿。",
            )
        )
    rows = []
    for b in sorted(latest.values(), key=lambda r: r["completed"], reverse=True):
        decision = b["decision"] if b["signed"] and day(b["signed"]) <= end else "待复核"
        rows.append(
            [
                ("演练 · " if b["demo"] else "")
                + _text(b["name"])
                + f" · V{b['revision']} · {b['family'][:8].upper()}",
                b["date"],
                b["total"],
                b["diff"],
                b["groups"],
                f"{b['cleared'] or 0} / {b['added'] or 0} / {b['recurring'] or 0}",
                decision
                + (
                    f" · 条件待核 {b['conditionGaps']}"
                    if b.get("conditionGaps") and decision == "待复核"
                    else ""
                ),
            ]
        )
    _table_block(
        blocks,
        sections,
        "交付批次进度",
        ["批次与版本", "报送日", "核对项", "差异", "异常组", "消除 / 新增 / 复发", "复核"],
        rows,
        [2550, 1300, 950, 850, 900, 1800, 1350],
    )
    blocks.append(
        ("meta", "消除指相较上次复测未再检出的差异，移除记录单列复核。分组与明细可能重叠，不能直接加总。")
    )


def _product_block(products, start, end, blocks, sections, stats):
    def day(value):
        return dt.datetime.fromtimestamp(value, CST).date()

    rows = []
    decisions = Counter()
    for product in products:
        links = [(when, issue) for when, issue in product["links"] if day(when) <= end]
        versions = [v for v in product["versions"] if day(v["updated"]) <= end]
        if not links or not versions:
            continue
        value = versions[-1]
        changes = [
            e for e in product["events"] if day(e["created"]) <= end and e["version"] <= value["version"]
        ]
        cycle = sum(e["state"] == "待验收" for e in changes)
        stage = value["status"]
        replies = [r for r in product["feedback"] if day(r["created"]) <= end and r["cycle"] == cycle]
        if stage == "已验收" and max([day(t) for t, _ in links] + [day(value["updated"])]) < start:
            continue
        latest = changes[-1] if changes else {}
        response = "—"
        if stage in ("待验收", "已验收"):
            response = replies[-1]["state"] if replies else ("待回访" if stage == "待验收" else "未反馈")
        decisions[response] += 1
        rows.append(
            [
                "REQ-" + product["id"][:8].upper() + " · " + _text(value["title"]),
                sum(int(flag) for _, flag in links),
                stage,
                latest.get("owner") or "待分派",
                value["release"] or "待定",
                latest.get("due") or "—",
                response,
            ]
        )
    if not rows:
        return
    stats.update(
        productRequests=len(rows), productPending=decisions["待回访"], productFailed=decisions["未通过"]
    )
    blocks.append(
        (
            "p",
            f"涉及产品需求 {len(rows)} 项，当前轮次本项目待回访 {decisions['待回访']} 项，回访未通过 {decisions['未通过']} 项。",
        )
    )
    _table_block(
        blocks,
        sections,
        "产品需求与本项目回访",
        ["需求与编号", "问题数", "研发阶段", "负责组", "版本", "计划完成", "本项目回访"],
        sorted(rows, key=lambda r: (r[-1] not in ("待回访", "未通过"), r[5], r[0])),
        [2850, 730, 1110, 1250, 1050, 1470, 1240],
    )
    blocks.append(
        (
            "meta",
            "按报告期末还原本项目已关联的需求，含前期未验收项。研发阶段与本项目问题关闭状态分别管理，排期以产品组确认为准。",
        )
    )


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
    changes = context.get("releaseEvents", [])
    release_events = _release_at(changes, start, end)
    tasks = _filter(_with_release_state(context["tasks"], changes, end), start, end)
    counts = Counter(t["status"] for t in tasks)
    reviews = [(t, followup) for t in tasks if (followup := _review(t))]
    period = f"{fields['start'] or '项目开始'} 至 {end}"
    cutoff = min(end, dt.datetime.now(CST).date())
    cases = _case_snapshot(context.get("cases", []), start, end, cutoff)
    stats = _stats(tasks, reviews, cases, counts)
    total_issues = stats["alerts"]
    actions = _next_steps(reviews, cases[:100])
    sections = []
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
        blocks.append(
            (
                "p",
                f"任务完成率 {stats['completionRate']:.1f}%，有复核记录 {stats['reviewed']} 项。"
                f"已生成主成果 {stats['artifacts']} 份，附带造数明细 {stats['samples']} 份。",
            )
        )
        phases = [
            [
                g["label"],
                g["total"],
                g["done"],
                g["running"],
                g["waiting"],
                g["failed"],
                g["alerts"],
                g["followUp"],
            ]
            for g in stats["stages"]
        ]
        _table_block(
            blocks,
            sections,
            "阶段进展",
            ["工作阶段", "总数", "完成", "执行中", "待处理", "失败", "提示", "需跟进"],
            phases,
            [2750, 900, 900, 1050, 1050, 900, 1000, 1150],
        )
        if weekly:
            span = (end - start).days + 1
            if start.toordinal() > span:
                prior_start = start - dt.timedelta(days=span)
                prior_end = start - dt.timedelta(days=1)
                previous = _filter(
                    _with_release_state(context["tasks"], changes, prior_end), prior_start, prior_end
                )
                if previous:
                    prior_done = sum(t["status"] == "done" for t in previous)
                    blocks.append(
                        (
                            "meta",
                            f"上一等长区间（{prior_start} 至 {prior_end}）创建 {len(previous)} 项，"
                            f"当前完成 {prior_done} 项。本期新建任务数变化 {len(tasks) - len(previous):+d} 项。"
                            "两期均按生成报告时的任务状态汇总。",
                        )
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
            status = "待确认" if t["kind"] in ("ssh", "package") else "待复核"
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
        if t["generated"]:
            evidence += "　附造数明细"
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
    elif not context.get("batches") and not context.get("quality"):
        blocks.append(("p", "暂无可列示的成果文件。"))
    _release_block(release_events, blocks, sections, stats)
    _quality_block(
        [r for r in context.get("quality", []) if r.get("kind") != "cross"],
        start,
        end,
        blocks,
        sections,
        stats,
    )
    _matrix_block(
        [r for r in context.get("quality", []) if r.get("kind") == "cross"],
        start,
        end,
        blocks,
        sections,
        stats,
    )
    _batch_block(context.get("batches", []), start, end, blocks, sections, stats)
    _dictionary_block(context.get("dictionaries", []), start, end, blocks, sections, stats)
    _trace_block(context.get("requirements", []), start, end, blocks, sections, stats)
    from . import progress_report

    progress_report.append(context.get("activity", {}), start, end, blocks, sections, stats)
    blocks.extend(
        [
            ("section", "三、风险与跟进建议"),
            (
                "p",
                f"需跟进 {len(reviews)} 项任务。累计记录 {total_issues} 条问题提示，含已复核记录，跨任务未去重。修复状态需另行确认。",
            ),
        ]
    )
    _case_block(cases, stats, cutoff, blocks, sections)
    _diagnosis_block(context.get("diagnoses", []), start, end, blocks, sections, stats)
    _product_block(context.get("products", []), start, end, blocks, sections, stats)
    if not cases and "cases" in context:
        blocks.append(("meta", "本期未检索到关联台账事项。任务提示仍需分别复核。"))
    if reviews:
        _table_block(
            blocks,
            sections,
            "任务跟进",
            ["任务与编号", "状态", "提示", "建议动作"],
            [
                [f"{t['title']} · {t['id']}", STATUS[t["status"]], t["issues"], action]
                for t, action in reviews
            ],
            [3700, 1150, 750, 4100],
        )
    blocks.append(("section", "四、下周计划" if weekly else "四、交接与验收"))
    notes = [_text(line) for line in fields["notes"].splitlines() if _text(line)]
    if any(not c["closed"] for c in cases):
        _table_block(
            blocks,
            sections,
            "未结事项安排",
            ["责任人", "事项", "截止日期", "建议下一步"],
            [
                [a["owner"], a["title"], a["due"] or "待排期", a["action"]]
                for a in actions
                if a["kind"] == "case"
            ],
            [1350, 3100, 1450, 3800],
        )
    if weekly and reviews:
        failed = stats["failed"]
        waiting = stats["waiting"]
        if failed:
            blocks.append(("item", f"优先排查 {failed} 项未完成或失败任务，核实现场状态并记录处理依据。"))
        if waiting:
            blocks.append(("item", f"安排 {waiting} 项待处理任务的复核或确认，逐项记录结论。"))
        for label, count in Counter(action for _, action in reviews).most_common(3):
            blocks.append(("item", f"{label}（涉及 {count} 项任务）。"))
    if notes:
        blocks.append(("meta", "编制人补充"))
        blocks.extend(("item", line) for line in notes)
    elif weekly and not actions:
        blocks.append(("p", "请项目负责人补充下周任务、责任人和计划完成日期。"))
    if not weekly:
        evidence = {stage["label"]: stage for stage in stats["stages"]}
        scope = []
        for stage, check in _ACCEPTANCE.items():
            group = evidence.get(stage)
            if not group:
                state = "本期无记录，请确认范围"
            else:
                state = f"{group['outputs']} 份成果，{group['followUp']} 项需跟进"
            scope.append([stage, state, check, "待签认"])
        _table_block(
            blocks,
            sections,
            "验收清单",
            ["交接范围", "记录情况", "核对依据", "验收意见"],
            scope,
            [2150, 2360, 3970, 1220],
        )
        blocks.append(("p", "交接人 __________　接收人 __________　验收意见 __________　日期 __________"))
    return {
        "summary": f"{TITLES[kind]}已生成。{summary}"
        + (f"台账未关闭 {stats['openCases']} 项，逾期 {stats['overdue']} 项。" if cases else ""),
        "metrics": [{"label": label, "value": str(value)} for label, value in metrics],
        "columns": columns,
        "rows": rows,
        "content": _markdown(blocks),
        "filename": f"{kind}-{end.isoformat()}.md",
        "docxBase64": _docx(blocks, f"{project}　·　{TITLES[kind]}"),
        "sections": sections,
        "reportStats": stats,
        "followUps": actions,
        "steps": [
            f"筛选 {period} 的项目记录",
            f"汇总 {len(tasks)} 项实施任务，追溯 {len(cases)} 项台账记录",
            "生成 Markdown 和 Word 文档",
        ],
        "issues": 0,
    }
