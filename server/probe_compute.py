"""Compare amounts at the full target grain. No sampled business key or amount leaves the scan."""

from __future__ import annotations

from collections import Counter
from contextlib import closing
import datetime as dt
from decimal import Decimal, localcontext
from itertools import groupby
import json
from pathlib import Path
import re
import sqlite3
import tempfile
from types import SimpleNamespace
from . import etl_runtime, materials, mapping_engine as eng, standard_spec as spec, probe_design

MAX_ROWS = 500_000
MAX_PER = 100_000
SHOW = 6


def index(headers, cfg, name):
    fields = {v.casefold(): i for i, v in enumerate(headers)}

    def find(k):
        if k.casefold() not in fields:
            raise ValueError(f"{name} 缺少列 {k}，请按原物理列名提供样本")
        return fields[k.casefold()]

    # Render parameters only. The constrained scene grammar and blank handling match ETL staging.
    def where(scene):
        cols = []

        def ref(k):
            cols.append(find(k))
            return "?"

        sql, _ = etl_runtime.predicate(scene["where"], scene["table"], cfg["day"], render_field=ref)
        return "SELECT 1 WHERE " + sql if sql else "", cols

    return find, where


def checker(t):
    return SimpleNamespace(target_type=eng._parse_type(t["type"]), required=True)


def convert(raw, rule):
    if not raw or len(raw) > 512:
        return None
    if rule == "日期转换":
        if not re.fullmatch("[0-9]{8}", raw):
            return None
        try:
            return dt.date(int(raw[:4]), int(raw[4:6]), int(raw[6:])).isoformat()
        except ValueError:
            return None
    if rule == "分转元":
        return f"{Decimal(int(raw)) / 100:.2f}" if re.fullmatch("-?[0-9]{1,18}", raw) else None
    return raw


def keep(report, category, **kw):
    bucket = report["examples"].setdefault(category, [])
    if len(bucket) < SHOW:
        bucket.append(kw)


def stats(part):
    return dict(
        scene=part["scene"] if part else "",
        total=0,
        filtered=0,
        invalid=0,
        duplicate=0,
        cross=0,
        orphan=0,
        paired=0,
        comparable=0,
        invalidBaseline=0,
        examples={},
        columns=[]
        if not part
        else [
            dict(option=c["option"], equal=0, different=0, invalid=0, examples={}, against={})
            for c in part["candidates"]
        ],
    )


def extra_dimensions(heads, plan, cfg):
    """Honor any explicit controls present when the target omitted a dimension."""
    result = []
    for field, pattern, expect in (
        ("day", probe_design.PERIOD, (cfg["day"], cfg["day"].replace("-", ""))),
        ("currency", probe_design.CURRENCY, (cfg["currency"],)),
    ):
        if plan[field]:
            continue
        for i, name in enumerate(heads):
            if pattern.search(name):
                result.append(
                    (i, expect, "额外报告日列与声明不符" if field == "day" else "额外币种列与声明不符")
                )
    return result


def stage(db, service, project, plan, cfg, doc, binding, part, i, out, current):
    checker_items = [checker(v) for v in plan["dimensions"]]
    dim_count = len(plan["keys"])
    day = plan["day"]
    currency = plan["currency"]
    metric = plan["target"]
    goal = checker(metric)
    branch = part is not None
    name = part["system"] + " / " + part["table"] if branch else cfg["role"]
    with materials.table(service, project, doc, binding) as (heads, iterator):
        find, where = index(heads, cfg, name)
        constraints = extra_dimensions(heads, plan, cfg)
        predicate, arguments = where(part) if branch else ("", [])
        dims = (
            part["columns"]
            if branch
            else [dict(source=t["field"], field=t["field"], rule="直取") for t in plan["dimensions"]]
        )
        keys = [
            (find(v["source"]), v["field"], v["rule"], check)
            for v, check in zip(dims, checker_items, strict=True)
        ]
        amounts = (
            part["candidates"] if branch else [dict(column=metric["field"], type=metric["type"], rule="直取")]
        )
        cols = [(find(c["column"]), c["rule"], checker(c)) for c in amounts]
        if any(c[2].target_type is None for c in cols):
            raise ValueError("来源列缺少可检验的数据类型")

        def feed():
            for n, (line, row) in enumerate(iterator, 1):
                if n > MAX_PER or current + n > MAX_ROWS:
                    raise ValueError("核样上限为单表 10 万行、合计 50 万行，请按相同范围抽样")
                out["total"] += 1
                if predicate and not db.execute(predicate, [row[k] or None for k in arguments]).fetchone():
                    out["filtered"] += 1
                    continue
                values = {}
                why = next((message for k, valid, message in constraints if row[k] not in valid), "")
                for k, field, rule, check in keys:
                    val = convert(row[k], rule)
                    if not val or val != val.strip() or eng._violation(check, val):
                        why = field + " 为空或类型、长度、空格异常"
                        break
                    if field == day and val not in (cfg["day"], cfg["day"].replace("-", "")):
                        why = "报告日与核样日期不一致"
                        break
                    values[field] = val
                if why:
                    out["invalid"] += 1
                    keep(out, "键或日期异常", line=line, reason=why)
                    continue
                result = []
                for k, rule, check in cols:
                    num = convert(row[k], rule)
                    if (
                        num is None
                        or len(num) > 64
                        or eng._violation(check, row[k])
                        or eng._violation(goal, num)
                    ):
                        num = None
                        if not branch:
                            out["invalidBaseline"] += 1
                            keep(out, "金额无效", line=line)
                    result.append(num)
                key = spec.digest(list(values.values())[:dim_count])
                yield key, i, line, values.get(currency, cfg["currency"]), json.dumps(result)

        db.executemany("INSERT INTO sample VALUES(?,?,?,?,?)", feed())


