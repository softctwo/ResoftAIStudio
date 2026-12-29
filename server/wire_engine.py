"""Stream two message files to an indexed comparison. Keep originals even when normalized values agree."""

from __future__ import annotations

from collections import Counter
from datetime import date
from decimal import Decimal
from functools import lru_cache
from itertools import groupby
import json
import re
import sqlite3

from . import reconciliation as rec, volume_limits, wire_formats, wire_locations

MAX_MARKS = volume_limits.wire_marks()
UPPER = str.maketrans("abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
DATE = re.compile(r"([0-9]{4})([-/]?)([0-9]{2})\2([0-9]{2})")
REASONS = (
    "主键缺失",
    "主键重复",
    "本次缺失",
    "基准缺失",
    "分组缺失",
    "金额无效",
    "报文字段无效",
    "币种不符",
    "疑似单位偏差",
    "符号相反",
    "金额差异",
    "属性差异",
)
SCHEMA = """
CREATE TABLE wire_marks(line INTEGER, col INTEGER, category TEXT, reason TEXT, diff TEXT, PRIMARY KEY(line,col)) WITHOUT ROWID;
CREATE TABLE wire_invalid(side INTEGER, line INTEGER, col INTEGER, PRIMARY KEY(side,line,col)) WITHOUT ROWID;
"""


@lru_cache(4096)
def calendar(value):
    m = DATE.fullmatch(value)
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[3]), int(m[4])).isoformat()
    except ValueError:
        return None


def normal(v, kind, unit="元"):
    if not v:
        return ""
    if kind == "trim":
        return v.strip()
    if kind == "upper":
        return v.translate(UPPER)
    if kind in ("calendar", "day"):
        return calendar(v)
    if kind in ("number", "money"):
        x = rec.numeric(v)
        return rec.text(x * rec.UNITS[unit] if kind == "money" else x) if x is not None else None
    return v


def problems(v, r):
    if not v.strip() and r["required"]:
        return True
    if not v:
        return False
    if r["kind"] in ("number", "money"):
        return rec.numeric(v) is None
    if r["kind"] == "calendar":
        return calendar(v) is None
    return False


def ingest(db, service, project, cfg, doc, side, progress, stats):
    w = cfg["wire"]
    if doc["sha"] != w["docs"][side]:
        raise ValueError("材料与核对依据不一致")
    identity = int(side == "right")
    name = rec.NAMES[side]
    unit_label = "笔" if cfg[side]["method"] == "xml" else "行"
    controls = {}
    index = wire_locations.Writer(db, identity) if cfg[side]["method"] == "xml" else None
    with wire_formats.table(
        service, project, doc, cfg[side], date=cfg["date"], profile=controls, index=index
    ) as (
        header,
        records,
    ):
        if header != w["headers"][side]:
            raise ValueError("实际报文结构已变化")
        positions = {k: i for i, k in enumerate(header)}
        keys = [positions[p[side]] for p in cfg["keys"]]
        groups = [positions[p[side]] for p in cfg["groups"]]
        extra = [positions[p[side]] for p in cfg["fields"]]
        checks = [
            (n, positions[r[side]], r)
            for n, r in enumerate(w["columns"])
            if r["kind"] not in ("key", "omit", "day", "currency")
            and (r["required"] or r["kind"] in ("number", "money", "calendar"))
        ]
        report = positions.get(cfg["dates"][side])
        amount = positions.get(cfg["value"][side])
        unit = cfg["units"][side]
        rows = []
        bad = []
        count = invalid = blank = 0

        def flush():
            db.executemany("INSERT INTO raw VALUES(?,?,?,?,?,?,?,?,?)", rows)
            db.executemany("INSERT INTO wire_invalid VALUES(?,?,?)", bad)
            rows.clear()
            bad.clear()

        for count, (line, values) in enumerate(records, 1):
            if report is not None and calendar(values[report]) != cfg["date"]:
                raise ValueError(
                    f"{name}第 {line} {unit_label}报告日无效或与 {cfg['date']} 不符，请按单一时点核对"
                )
            kk = [values[i] for i in keys]
            if any(len(k) > 512 or "\n" in k or "\r" in k for k in kk):
                raise ValueError(f"{name}第 {line} {unit_label}键值超过 512 字或包含换行")
            missing = any(not k.strip() for k in kk)
            g = [values[i] for i in groups]
            badgroup = any(not c.strip() for c in g)
            field_values = [values[i] for i in extra]
            raw = values[amount] if amount is not None else ""
            money = normal(raw, "money", unit) or None if amount is not None else None
            for n, i, r in checks:
                if problems(values[i], r):
                    invalid += 1
                    stats[n][side + "Bad"] += 1
                    bad.append((identity, line, n))
            if invalid > MAX_MARKS:
                raise ValueError(f"单侧无效字段超过 {MAX_MARKS} 处，请按同一机构或时点拆分")
            blank += missing
            rows.append(
                (
                    identity,
                    line,
                    rec.dump(kk),
                    rec.dump(g),
                    raw,
                    money,
                    rec.dump(field_values),
                    int(missing),
                    int(badgroup),
                )
            )
            if count % 1200 == 0 or len(bad) > 5000:
                flush()
                progress("读取" + name + "报文", count)
        flush()
        profile = dict(rows=count, missing=blank, invalid=invalid, columns=len(header))
        if controls:
            profile[cfg[side]["method"]] = controls
        return profile


