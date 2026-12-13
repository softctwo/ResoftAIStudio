"""Render customer summaries from a narrow, reviewed projection, never by stripping a private archive."""

from __future__ import annotations

import base64
import json
import tempfile
import zipfile
import zlib

from . import blueprint, handover, mapping_excel, report
from .dossier_sources import TYPES, signature
from .dossiers import _public

FORMAT = "regpilot.dossier.v1"
REPORT = "01_项目交接单.docx"
BOOK = "02_交接范围.xlsx"
sheet = handover._sheet


def _render(header, blocks, sheets):
    blocks.append(("section", "交接意见"))
    blocks.append(("p", "此记录用于项目成果交接。系统复核不代表客户验收通过，也不构成正式监管报送。"))
    blocks.append(("p", "交接方 __________　接收方 __________　交接日期 __________"))
    blocks.append(("p", "处理意见 ____________________________________________________"))
    return base64.b64decode(report._docx(blocks, header)), mapping_excel.write_workbook(sheets)


def _customer(data):
    label = "合成演练 · 仅供培训" if data["sample"] else "项目交接摘要"
    head = label + " · " + data["stage"]
    counts = (
        f"项目累计记录 {data['total']} 项问题，未关闭 {data['open']} 项，其中高优先级 {data['high']} 项。"
    )
    summary = f"本次选择 {data['amount']} 份成果，共 {len(data['coverage'])} 类。只统计下列交接范围。"
    header = ["工作项", "成果数量"]
    table = [[item["label"], str(item["amount"])] for item in data["coverage"]]
    status = "含遗留说明" if data["warnings"] else "未发现清单阻断项"
    blocks = [
        ("title", head),
        ("p", summary),
        ("section", "交接范围"),
        ("table", (header, table, [7100, 2600])),
        ("section", "问题与后续安排"),
        ("p", counts),
        ("p", status),
        ("p", data["note"] or "无补充说明"),
        ("meta", "摘要编号　" + data["ref"]),
    ]
    sheets = [
        sheet(
            "交接说明",
            ["项目", "说明"],
            [
                ["用途", head],
                ["交接范围", summary],
                ["台账概况", counts],
                ["风险提示", status],
                ["交接说明", data["note"] or "无补充说明"],
                ["摘要编号", data["ref"]],
            ],
            [18, 98],
        ),
        sheet("成果类别", header, table, [36, 22]),
    ]
    return _render(head, blocks, sheets)


def _private(row, info, events):
    header = ("合成演练 · " if info["sample"] else "") + "内部交接底稿 · " + info["stage"]
    counts = info["counts"]
    status = "含未完成项" if info["blocks"] else "带说明移交" if info["warnings"] else "已复核"
    label = f"第 {row['number']} 号　{row['actor']}　{handover._when(row['created'])}　{status}"
    summary = f"{len(info['items'])} 份成果，{len(info['blocks'])} 项阻断，{len(info['warnings'])} 项提示。问题 {counts['total']} 项，未关闭 {counts['open']} 项。"
    sign = next(e for e in events if e["state"] == "已复核")
    rows = []
    for i in info["items"]:
        state = "需处理" if i["blocks"] else "需说明" if i["warnings"] else "可归档"
        rows.append(
            [
                TYPES[i["kind"]],
                i["title"],
                i["revision"],
                state,
                i["summary"],
                "、".join(i["blocks"] + i["warnings"]),
                handover._when(i["updated"]),
                i["id"],
                i["digest"],
            ]
        )
    blocks = [
        ("title", info["title"]),
        ("meta", label),
        ("p", summary),
        ("section", "交接范围"),
        ("table", (["分类", "成果", "版本", "结果"], [r[:4] for r in rows], [1750, 4550, 1750, 1650])),
        ("section", "遗留事项与安排"),
        ("p", info["note"] or "无补充说明"),
        ("p", f"阻断与提示共 {len(info['blocks']) + len(info['warnings'])} 条，详见 Excel 的风险清单。"),
        ("section", "内部复核"),
        ("meta", sign["actor"] + "　" + handover._when(sign["created"])),
        ("p", sign["note"]),
        ("meta", "记录指纹　" + row["digest"]),
    ]
    risks = [[k, x] for k, values in (("阻断", info["blocks"]), ("提示", info["warnings"])) for x in values]
    sheets = [
        sheet(
            "交接概览",
            ["内容", "记录"],
            [
                ["用途", header],
                ["主题", info["title"]],
                ["归档", label],
                ["覆盖", summary],
                ["跟进行动", info["note"]],
                ["清单指纹", row["digest"]],
                ["问题台账指纹", counts["digest"]],
            ],
            [24, 96],
        ),
        sheet(
            "成果索引",
            ["分类", "成果名称", "版本", "结果", "摘要", "核对事项", "记录时间", "项目内编号", "成果指纹"],
            rows,
            [16, 41, 20, 14, 60, 56, 25, 39, 68],
        ),
        sheet("风险清单", ["级别", "核对事项"], risks, [17, 100]),
        sheet(
            "遗留问题",
            ["编号", "类别", "标题", "优先级", "负责人", "计划日期", "状态", "问题版本"],
            [
                [x[k] for k in ("id", "category", "title", "priority", "owner", "due", "status", "version")]
                for x in info["open"]
            ],
            [38, 18, 60, 13, 21, 16, 15, 14],
        ),
        sheet(
            "复核记录",
            ["时间", "操作人", "动作", "意见"],
            [[handover._when(x["created"]), x["actor"], x["state"], x["note"]] for x in events],
            [26, 19, 18, 70],
        ),
    ]
    return _render(header, blocks, sheets)