def compare(out, left, right, base):
    _, scene, line, ccy, values = left
    _, _, number, rc, expected = right
    if ccy != rc:
        for s, n in [(base, number), (out, line)]:
            s["invalid"] += 1
            keep(s, "币种不符", line=n)
        return False
    base["paired"] += 1
    out["paired"] += 1
    exp = json.loads(expected)[0]
    if exp is None:
        out["invalidBaseline"] += 1
        keep(out, "凭据金额无效", line=line, baseline=number)
        return True
    base["comparable"] += 1
    out["comparable"] += 1
    values = json.loads(values)
    results = [Decimal(val) == Decimal(exp) if val is not None else None for val in values]
    for metric, ok in zip(out["columns"], results, strict=True):
        if ok is None:
            metric["invalid"] += 1
            keep(metric, "金额无效", line=line, baseline=number)
            continue
        if not ok:
            metric["different"] += 1
            keep(metric, "与对照不符", line=line, baseline=number)
        else:
            metric["equal"] += 1
            keep(metric, "与对照一致", line=line, baseline=number)
            for competitor, match in zip(out["columns"], results, strict=True):
                if match is False:
                    evidence = metric["against"].setdefault(
                        competitor["option"], dict(count=0, line=line, baseline=number)
                    )
                    evidence["count"] += 1
    return True


def check_group(rows, branches, baseline, totals):
    counts = Counter()
    first = {}
    last = {}
    for row in rows:
        i = row[1]
        counts[i] += 1
        first.setdefault(i, row)
        last[i] = row
    right = counts.pop(-1, 0)
    if right > 1:
        totals["repeatBaseline"] += 1
        baseline["duplicate"] += right
        keep(baseline, "对照重号", line=first[-1][2], other=last[-1][2])
    repeats = False
    for i, n in counts.items():
        if n > 1:
            repeats = True
            branches[i]["duplicate"] += n
            keep(branches[i], "分支内重号", line=first[i][2], other=last[i][2])
    if repeats:
        totals["repeatKeys"] += 1
    if len(counts) > 1:
        totals["crossKeys"] += 1
        for i, n in counts.items():
            branches[i]["cross"] += n
            j = next(p for p in counts if p != i)
            keep(branches[i], "跨分支重号", line=first[i][2], sibling=branches[j]["scene"], other=first[j][2])
    if not counts:
        baseline["orphan"] += right
        keep(baseline, "对照独有", line=first[-1][2])
    if not right:
        for i, n in counts.items():
            branches[i]["orphan"] += n
            keep(branches[i], "上游独有", line=first[i][2])
    if right == 1 and len(counts) == 1 and not repeats:
        i = next(iter(counts))
        if not compare(branches[i], first[i], first[-1], baseline):
            totals["currencyConflicts"] += 1


def conclude(branch, stat, cfg, issues, reviewed):
    cols = stat["columns"]
    total = stat["total"] - stat["filtered"]
    perfect = [c for c in cols if c["equal"] == stat["comparable"] and c["equal"]]
    winner = ""
    if not cols:
        status = "无可核候选"
    elif not stat["comparable"]:
        status = "缺可比记录"
    elif not perfect:
        status = "均有反例" if all(c["different"] for c in cols) else "金额待核"
    elif len(perfect) > 1:
        status = "样本无法区分"
    elif issues or total != stat["comparable"]:
        status = "覆盖待核"
    elif cfg["role"] != "独立凭据":
        status = "仅复现历史"
    elif not all(c["declared"] for c in branch["candidates"]):
        status = "单位待核"
    elif not reviewed:
        status = "范围待核"
    elif len(cols) == 1:
        status = "单列相符"
    elif len(perfect[0]["against"]) != len(cols) - 1:
        status = "缺有效反例"
    else:
        status = "有区分证据"
        winner = perfect[0]["option"]
    stat.update(status=status, contrast=winner)


def scan(service, project, plan, cfg, docs):
    base = stats(None)
    parts = [stats(p) for p in plan["branches"]]
    totals = dict(repeatBaseline=0, repeatKeys=0, crossKeys=0, currencyConflicts=0)
    with (
        tempfile.TemporaryDirectory(dir=service.root / project, prefix=".sample-") as folder,
        closing(sqlite3.connect(Path(folder) / "cross.db")) as db,
        localcontext() as ctx,
    ):
        ctx.prec = 80
        db.executescript(
            "PRAGMA journal_mode=OFF;PRAGMA synchronous=OFF;PRAGMA temp_store=FILE;CREATE TABLE sample(k TEXT,scene INTEGER,n INTEGER,c TEXT,v TEXT);"
        )
        stage(db, service, project, plan, cfg, docs[-1], cfg["baseline"], None, -1, base, 0)
        current = base["total"]
        for i, (part, doc, out) in enumerate(zip(plan["branches"], docs[:-1], parts, strict=True)):
            stage(db, service, project, plan, cfg, doc, cfg["bindings"][part["scene"]], part, i, out, current)
            current += out["total"]
        cursor = db.execute("SELECT * FROM sample ORDER BY k,scene,n")
        for _, rows in groupby(cursor, lambda r: r[0]):
            check_group(rows, parts, base, totals)
    covered = base["total"] == base["comparable"] and all(
        v["total"] > v["filtered"] and v["total"] - v["filtered"] == v["comparable"] for v in parts
    )
    reviewed = all(v["reviewed"] for v in plan["branches"])
    for part, out in zip(plan["branches"], parts, strict=True):
        conclude(part, out, cfg, not covered, reviewed)
    return dict(baseline=base, branches=parts, totals=totals, covered=covered)