def spec(cfg):
    """Address a stored cell without mixing input ordinals and contract ordinals."""
    index = 0
    for n, r in enumerate(cfg["wire"]["columns"]):
        kind = r["kind"]
        if kind in ("omit", "key"):
            continue
        if kind == "money":
            yield n, r, -1
        elif kind == "currency":
            yield n, r, -2
        else:
            if kind != "day":
                yield n, r, index
            index += 1


def cell(value, row, index):
    return row["raw"] if index == -1 else json.loads(row["g"])[0] if index == -2 else value[index]


def assess(x, y, r, cfg, mismatch):
    k = r["kind"]
    if k == "currency":
        if x == y and x.strip():
            return None
        if not x.strip() or not y.strip():
            return "invalid", "币种缺失", None
        return "diff", "币种不符", None
    if problems(x, r) or problems(y, r):
        return "invalid", "金额无效" if k == "money" else "报文字段无效", None
    if k == "money" and mismatch:
        return "hold", "币种不同，未计算金额差", None
    if x == y and (k != "money" or cfg["units"]["left"] == cfg["units"]["right"]):
        return None
    a = normal(x, k, cfg["units"]["left"])
    b = normal(y, k, cfg["units"]["right"])
    if a == b:
        return "format", "换算或规范后一致", None
    if not a or not b:
        return "diff", "本次空值" if not a else "基准空值", None
    if k == "money":
        reason, delta, _ = rec.classify(Decimal(a), Decimal(b), Decimal(0))
        return "diff", reason, delta
    if k == "number":
        return "diff", "数值不同", rec.text(Decimal(a) - Decimal(b))
    return "diff", "日期不同" if k == "calendar" else "取值不同", None


