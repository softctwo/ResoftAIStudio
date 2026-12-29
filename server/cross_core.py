"""Grouped, exact-decimal multi-source reconciliation with immutable contribution evidence."""

from collections import Counter
from contextlib import closing
from decimal import Decimal, localcontext
from itertools import groupby
import json
import sqlite3

from . import materials, volume_limits
from .cross_plan import UNITS_ALL
from .reconciliation import dump, numeric, text

MAX_INPUT = volume_limits.cross_input()
MAX_KEYS = volume_limits.cross_keys()
MAX_CHECKS = volume_limits.cross_checks()
MAX_VALUES = volume_limits.cross_values()
SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA temp_store=FILE;
PRAGMA cache_size=-16384;
CREATE TABLE IF NOT EXISTS raw(src TEXT,line INTEGER,g TEXT,cells TEXT,matched TEXT,PRIMARY KEY(src,line)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS buckets(g TEXT PRIMARY KEY,totals TEXT,missing INTEGER) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS checks(g TEXT,rule TEXT,lv TEXT,rv TEXT,delta TEXT,reason TEXT,problem TEXT,flag INTEGER,change TEXT,
                   prior TEXT,ever INTEGER,PRIMARY KEY(g,rule)) WITHOUT ROWID;
"""


def ingest(db, service, project, cfg, progress):
    plan = cfg["plan"]
    total = 0
    count = 0
    profiles = {}
    metrics = {m["id"]: Counter() for m in plan["metrics"]}
    held = {row[0]: row[1] for row in db.execute("SELECT src, max(line) FROM raw GROUP BY src")}
    for s in plan["sources"]:
        alias = s["id"]
        info = cfg["inputs"][alias]
        with service.db() as work:
            doc = materials.get(work, project, info["source"]["id"])
        with materials.table(service, project, doc, info["source"]) as (headers, records):
            if headers != info["headers"] or info["sha"] != doc["sha"]:
                raise ValueError("材料发生变化，请重新预检")
            date = headers.index(s["date"])
            dims = [headers.index(s[k]) for k in ("org", "currency", "extra") if k in s]
            definitions = [
                (
                    m["id"],
                    m["op"],
                    headers.index(m["field"]) if m["field"] else None,
                    headers.index(m["where"]) if m["where"] else None,
                    set(m["values"].split("|")),
                    m["unit"],
                )
                for m in plan["metrics"]
                if m["source"] == alias
            ]
            dates = {plan["date"], plan["date"].replace("-", "")}
            rows = []
            size = 0
            excluded = 0
            skipped = 0
            progress("归集 " + alias + " · " + s["name"], total)
            for line, cells in records:
                size += 1
                total += 1
                if total > MAX_INPUT:
                    raise ValueError(f"本计划输入总计超过 {MAX_INPUT} 行，请按业务范围拆分")
                if cells[date].strip() not in dates:
                    raise ValueError(
                        f"{alias} 第 {line} 行报告日不符。请仅保留 {plan['date']} 的数据，日期用 YYYY-MM-DD 或 YYYYMMDD"
                    )
                group = [cells[i].strip() for i in dims]
                if not all(group) or any(len(k) > 128 for k in group):
                    raise ValueError(
                        f"{alias} 第 {line} 行机构、币种或扩展维度为空或超过 128 字，不允许把未知值合并"
                    )
                matched = {}
                for key, op, idx, condition, allowed, unit in definitions:
                    stat = metrics[key]
                    if condition is not None and cells[condition].strip() not in allowed:
                        stat["skipped"] += 1
                        continue
                    count += 1
                    if count > MAX_VALUES:
                        raise ValueError(f"参与计算的指标明细超过 {MAX_VALUES} 项，请按指标组拆分")
                    amount = Decimal(1) if op == "计数" else numeric(cells[idx].strip())
                    if amount is None or (
                        unit == "笔" and (amount < 0 or amount != amount.to_integral_value())
                    ):
                        stat["invalid"] += 1
                        matched[key] = None
                    else:
                        matched[key] = text(amount * UNITS_ALL[unit])
                    stat["matched"] += 1
                if not matched:
                    excluded += 1
                if line <= held.get(alias, 0):
                    skipped += 1
                    if skipped % 1500 == 0:
                        progress("归集 " + alias + " · " + s["name"], total)
                    continue
                rows.append((alias, line, dump(group), dump(cells), dump(matched)))
                if len(rows) >= 1500:
                    db.executemany("INSERT INTO raw VALUES(?,?,?,?,?)", rows)
                    rows = []
                    db.commit()
                    progress("归集 " + alias + " · " + s["name"], total)
            db.executemany("INSERT INTO raw VALUES(?,?,?,?,?)", rows)
            db.commit()
            profiles[alias] = dict(rows=size, excluded=excluded)
    progress("建立分组和原行索引", total)
    db.execute("DROP INDEX IF EXISTS raw_by_group")
    db.execute("CREATE INDEX raw_by_group ON raw(g,src,line)")
    return total, profiles, metrics


def aggregate(members, metrics):
    sums = Counter()
    counts = Counter()
    invalid = Counter()
    population = 0
    for row in members:
        if row["matched"] is None:
            continue
        population += 1
        for key, value in json.loads(row["matched"]).items():
            counts[key] += 1
            if value is None:
                invalid[key] += 1
            else:
                sums[key] += Decimal(value)
    details = {}
    for key, m in metrics.items():
        exception = ""
        if not counts[key]:
            exception = "无匹配"
        elif invalid[key]:
            exception = "数值无效"
        elif m["op"] == "单值" and counts[key] != 1:
            exception = "单值重复"
        details[key] = dict(
            count=counts[key],
            invalid=invalid[key],
            issue=exception,
            value=None if exception else text(sums[key]),
        )
    return details, population


def compare(rule, totals, missing):
    left, right = rule["terms"]
    invalid = {key: totals[key]["issue"] for _, key in left + right if totals[key]["issue"]}

    def evaluate(side):
        if any(k in invalid for _, k in side):
            return None
        return sum(Decimal(totals[k]["value"]) * sign for sign, k in side)

    a, b = evaluate(left), evaluate(right)
    if missing:
        return None, None, None, "复测缺组", "上轮分组本轮已整体缺失，未假定差异已消除"
    if invalid:
        failure = next(x for x in ("数值无效", "单值重复", "无匹配") if x in invalid.values())
        return text(a), text(b), None, failure, " · ".join(k + " " + v for k, v in invalid.items())
    difference = a - b
    threshold = Decimal(rule["tolerance"])
    ok = {"=": abs(difference) <= threshold, "<=": difference <= threshold, ">=": difference >= -threshold}[
        rule["operator"]
    ]
    return text(a), text(b), text(difference), "通过" if ok else "超出容差", ""


def _change(prior, bad):
    if not prior:
        return "新增异常" if bad else "新增通过"
    if prior["flag"]:
        return "持续异常" if bad else "本轮消除"
    if bad:
        return "复发" if prior["ever"] else "本轮新增"
    return "保持通过"


def check(db, plan, total, progress, prior):
    rules = plan["rules"]
    metrics = {m["id"]: m for m in plan["metrics"]}
    changes = Counter()
    reasons = Counter()
    counts = [dict(checked=0, failed=0, skipped=0, peak=None) for _ in rules]
    previous = 0
    stream = "SELECT g,matched FROM raw ORDER BY g"
    if prior:
        db.execute("ATTACH DATABASE ? AS prev", (prior.as_uri() + "?mode=ro&immutable=1",))
        previous = db.execute("SELECT COUNT(*) FROM prev.buckets").fetchone()[0]
        # Carry missing groups forward so another retest cannot make vanishing keys appear resolved.
        stream = "SELECT g,matched FROM raw UNION ALL SELECT g,NULL FROM prev.buckets ORDER BY g"
    groups = affected = gaps = issues = blockers = 0
    progress("执行跨表勾稽", total)
    for group, members in groupby(db.execute(stream), lambda r: r["g"]):
        groups += 1
        if groups > MAX_KEYS or groups * len(rules) > MAX_CHECKS:
            raise ValueError(f"超出 {MAX_KEYS} 个维度组或 {MAX_CHECKS} 次关系核对，请按机构或规则拆分")
        details, n = aggregate(members, metrics)
        gaps += int(not n)
        db.execute("INSERT INTO buckets VALUES(?,?,?)", (group, dump(details), int(not n)))
        previous_checks = (
            {r["rule"]: r for r in db.execute("SELECT * FROM prev.checks WHERE g=?", (group,))}
            if prior
            else {}
        )
        dirty = False
        new = []
        for r, c in zip(rules, counts, strict=True):
            left, right, delta, reason, problem = compare(r, details, not n)
            flag = int(reason != "通过")
            old = previous_checks.get(r["id"])
            before = dump({k: old[k] for k in ("lv", "rv", "delta", "reason", "problem")}) if old else ""
            change = _change(old, flag) if prior else ("初检异常" if flag else "初检通过")
            changes[change] += 1
            reasons[reason] += 1
            c["checked"] += 1
            c["failed"] += flag
            if delta is not None and (c["peak"] is None or abs(Decimal(delta)) > Decimal(c["peak"])):
                c["peak"] = text(abs(Decimal(delta)))
            if flag:
                issues += 1
                blockers += int(r["level"] == "阻断")
                dirty = True
            new.append(
                (
                    group,
                    r["id"],
                    left,
                    right,
                    delta,
                    reason,
                    problem,
                    flag,
                    change,
                    before,
                    int(bool(flag or (old and old["ever"]))),
                )
            )
        db.executemany("INSERT INTO checks VALUES(?,?,?,?,?,?,?,?,?,?,?)", new)
        affected += dirty
        if groups % 500 == 0:
            progress(f"执行跨表勾稽 · {groups:,} 组", total)
    if not groups:
        raise ValueError("没有可核验的分组")
    db.execute("CREATE INDEX IF NOT EXISTS checked_by_issue ON checks(flag DESC,rule,g)")
    db.execute("CREATE INDEX IF NOT EXISTS checked_by_rule ON checks(rule,flag DESC,g)")
    db.commit()
    return dict(
        rows=total,
        groups=groups,
        checks=groups * len(rules),
        bad=affected,
        issues=issues,
        blockers=blockers,
        unchecked=sum(not x["checked"] for x in counts),
        counts=counts,
        changes=changes,
        reasons=reasons,
        coverage=dict(priorRows=previous, missing=gaps, covered=bool(prior and not gaps)),
    )


def execute(path, service, project, cfg, progress, prior):
    # ATTACH below uses a read-only URI. Some SQLite builds ignore URI parameters
    # unless the primary connection explicitly enables them as well.
    with localcontext() as ctx, closing(sqlite3.connect(path.resolve().as_uri(), uri=True)) as db:
        ctx.prec = 64
        db.row_factory = sqlite3.Row
        db.executescript(SCHEMA)
        db.execute("DELETE FROM buckets")
        db.execute("DELETE FROM checks")
        db.execute("DROP INDEX IF EXISTS checked_by_issue")
        db.execute("DROP INDEX IF EXISTS checked_by_rule")
        total, profiles, metrics = ingest(db, service, project, cfg, progress)
        result = check(db, cfg["plan"], total, progress, prior)
        db.commit()
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.execute("PRAGMA journal_mode=DELETE")
        return result | dict(profiles=profiles, metrics=metrics)
