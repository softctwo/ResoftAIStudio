"""Internal receipt with every Mapping occurrence, distinct required columns, and explicit exclusions."""

from __future__ import annotations

import csv
import io
import json
import tempfile
import zipfile
from collections import Counter

from . import customer, etl_design, mapping_excel, meta_lineage, collection_sql
from .handover import Download
from .meta_snapshot import address
from .trace_export import clean, stamp


def report(db, row):
    if row["state"] != "已验收":
        raise ValueError("请先验收采集单")
    reply = json.loads(row["reply"])
    spec = json.loads(row["spec"])
    project = row["project"]
    asset = customer.version(db, project, reply["asset"])
    version, data = meta_lineage.load(db, project, spec["book"])
    book = etl_design.Workbook(data, version, "2000-01-01")
    known = {address(t, f): (t, f) for t, f in json.loads(row["scope"])}
    found = {}
    counts = Counter()
    for col in db.execute(
        "SELECT address,table_name,datatype,line,nullable,is_key FROM customer_fields WHERE asset=? AND status!='移除'",
        (asset["id"],),
    ):
        counts[col["table_name"].casefold()] += 1
        if col["address"] in known:
            found[col["address"]] = col
    if len(known) - len(found) != reply["missing"]:
        raise ValueError("本次采集引用与归档数量不一致，请检查数据完整性")
    case = db.execute(
        """SELECT c.id,c.content FROM collection_cases h JOIN cases c ON h.ticket=c.id
       WHERE h.source=? AND c.project=?""",
        (row["id"], project),
    ).fetchone()
    log = json.loads(case["content"]) if case else {}
    checks = [
        ["核查项", "记录"],
        ["采集单", row["id"]],
        ["源系统", row["system"]],
        ["模式", spec["schema"]],
        ["数据库", spec["dialect"]],
        ["查询 SHA-256", spec["sha"]],
        ["开单人", row["actor"]],
        ["开单时间", stamp(row["created"])],
        ["取数版本", f"V{version}" if version else "未绑定工作簿"],
        ["字典基线", spec["version"]],
        ["验收版", asset["version"]],
        ["沿用相同定义", "是" if reply["duplicate"] else "否"],
        ["验收人", reply["actor"]],
        ["验收时间", stamp(reply["at"])],
        ["验收说明", reply["note"]],
        ["回传材料", reply["name"]],
        ["回传 SHA-256", reply["sha"]],
        ["字典 SHA-256", asset["digest"]],
        ["范围内已匹配", len(found)],
        ["范围内未匹配", reply["missing"]],
        ["未列入清单的引用字段", spec["outside"]],
        ["来源不明确", spec["uncertain"]],
        ["缺口问题", case["id"] if case else ""],
        ["当前责任人", log.get("owner", "")],
        ["当前状态", log.get("status", "")],
        ["口径", "引用按源系统、表、字段去重。字典行号指验收版材料。取数定位按工作簿行列出每项用途。"],
        ["文件范围", "Excel 每表最多展示 12000 条。超过限制或文本过长时，请以同名 CSV 全量底稿为准。"],
        ["使用范围", "项目内部核查。此包包含物理名称与取数信息，不得直接作为共享知识发布。"],
    ]
    requested = Counter(t.casefold() for t, f in known.values())
    matched = Counter(known[k][0].casefold() for k in found)
    tables = [["物理表", "回传列数", "要求列数", "已匹配", "缺少", "管理员核实", "负责人"]]
    for t in spec["tables"]:
        k = t.casefold()
        tables.append([t, counts[k], requested[k], matched[k], requested[k] - matched[k], "", ""])

    def gaps():
        yield [
            "结论",
            "来源表",
            "字段",
            "字典类型",
            "可空",
            "主键",
            "字典行",
            "核查人",
            "处理意见",
            "复核结果",
        ]
        for k in sorted(known, key=lambda k: (k in found, k)):
            value = found.get(k)
            yield [
                "已匹配" if value else "缺少",
                *known[k],
                *([value[v] for v in ("datatype", "nullable", "is_key", "line")] if value else [""] * 4),
                "",
                "",
                "",
            ]

    def locations():
        yield [
            "结论",
            "来源表",
            "字段",
            "用途",
            "工作表",
            "工作簿行",
            "场景编号",
            "场景说明",
            "目标表",
            "目标字段",
            "目标含义",
            "取数归属",
            "处理意见",
        ]
        for ref in meta_lineage.references(book, row["system"]):
            k = ref["address"]
            state = (
                "待认领"
                if ref["uncertain"] or not collection_sql.IDENTIFIER.fullmatch(ref["field"])
                else "范围外"
                if k not in known
                else "已匹配"
                if k in found
                else "缺少"
            )
            yield [
                state,
                *[
                    ref[v]
                    for v in (
                        "table",
                        "field",
                        "role",
                        "sheet",
                        "rowNo",
                        "scene",
                        "sceneName",
                        "target",
                        "targetField",
                        "label",
                        "system",
                    )
                ],
                "",
            ]

    out = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)
    try:
        with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as z:
            sheets = []
            for title, source, widths in [
                ("验收依据", checks, [28, 86]),
                ("采集范围", tables, [38, 16, 16, 16, 16, 36, 24]),
                ("缺口核查", gaps(), [14, 28, 28, 24, 12, 12, 14, 20, 46, 28]),
                ("取数定位", locations(), [14, 26, 24, 18, 20, 14, 18, 34, 28, 26, 26, 22, 46]),
            ]:
                excel = []
                with z.open(title + ".csv", "w") as stream:
                    buf = io.StringIO(newline="")
                    writer = csv.writer(buf, quoting=csv.QUOTE_ALL)
                    stream.write(b"\xef\xbb\xbf")
                    for part in source:
                        cells = [clean(v) for v in part]
                        writer.writerow(cells)
                        stream.write(buf.getvalue().encode())
                        buf.seek(0)
                        buf.truncate()
                        if len(excel) <= 12000:
                            excel.append([v if len(v) <= 160 else v[:154] + "…见CSV" for v in cells])
                sheets.append(dict(name=title, headerRow=1, freeze="B2", widths=widths, rows=excel))
            try:
                payload = mapping_excel.write_workbook(sheets)
            except ValueError:
                # Keep the complete CSV evidence when a workbook exceeds the portable limits.
                z.writestr("说明.txt", "本批次文本过长，已提供完整 CSV 文件，请以文本列格式导入。")
            else:
                z.writestr("验收底稿.xlsx", payload)
        size = out.tell()
        out.seek(0)
        return Download(out, size, "receipt-" + row["id"] + ".zip")
    except Exception:
        out.close()
        raise
