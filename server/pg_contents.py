"""Cross-check a returned artifact without promoting the external report to a trusted signature."""

from __future__ import annotations
import re
import sqlite3
from collections import Counter
from contextlib import closing
from . import etl_runtime, mapping_engine, materials, pg_receipt

TRIAGE = ["来源表", "来源行或视图序号", "核查项", "原因", "PostgreSQL 次数", "SQLite 次数", "复核提示"]
TIPS = {"同一笔主键字段转换失败，请同时核对其余主键列", "两侧发现次数不同，请先核实差异", "双方均检出"}


def targets(staging, headers, items, design, receipt):
    fields = design.plan.fields
    if headers != [f.target for f in fields]:
        raise ValueError("输出表头或列顺序不符合本版工作簿")
    key_columns = [i for i, f in enumerate(fields) if f.key]
    staging.execute("CREATE TABLE seen(business_key TEXT PRIMARY KEY) WITHOUT ROWID")
    count = 0
    for n, row in items:
        count += 1
        key = [row[i] for i in key_columns]
        if any(not v.strip() for v in key):
            raise ValueError(f"结果第 {n} 行组合主键为空")
        try:
            staging.execute("INSERT INTO seen VALUES(?)", (etl_runtime.dump(key),))
        except sqlite3.IntegrityError:
            raise ValueError(f"结果第 {n} 行组合主键重复") from None
        for field, value in zip(fields, row, strict=True):
            reason = mapping_engine._violation(field, value)
            if reason:
                raise ValueError(f"结果第 {n} 行 {field.target} {reason}")
    if count != receipt["verified"]:
        raise ValueError("附件实际行数与回执不符")
    return dict(count=count, keys=[fields[i].target for i in key_columns], groups=[], reference="")


def triage(staging, headers, items, design, receipt):
    if headers != TRIAGE:
        raise ValueError("缺少标准 triage.csv 表头")
    staging.execute("""CREATE TABLE lines(origin TEXT,ln INTEGER,field TEXT,reason TEXT,
        pg INTEGER,ref INTEGER,linked INTEGER,PRIMARY KEY(origin,ln,field,reason)) WITHOUT ROWID""")
    names = {v["table"] for v in design.sources}
    fields = (
        {v.target for v in design.plan.fields}
        | {s["join"][1] for s in design.sources if s["join"]}
        | {"组合主键", "过滤条件", "来源表"}
    )
    if design.composition:
        fields.update(names | {"材料绑定"})
        for s in design.sources:
            fields.update(s["fields"])
            fields.update(",".join(s[k]) for k in ("left", "right", "identity") if s[k])
    totals = Counter()
    for n, (origin, line, field, reason, pg, ref, tip) in items:
        if (
            origin not in names
            or field not in fields
            or not 1 <= len(reason) <= 160
            or not reason.isprintable()
            or tip not in TIPS
        ):
            raise ValueError(f"第 {n} 行异常位置或检查项不属于该取数工程")
        if (
            not re.fullmatch(r"[0-9]{1,19}", line)
            or int(line) > 2**63 - 1
            or any(not re.fullmatch(r"[0-9]{1,7}", v) for v in [pg, ref])
        ):
            raise ValueError(f"第 {n} 行来源序号或次数不符")
        pg, ref = int(pg), int(ref)
        if not (pg or ref) or (pg != ref) != tip.startswith("两侧"):
            raise ValueError(f"第 {n} 行的次数和提示不一致")
        linked = int(tip.startswith("同一笔"))
        if linked and (field != "组合主键" or reason != "主键缺失"):
            raise ValueError(f"第 {n} 行主键关联提示不符")
        try:
            staging.execute(
                "INSERT INTO lines VALUES(?,?,?,?,?,?,?)", (origin, int(line), field, reason, pg, ref, linked)
            )
        except sqlite3.IntegrityError:
            raise ValueError(f"第 {n} 行异常位置与原因重复") from None
        totals.update(pg=pg, ref=ref, checkItems=1, engineDifferences=int(pg != ref), relatedKeys=linked)
    totals["sourcePositions"] = staging.execute(
        "SELECT count(*) FROM (SELECT 1 FROM lines WHERE ln>0 GROUP BY origin,ln)"
    ).fetchone()[0]
    # v1 给次数不一致的提示更高优先级，可能遮盖同笔主键关联标记。
    hidden = staging.execute("""SELECT count(*) FROM lines WHERE pg<>ref AND ref>0 AND
        field='组合主键' AND reason='主键缺失'""").fetchone()[0]
    reported = receipt["findings"]["relatedKeys"]
    if totals["relatedKeys"] <= reported <= totals["relatedKeys"] + hidden:
        totals["relatedKeys"] = reported
    if (
        totals.pop("pg") != receipt["postgresIssues"]
        or totals.pop("ref") != receipt["referenceIssues"]
        or dict(totals) != receipt["findings"]
    ):
        raise ValueError("异常底稿与回执记录数不一致")
    groups = [
        dict(origin=o, field=f, reason=r, count=c, first=line, differences=d, linked=joined)
        for o, f, r, c, line, d, joined in staging.execute("""SELECT origin,field,reason,count(*),min(ln),sum(pg<>ref),sum(linked)
        FROM lines GROUP BY origin,field,reason ORDER BY count(*) DESC,origin,field,reason LIMIT 5001""")
    ]
    if len(groups) > 5000:
        raise ValueError("异常分类超过 5000 组，请核对原工程")
    reference = pg_receipt.checks_digest(
        staging.execute(
            """SELECT origin,ln,field,reason,ref FROM lines WHERE ref>0 ORDER BY origin,ln,field,reason"""
        )
    )
    return dict(count=totals["checkItems"], keys=[], groups=groups, reference=reference)


def verify(service, project, doc, receipt, design):
    passed = receipt["state"] == "matched"
    name = "output.csv" if passed else "triage.csv"
    if doc["format"] != "csv" or doc["sha"] != receipt["hashes"][name]:
        raise ValueError("附件摘要不符，请选择与本回执同时生成的 " + name)
    spec = dict(id=doc["id"], header=1, delimiter=",", sheet="")
    with (
        materials.table(service, project, doc, spec) as (headers, items),
        closing(sqlite3.connect("")) as staging,
    ):
        staging.execute("PRAGMA temp_store=FILE")
        staging.execute("PRAGMA journal_mode=OFF")
        staging.execute("PRAGMA cache_size=-16384")
        return (targets if passed else triage)(staging, headers, items, design, receipt)