def _append(db, archive, info, events):
    archive.json("底稿/清单快照.json", info)
    archive.json("底稿/复核日志.json", events)
    for n, item in enumerate(info["items"], 1):
        if item["kind"] == "pg":
            row = db.execute(
                "SELECT receipt FROM pg_receipts WHERE project=? AND id=?", (info["project"], item["id"])
            ).fetchone()
            archive.data(f"成果/{n:03}_工程回执.json", row["receipt"].encode("utf-8"))
        if item["kind"] == "report":
            data = db.execute(
                "SELECT result FROM tasks WHERE project=? AND id=? AND kind IN ('weekly','delivery')",
                (info["project"], item["id"]),
            ).fetchone()
            archive.data(
                f"成果/{n:03}_项目文档.docx",
                base64.b64decode(json.loads(data[0])["docxBase64"], validate=True),
            )
        if item["kind"] == "mapping":
            data = db.execute(
                "SELECT data FROM mapping_books WHERE project=? AND version=?",
                (info["project"], int(item["id"])),
            ).fetchone()
            tabs = json.loads(zlib.decompress(data[0]))["sheets"]
            if [s["name"] for s in tabs[:6]] == list(blueprint.LAYOUT)[:6]:
                archive.data(f"成果/{n:03}_取数设计.xlsx", mapping_excel.write_workbook(tabs[:6]))


def build(service, db, row, info, events, scope):
    internal = scope == "internal"
    if internal:
        doc, book = _private(row, info, events)
        digest = row["digest"]
    else:
        projection = _public(info)
        doc, book = _customer(projection)
        digest = signature(projection)
    docs = info.get("folio", {}).get("internal", []) if internal else projection.get("documents", [])
    handle = tempfile.TemporaryFile(dir=service.root)
    try:
        with zipfile.ZipFile(handle, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as out:
            archive = handover.Package(out)
            archive.data(REPORT, doc)
            archive.data(BOOK, book)
            if internal:
                _append(db, archive, info, events)
            if docs:
                from . import folio_word

                folio_word.attach(archive, docs, digest if internal else projection["ref"])
            manifest = dict(
                **({"volumes": [v["code"] for v in docs]} if docs else {}),
                format="regpilot.dossier.v2" if docs else FORMAT,
                scope=scope,
                exercise=info["sample"],
                digest=digest,
                files=archive.manifest,
            )
            out.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        size = handle.tell()
        handle.seek(0)
        return handover.Download(handle, size, f"RegPilot-Handover-{scope}-{digest[:12]}.zip")
    except BaseException:
        handle.close()
        raise
