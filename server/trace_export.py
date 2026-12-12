"""Internal workbook, with a durable source index and separate decision and evidence sheets."""

from __future__ import annotations
from datetime import datetime
import io
import re
import time

from . import requirements, mapping_excel
from .handover import Download
from .etl_runtime import safe_cell
from .report import CST


def stamp(value):
    return datetime.fromtimestamp(value, CST).strftime("%Y-%m-%d %H:%M:%S")


def clean(value):
    return safe_cell(
        re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", " ", str(value if value is not None else ""))
    )


def export(db, project, key, proof):
    doc = requirements.by_asset(db, project, key)
    data = requirements.matrix(db, project, key, proof, True)
    name = db.execute("SELECT name FROM projects WHERE id=?", (project,)).fetchone()[0]
    stat = data["summary"]
    info = [
        ["追踪范围", "内容"],
        ["项目", name],
        ["用途", "项目组内部实施核对。含发文、客户取数关系和复核意见，外发前请另行审查。"],
        ["原文", doc["title"]],
        ["发文归档", f"V{doc['version']} · {doc['id']}"],
        ["文档摘要 SHA-256", doc["digest"]],
        ["导出时间（北京时间）", stamp(time.time())],
        [
            "总计",
            f"片段 {stat['total']}，已验收 {stat['accepted']}，不适用 {stat['excluded']}，待重验 {stat['stale']}，逾期 {stat['late']}",
        ],
        ["范围说明", "以识别的原文片段为单位。片段数量包含标题和说明。已验收代表项目内人工复核结论。"],
        ["验收说明", "原始签收保留在评审记录中。引用失效时当前状态显示待重验。请核实测试覆盖和数据范围。"],
        ["最近工作簿版本", f"V{proof.version}" if proof.version else "尚未归档"],
    ]
    matrix = [
        [
            "编号",
            "原文行",
            "条号",
            "要求标题",
            "状态",
            "优先级",
            "责任人",
            "计划日期",
            "逾期",
            "类型",
            "实施动作",
            "验收标准",
            "完成说明或不适用依据",
            "外部凭证编号",
            "字段数",
            "证据数",
            "未满足条件",
            "要求版本",
            "最后经办人",
            "最后更新",
            "记录标识",
        ]
    ]
    original = [
        [
            "编号",
            "原文行",
            "条号",
            "原文片段",
            "识别主题",
            "约束",
            "日期线索",
            "建议验证",
            "PDF 原页",
            "页内行",
            "采集方式",
            "人工修改",
            "原文件名",
            "原件 SHA-256（客户端登记）",
        ]
    ]
    mapping = [
        [
            "编号",
            "工作簿",
            "场景编号",
            "场景",
            "字段映射行",
            "目标字段",
            "中文名",
            "源系统",
            "取值源字段",
            "加工逻辑",
            "状态",
            "取数定义摘要",
        ]
    ]
    evidence = [
        ["编号", "引用类别", "任务或问题标题", "引用时间或更新时间", "当前提示", "记录标识", "合成或造数"]
    ]
    history = [["编号", "版本", "时间", "操作", "经办人", "处理后状态", "意见"]]
    for item in data["items"]:
        r = item["details"]
        c = item["clause"]
        pdf = c.get("pdf") or {}
        k = item["number"]
        matrix.append(
            [
                k,
                item["line"],
                item["article"],
                item["title"],
                item["state"],
                item["priority"],
                item["owner"],
                item["due"],
                "是" if item["late"] else "否",
                item["category"],
                r["action"],
                r["criteria"],
                r["conclusion"],
                r["proof"],
                item["fieldCount"],
                item["evidenceCount"],
                "\n".join(item["problems"]),
                item["version"],
                item["actor"],
                stamp(item["updated"]),
                item["id"],
            ]
        )
        # Preserve rare long source paragraphs without truncating a cell.
        for i in range(0, len(item["text"]), 30000):
            original.append(
                [
                    k,
                    item["line"],
                    item["article"],
                    item["text"][i : i + 30000],
                    "、".join(c["topics"]),
                    "、".join(c["constraints"]),
                    "、".join(d["text"] + " · " + d["role"] for d in c["dates"]) if i == 0 else "",
                    "\n".join(c.get("tests", [])),
                    pdf.get("number", ""),
                    pdf.get("line", ""),
                    {"text": "文字层", "ocr": "本机识别", "manual": "人工录入"}.get(pdf.get("method"), ""),
                    ("是" if pdf.get("edited") else "否") if pdf else "",
                    pdf.get("name", ""),
                    pdf.get("sha", ""),
                ]
            )
        for row in r["fields"]:
            mapping.append(
                [
                    k,
                    f"V{row['version']}",
                    row["scene"],
                    row["name"],
                    row["row"],
                    row["target"],
                    row["label"],
                    row["system"],
                    row["source"],
                    row["rule"],
                    "需核实" if row.get("stale") else "已引用",
                    row["signature"],
                ]
            )
        for ref in r["evidence"]:
            evidence.append(
                [
                    k,
                    ref["detail"],
                    ref["title"],
                    stamp(ref["time"]),
                    "\n".join(ref["issues"]) or "—",
                    ref["id"],
                    "是" if ref["sample"] else "否",
                ]
            )
        for event in reversed(requirements._history(db, item["id"])):
            history.append(
                [
                    k,
                    event["version"],
                    stamp(event["created"]),
                    event["verb"],
                    event["actor"],
                    event["state"],
                    event["note"],
                ]
            )
    sheets = []
    for title, rows, widths in [
        ("使用说明", info, [26, 90]),
        ("要求追踪矩阵", matrix, [11, 11, 12, 46, 12, 11, 14, 16, 9, 16, 46, 46, 48, 24, 9, 9, 44]),
        ("原文定位", original, [11, 11, 12, 74, 22, 18, 34, 42, 12, 10, 15, 12, 38, 70]),
        ("取数影响", mapping, [11, 10, 14, 24, 14, 32, 22, 18, 30, 24]),
        ("验证依据", evidence, [11, 27, 46, 24, 39, 36]),
        ("评审记录", history, [11, 10, 24, 18, 15, 15, 64]),
    ]:
        for index, start in enumerate(range(1, max(2, len(rows)), 24000), 1):
            page = [rows[0], *rows[start : start + 24000]]
            sheets.append(
                dict(
                    name=title + ("" if index == 1 else str(index)),
                    headerRow=1,
                    freeze="B2",
                    widths=widths,
                    rows=[[clean(v) for v in row] for row in page],
                )
            )
    raw = mapping_excel.write_workbook(sheets)
    return Download(
        io.BytesIO(raw),
        len(raw),
        f"requirements-v{doc['version']}-{key[:8]}.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