def compare(db, cfg, progress, stats):
    details = list(spec(cfg))
    counts = Counter()
    results = []
    marks = []
    matched = total = 0

    def flush():
        db.executemany("INSERT INTO results VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", results)
        db.executemany("INSERT INTO wire_marks VALUES (?,?,?,?,?)", marks)
        results.clear()
        marks.clear()

    reader = db.execute("SELECT * FROM raw INDEXED BY raw_key ORDER BY k,side,line")
    for seq, (k, cluster) in enumerate(groupby(reader, lambda v: v["k"]), 1):
        sources = [None, None]
        sizes = [0, 0]
        reasons = set()
        tags = []
        for a in cluster:
            s = a["side"]
            sizes[s] += 1
            if not sources[s]:
                sources[s] = a
            if a["miss"]:
                reasons.add("主键缺失")
            if a["badgroup"]:
                reasons.add("分组缺失")
        if max(sizes) > 1:
            reasons.add("主键重复")
        if not sizes[0]:
            reasons.add("本次缺失")
        if not sizes[1]:
            reasons.add("基准缺失")
        left, right = sources
        lv, rv = [a["amount"] if a and size == 1 else None for a, size in zip(sources, sizes, strict=True)]
        ambiguous = "主键缺失" in reasons or min(sizes) != 1 or max(sizes) > 1
        delta = None
        if not ambiguous:
            matched += 1
            mismatch = left["g"] != right["g"] or "分组缺失" in reasons
            if mismatch and "分组缺失" not in reasons:
                reasons.add("币种不符")
            if lv is not None and rv is not None and not mismatch:
                delta = rec.text(Decimal(lv) - Decimal(rv))
            a = json.loads(left["fields"])
            b = json.loads(right["fields"])
            issues = 0
            for n, r, i in details:
                change = assess(cell(a, left, i), cell(b, right, i), r, cfg, mismatch)
                if not change:
                    continue
                category, reason, diff = change
                stats[n][category] += 1
                marks.append((left["line"], n, category, reason, diff))
                total += 1
                if total > MAX_MARKS:
                    raise ValueError(f"报文差异与格式标记超过 {MAX_MARKS} 处，请按相同报告范围拆分")
                if category == "format":
                    continue
                if category != "hold":
                    label = (
                        reason if reason in REASONS else "分组缺失" if reason == "币种缺失" else "属性差异"
                    )
                    reasons.add(label)
                if issues < 5:
                    tags.append(r["left"] + " · " + reason)
                issues += 1
            if issues > 5:
                tags.append(f"另有 {issues - 5} 个字段，请查看报文差异")
        ordered = [v for v in REASONS if v in reasons]
        reason = ordered[0] if ordered else "一致"
        counts[reason] += 1
        results.append(
            (
                k,
                (left or right)["g"],
                reason,
                int(bool(reasons)),
                *sizes,
                lv,
                rv,
                delta,
                left["line"] if left else None,
                right["line"] if right else None,
                rec.dump(tags + ordered[1:]),
                "首检" if reasons else "",
                "",
                0,
                rec._ordered(delta),
            )
        )
        if seq % 1600 == 0 or len(marks) > 5000:
            flush()
            progress("逐键核对报文字段", seq)
    flush()
    db.executescript("""
       CREATE INDEX results_reason ON results(reason);
       CREATE INDEX results_sort ON results(flag DESC,ord DESC,k);
       CREATE INDEX wire_columns ON wire_marks(col,category,line);
       CREATE INDEX wire_kind ON wire_marks(category,line,col);
    """)
    return dict(counts), matched


def run(db, service, project, cfg, docs, progress):
    db.executescript(SCHEMA)
    stats = [
        dict(index=j, diff=0, format=0, hold=0, invalid=0, leftBad=0, rightBad=0)
        for j in range(len(cfg["wire"]["columns"]))
    ]
    profiles = {}
    for s in rec.SIDES:
        try:
            profiles[s] = ingest(db, service, project, cfg, docs[s], s, progress, stats)
        except ValueError as e:
            if cfg[s].get("method") not in ("fixed", "xml"):
                raise
            raise ValueError(rec.NAMES[s] + " · " + str(e)) from None
    progress("核实报文业务键", 0)
    rec._check_distinct(db)
    db.row_factory = sqlite3.Row
    try:
        counts, paired = compare(db, cfg, progress, stats)
    finally:
        db.row_factory = None
    cells = [stats[i] for i, _, _ in spec(cfg)]
    total = {k: sum(c[k] for c in cells) for k in ("diff", "format", "hold", "invalid")}
    return (
        profiles,
        counts,
        dict(paired=paired, unpaired=sum(counts.values()) - paired, columns=cells, **total),
    )


def calculate(db, service, project, cfg, docs, progress, parent):
    profiles, detail, summary = run(db, service, project, cfg, docs, progress)
    progress("核对上版证据" if parent else "整理报文证据", 0)
    changes = rec._regression(db, parent)
    checked = {s: v["fixed"] for s, v in profiles.items() if "fixed" in v}
    if checked:
        summary["fixed"] = checked
    xml = {s: v["xml"] for s, v in profiles.items() if "xml" in v}
    if xml:
        summary["xml"] = xml
    total = sum(detail.values())
    diff = sum(n for k, n in detail.items() if k not in rec.OK)
    db.commit()
    return dict(
        profiles=profiles,
        reasons=detail,
        groups={},
        ruleCounts={},
        changes=changes,
        total=total,
        diff=diff,
        matched=total - diff,
        groupCount=0,
        groupDiff=0,
        failures=0,
        wire=summary,
    )
