"""Internal comparison register with full text and decision provenance."""

from __future__ import annotations
import io
import time
from . import mapping_excel
from .handover import Download
from .trace_export import clean, stamp
from .notice_pages import METHODS


def export(board):
    a, b = board["baseline"], board["current"]
    info = [
        ["发文比对 · 内部底稿", "说明"],
        ["生成时间", stamp(time.time())],
        ["比对版次", board["version"]],
        ["核对快照", board["token"]],
        ["范围", "归档先后不代表法律效力。仅单侧出现可能源于选页不同、文本提取或配对差异。"],
        [
            "使用边界",
            "配对和变更线索供复核，不自动继承旧版验收或认定废止。口径、时点和测试范围由项目组确认。",
        ],
    ]
    for label, doc in (("对照版", a), ("当前版", b)):
        info.extend(
            [
                [label, f"V{doc['version']} · {doc['title']}"],
                [label + "归档", stamp(doc["created"])],
                [label + "原文摘要", doc["digest"]],
                [label + "原始任务", doc["task"]],
            ]
        )
    matrix = [
        [
            "组号",
            "对照版片段",
            "当前版片段",
            "差异",
            "配对依据",
            "相似度参考",
            "优先核对",
            "线索",
            "字段数",
            "证据数",
            "进度",
            "责任人",
            "关联工单",
            "备注",
            "分组标识",
        ]
    ]
    source = [
        [
            "组号",
            "版本",
            "片段",
            "条号",
            "正文行",
            "PDF 页码",
            "页内行",
            "来源",
            "原件摘要",
            "分段",
            "归档正文",
            "原要求进度",
            "责任人",
        ]
    ]
    clues = [["组号", "线索", "对照版提示词", "当前版提示词", "建议核对项"]]
    fields = [
        [
            "组号",
            "版本",
            "片段",
            "工作簿版本",
            "场景",
            "映射行",
            "目标字段",
            "中文名",
            "源系统",
            "来源",
            "逻辑",
            "关联状态",
        ]
    ]
    evidence = [["组号", "版本", "片段", "依据", "说明", "引用标识", "待核实项"]]
    events = [
        [
            "比对版次",
            "时间",
            "经办人",
            "操作",
            "对照版片段",
            "当前版片段",
            "依据",
            "工单",
            "分组标识",
            "配对依据",
            "要求版本",
            "依据摘要",
        ]
    ]
    rows = board["rows"]

    def numbers(group, side):
        return "、".join(rows[i]["number"] for i in group[side])

    for index, r in enumerate(board["items"], 1):
        no = f"D{index:03}"
        decision = r["decision"] or {}
        ticket = decision.get("ticket", {})
        matrix.append(
            [
                no,
                numbers(r, "before"),
                numbers(r, "after"),
                r["kind"],
                r["method"],
                str(r["score"]) + "%" if r["score"] else "",
                "是" if r["important"] else "",
                "、".join(s["label"] for s in r["signals"]),
                r["fields"],
                r["evidence"],
                r["status"],
                ticket.get("owner", ""),
                ticket.get("id", ""),
                decision.get("note", ""),
                r["key"],
            ]
        )
        for f in r["candidates"]:
            fields.append(
                [
                    no,
                    "建议",
                    "",
                    f["version"],
                    f["scene"],
                    f["row"],
                    f["target"],
                    f["label"],
                    "",
                    f["source"],
                    f["rule"],
                    "候选 · " + f["why"] + "：" + f["term"],
                ]
            )
        for s in r["signals"]:
            clues.append(
                [no, s["label"], "、".join(s["before"])[:12000], "、".join(s["after"])[:12000], s["hint"]]
            )
        for doc, side in ((a, "before"), (b, "after")):
            for key in r[side]:
                row = rows[key]
                label = [no, f"V{doc['version']}", row["number"]]
                pdf = row["pdf"] or {}
                for start in range(0, len(row["text"]), 14000):
                    source.append(
                        label
                        + [
                            row["article"],
                            row["line"],
                            pdf.get("number", ""),
                            pdf.get("line", ""),
                            METHODS.get(pdf.get("method"), "")
                            + (" · 有人工修订" if pdf.get("edited") else ""),
                            pdf.get("sha", ""),
                            start // 14000 + 1,
                            row["text"][start : start + 14000],
                            row["state"],
                            row["owner"],
                        ]
                    )
                for f in row["fields"]:
                    fields.append(
                        label
                        + [
                            f["version"],
                            f["scene"],
                            f["row"],
                            f["target"],
                            f["label"],
                            f["system"],
                            f["source"],
                            f["rule"],
                            "需重核" if f["stale"] else "已登记",
                        ]
                    )
                for e in row["evidence"]:
                    evidence.append(
                        label + [e["title"], e["detail"], e["id"], "、".join(e["issues"])[:12000]]
                    )
    for event in reversed(board["history"]):
        events.append(
            [
                event["version"],
                stamp(event["created"]),
                event["actor"],
                event["action"],
                numbers(event["refs"], "before"),
                numbers(event["refs"], "after"),
                event["note"],
                event.get("ticket", {}).get("id", ""),
                event["item"],
                event["refs"].get("method", ""),
                "、".join(
                    rows[k]["number"] + " V" + str(i) for k, i in event["refs"].get("versions", {}).items()
                ),
                event["signature"],
            ]
        )
    sheets = []
    for title, table, widths in (
        ("范围", info, [24, 88]),
        ("差异清单", matrix, [10, 20, 20, 15, 17, 15, 15, 38, 12, 12, 15, 16, 36, 52, 32]),
        ("原文定位", source, [11, 9, 12, 16, 11, 12, 11, 20, 64, 10, 78, 17, 16]),
        ("复核线索", clues, [12, 19, 40, 40, 68]),
        ("取数影响", fields, [10, 9, 12, 14, 17, 10, 38, 24, 18, 38, 38, 13]),
        ("验证依据", evidence, [10, 9, 12, 42, 36, 40, 56]),
        ("研判记录", events, [12, 23, 16, 18, 22, 22, 55, 36, 32, 18, 36, 64]),
    ):
        for i, start in enumerate(range(1, max(2, len(table)), 24000), 1):
            sheets.append(
                dict(
                    name=title + ("" if i == 1 else str(i)),
                    headerRow=1,
                    freeze="B2",
                    widths=widths,
                    rows=[[clean(v) for v in row] for row in [table[0], *table[start : start + 24000]]],
                )
            )
    raw = mapping_excel.write_workbook(sheets)
    return Download(
        io.BytesIO(raw),
        len(raw),
        f"policy-v{a['version']}-v{b['version']}-r{board['version']}.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
