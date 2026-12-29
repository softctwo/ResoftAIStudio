"""Bounded single-table audit. Exact text keys, Decimal amounts, no user SQL or user regex."""

from __future__ import annotations

import json
import re
import sqlite3
import time
from contextlib import closing
from .data_enhanced import validate_rules
from . import quality_population as population
from . import rule_conditions as conditions
from . import volume_limits
from .etl_runtime import dump
from .reconciliation import required
from .workbench import checked

MAX_FINDINGS = volume_limits.quality_findings()
MAX_RULES = 96
STATUS = (
    "首次检出",
    "新增",
    "持续",
    "复发",
    "未对齐",
    "本轮未检出",
    "本轮跳过",
    conditions.OUT,
    conditions.EXEMPT,
    conditions.UNKNOWN,
    "缺行",
    "上轮未对齐",
)
UNIQUE = {"unique", "unique_with"}
SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA temp_store=FILE;
PRAGMA cache_size=-24576;
CREATE TABLE IF NOT EXISTS records(line INTEGER PRIMARY KEY, k TEXT, raw TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS hits(rule TEXT, line INTEGER, actual TEXT, reason TEXT, change TEXT, prior INTEGER);
CREATE TABLE IF NOT EXISTS dup(k TEXT PRIMARY KEY) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS seen(rule TEXT NOT NULL,k TEXT NOT NULL,PRIMARY KEY(rule,k)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS checkpoint(
  id INTEGER PRIMARY KEY CHECK(id=1), phase TEXT NOT NULL, line INTEGER NOT NULL,
  total INTEGER NOT NULL, amount INTEGER NOT NULL, skipped TEXT NOT NULL, extra TEXT NOT NULL
);
"""


def normalize(raw, headers):
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_RULES:
        raise ValueError(f"每次测试需配置 1 至 {MAX_RULES} 条规则")
    rules = []
    for i, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise ValueError("规则格式有误")
        obj = {
            k: checked(item.get(k, ""), size)
            for k, size in (("id", 40), ("field", 64), ("check", 32), ("arg", 256), ("message", 200))
        }
        if not re.fullmatch(r"[\w.-]{1,40}", obj["id"]):
            raise ValueError(f"第 {i} 条规则编号限文字、数字、点、下划线和短横线")
        if item.get("level", "阻断") not in ("阻断", "提示"):
            raise ValueError("请选择规则级别")
        obj["level"] = item.get("level", "阻断")
        if type(item.get("skipBlank", False)) is not bool:
            raise ValueError(f"规则 {obj['id']} 空值策略无效")
        obj["skipBlank"] = item.get("skipBlank") is True
        if obj["skipBlank"] and obj["check"] in {"required", "blank", *conditions.CONDITIONAL, *UNIQUE}:
            raise ValueError(f"规则 {obj['id']} 为必填、禁填或唯一性检查，不应跳过空值")
        rules.append(obj)
    if len({r["id"].casefold() for r in rules}) != len(rules):
        raise ValueError("规则编号重复，不区分大小写")
    validate_rules(rules, [dict.fromkeys(headers, "")])
    return rules


def prepare(raw, headers):
    if not isinstance(raw, dict):
        raise ValueError("请配置测试计划")
    keys = raw.get("keys", [])
    if not isinstance(keys, list) or len(keys) > 8:
        raise ValueError("业务键最多选 8 列")
    keys = [checked(k, 128) for k in keys]
    if len(keys) != len(set(keys)) or not set(keys) <= set(headers):
        raise ValueError("业务键缺失或重复，请核对表头")
    kind = raw.get("kind", "test")
    if kind not in ("test", "compliance"):
        raise ValueError("请选择数据测试或合规校验")
    result = dict(
        name=required(raw.get("name", ""), 90, "请填写测试计划名称"),
        kind=kind,
        keys=keys,
        scope=checked(raw.get("scope", ""), 240),
        rules=normalize(raw.get("rules"), headers),
    )
    bounds = population.normalize(raw.get("population"), headers)
    if bounds:
        result["population"] = bounds
    return result


def _dedupe(db, headers, rules, progress, count):
    for rule in rules:
        if rule["check"] not in UNIQUE:
            continue
        cols = [rule["field"]] + (rule["arg"].split("|") if rule["check"] == "unique_with" else [])
        # Only integer offsets enter the query. CSV headers and criteria are bound as data.
        indexes = ",".join(f"json_extract(raw,'$[{headers.index(c)}]')" for c in cols)
        progress("核对唯一性 · " + rule["id"], count)
        left = MAX_FINDINGS - db.execute("SELECT count(*) FROM hits").fetchone()[0]
        db.execute(
            f"""INSERT INTO hits(rule,line,actual,reason,change)
           SELECT ?,line,substr(json_array({indexes}),1,600),'组合出现 '||n||' 次','首次检出'
           FROM (SELECT line,raw,count(*) OVER (PARTITION BY {indexes}) n FROM records) WHERE n>1 LIMIT ?""",
            (rule["id"], left + 1),
        )
        if db.execute("SELECT changes()").fetchone()[0] > left:
            raise ValueError(f"异常超过 {MAX_FINDINGS} 项，请按业务域或测试主题拆分规则后重跑")


def _align(db, previous, prior, keys, total, unknown):
    """Only one-to-one complete identities can be compared or confirmed in bulk."""
    report = dict(
        prior=prior.get("issues", 0),
        priorRows=prior.get("rows", 0),
        added=0,
        removed=0,
        unknown=unknown,
        priorUnknown=prior.get("coverage", {}).get("unknown", 0),
        covered=False,
    )
    if previous is not None:
        db.execute("ATTACH DATABASE ? AS old", (previous.resolve().as_uri() + "?mode=ro&immutable=1",))
        if keys:
            for k, left, right in (("added", "main", "old"), ("removed", "old", "main")):
                report[k] = db.execute(f"""SELECT count(*) FROM {left}.records x WHERE x.k IS NOT NULL
                   AND NOT EXISTS(SELECT 1 FROM {right}.records y WHERE y.k=x.k)""").fetchone()[0]
            report["covered"] = bool(
                prior.get("rows")
                and not report["unknown"]
                and not report["priorUnknown"]
                and not report["removed"]
                and prior.get("coverage", {}).get("keyChain", prior.get("coverage", {}).get("chain", False))
            )
            db.executescript("""
                INSERT INTO seen SELECT rule,k FROM old.seen;
                CREATE TEMP TABLE updates AS
                  SELECT v.rowid seq,
                    CASE WHEN r.k IS NULL OR r.k IN (SELECT k FROM old.dup) THEN '未对齐'
                         WHEN h.line IS NOT NULL THEN '持续'
                         WHEN s.k IS NOT NULL THEN '复发'
                         ELSE '新增' END state, p.line previous
                  FROM hits v JOIN records r ON r.line=v.line
                  LEFT JOIN old.records p ON p.k=r.k
                  LEFT JOIN old.hits h ON h.line=p.line AND h.rule=v.rule
                  LEFT JOIN old.seen s ON s.rule=v.rule AND s.k=r.k;
                UPDATE hits SET change=u.state,prior=u.previous FROM updates u WHERE u.seq=hits.rowid;
                DROP TABLE updates;
                INSERT INTO hits(rule,line,actual,reason,change,prior)
                SELECT o.rule,NULL,o.actual,o.reason,
                CASE WHEN p.k IS NULL THEN '上轮未对齐' WHEN p.k IN (SELECT k FROM dup) THEN '未对齐'
                   WHEN r.k IS NULL THEN '缺行' ELSE recheck(o.rule,r.raw) END,o.line
                FROM old.hits o JOIN old.records p ON p.line=o.line
                LEFT JOIN records r ON r.k=p.k
                LEFT JOIN hits h ON h.line=r.line AND h.rule=o.rule WHERE o.line IS NOT NULL AND h.line IS NULL;
            """)
        else:
            db.execute("UPDATE hits SET change='未对齐'")
            db.execute("""INSERT INTO hits(rule,line,actual,reason,change,prior)
              SELECT rule,NULL,actual,reason,'上轮未对齐',line FROM old.hits WHERE line IS NOT NULL""")
    report["skipped"] = db.execute("SELECT count(*) FROM hits WHERE change='本轮跳过'").fetchone()[0]
    if report["skipped"]:
        report["covered"] = False
    report["chain"] = report["covered"] if previous else bool(keys and total and not unknown)
    if keys:
        db.execute("""INSERT OR IGNORE INTO seen SELECT h.rule,r.k FROM hits h JOIN records r ON r.line=h.line
            WHERE r.k IS NOT NULL""")
    return report


def _mark(db, phase, line, total, amount, skipped, extra):
    db.execute(
        """INSERT INTO checkpoint(id,phase,line,total,amount,skipped,extra) VALUES(1,?,?,?,?,?,?)
           ON CONFLICT(id) DO UPDATE SET phase=excluded.phase,line=excluded.line,total=excluded.total,
           amount=excluded.amount,skipped=excluded.skipped,extra=excluded.extra""",
        (phase, line, total, amount, dump(skipped), dump(extra)),
    )
    db.commit()


def _load(db):
    row = db.execute("SELECT phase,line,total,amount,skipped,extra FROM checkpoint WHERE id=1").fetchone()
    if not row:
        return None
    return dict(
        phase=row[0],
        line=row[1],
        total=row[2],
        amount=row[3],
        skipped=json.loads(row[4]),
        extra=json.loads(row[5]),
    )


def _restore_keys(db, headers, keys):
    if not keys:
        db.execute("UPDATE records SET k=NULL")
        return
    columns = [headers.index(k) for k in keys]
    updates = []
    for line, raw in db.execute("SELECT line,raw FROM records"):
        cells = json.loads(raw)
        identity = [cells[n] for n in columns]
        key = dump(identity) if identity and all(v.strip() for v in identity) else None
        updates.append((key, line))
        if len(updates) >= 1500:
            db.executemany("UPDATE records SET k=? WHERE line=?", updates)
            updates.clear()
    if updates:
        db.executemany("UPDATE records SET k=? WHERE line=?", updates)


def _reset_derived(db, rules):
    db.execute("DROP INDEX IF EXISTS record_tmp")
    db.execute("DROP INDEX IF EXISTS record_key")
    db.execute("DROP INDEX IF EXISTS lookup")
    db.execute("DROP INDEX IF EXISTS by_rule")
    db.execute("DROP TABLE IF EXISTS condition_holds")
    db.execute("DELETE FROM dup")
    db.execute("DELETE FROM seen")
    unique = [r["id"] for r in rules if r["check"] in UNIQUE]
    if unique:
        db.execute(f"DELETE FROM hits WHERE rule IN ({','.join('?' * len(unique))})", unique)
    db.execute("DELETE FROM hits WHERE line IS NULL")
    db.execute("UPDATE hits SET change='首次检出', prior=NULL")


def _seal(db):
    db.commit()
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    db.execute("PRAGMA journal_mode=DELETE")


def execute(
    path, headers, records, plan, progress, previous=None, prior=None, day="", expected="", locations=None
):
    rules = normalize(plan["rules"], headers)
    keys = plan["keys"]
    checks = validate_rules(rules, [dict.fromkeys(headers, "")])
    scope = conditions.Coverage(rules, headers)
    individual = [
        (r["id"], r["field"], r["skipBlank"], f, conditions.condition(r))
        for r, f in zip(rules, checks, strict=True)
        if r["check"] not in UNIQUE
    ]
    skipped = dict.fromkeys((r["id"] for r in rules), 0)
    columns = [headers.index(k) for k in keys]
    total = 0
    amount = 0
    last = time.monotonic()
    step = "创建测试底稿"
    error = None
    seen_line = 0
    saved_population = None

    def interrupt():
        nonlocal last, error
        if time.monotonic() - last > 0.55:
            last = time.monotonic()
            try:
                progress(step, total)
            except Exception as exc:
                error = exc
                return 1
        return 0

    def extra():
        return dict(
            conditions=list(scope.stats.values()) if scope.stats else [],
            population=guard.summary() if guard else saved_population,
        )

    with closing(sqlite3.connect(path.resolve().as_uri(), uri=True)) as db:
        db.executescript(SCHEMA)
        if locations is not None:
            locations.bind(db)
        db.set_progress_handler(interrupt, 50000)
        mark = _load(db)
        resume_until = mark["line"] if mark and mark["phase"] == "scan" else 0
        scanned = bool(mark and mark["phase"] == "scanned")
        if mark:
            total = mark["total"]
            amount = mark["amount"]
            skipped = mark["skipped"]
            seen_line = mark["line"]
            saved_population = mark["extra"].get("population")
            held = {item["id"]: item for item in mark["extra"].get("conditions") or []}
            for rid, stats in scope.stats.items():
                if rid in held:
                    stats.update(held[rid])
        guard = None
        if plan.get("population") and not scanned:
            guard = population.Population(headers, plan["population"], day)

            def note(line):
                nonlocal seen_line
                seen_line = line

            records = guard.rows(records, db, progress, resume_until, note)
        step = "逐行执行规则"
        buffer = []
        hits = []

        def flush():
            nonlocal seen_line
            if buffer:
                seen_line = max(seen_line, buffer[-1][0])
            db.executemany("INSERT INTO records VALUES(?,?,?)", buffer)
            db.executemany(
                "INSERT INTO hits(rule,line,actual,reason,change) VALUES(?,?,?,?,'首次检出')", hits
            )
            buffer.clear()
            hits.clear()
            if guard:
                guard.stash(db)
            _mark(db, "scan", seen_line, total, amount, skipped, extra())

        try:
            if not scanned:
                for line, cells in records:
                    if resume_until and line <= resume_until:
                        continue
                    seen_line = line
                    total += 1
                    if not total % 4000:
                        progress(step, total)
                    row = dict(zip(headers, cells, strict=True))
                    identity = [cells[n] for n in columns]
                    if sum(map(len, identity)) > 2000:
                        raise ValueError(f"第 {line} 行业务键超过 2000 字，请核实列对应")
                    key = dump(identity) if identity and all(v.strip() for v in identity) else None
                    buffer.append((line, key, dump(cells)))
                    for rid, field, optional, test, trigger in individual:
                        value = row[field]
                        if (trigger and scope.skip(rid, trigger, row, line)) or (optional and not value.strip()):
                            skipped[rid] += 1
                            continue
                        good, why = test(total - 1, row)
                        if not good:
                            amount += 1
                            if amount > MAX_FINDINGS:
                                raise ValueError(f"异常超过 {MAX_FINDINGS} 项，请缩小范围后重跑")
                            hits.append((rid, line, value[:600], why[:600]))
                    if len(buffer) >= 1500 or len(hits) >= 4000:
                        flush()
                flush()
                if guard:
                    guard.stash(db)
                if guard and expected and population.proof(guard.summary()) != expected:
                    raise ValueError("实际范围与预检摘要不符，请核实材料")
                if not total:
                    raise ValueError("缺少有效记录")
                _mark(db, "scanned", seen_line, total, amount, skipped, extra())
            elif not total:
                raise ValueError("缺少有效记录")
            step = "检查业务键覆盖"
            progress(step, total)
            _reset_derived(db, rules)
            _restore_keys(db, headers, keys)
            if keys:
                db.execute("CREATE INDEX record_tmp ON records(k) WHERE k IS NOT NULL")
                db.execute(
                    "INSERT INTO dup SELECT k FROM records WHERE k IS NOT NULL GROUP BY k HAVING count(*)>1"
                )
                db.execute("UPDATE records SET k=NULL WHERE k IN (SELECT k FROM dup)")
                db.execute("DROP INDEX record_tmp")
                db.execute("CREATE UNIQUE INDEX record_key ON records(k) WHERE k IS NOT NULL")
            unknown = db.execute("SELECT count(*) FROM records WHERE k IS NULL").fetchone()[0]
            step = "核对唯一键"
            _dedupe(db, headers, rules, progress, total)
            db.execute("CREATE UNIQUE INDEX lookup ON hits(line,rule)")
            step = "对照上轮异常"
            progress(step, total)
            optionals = {r["id"]: headers.index(r["field"]) for r in rules if r["skipBlank"]}
            db.create_function(
                "recheck",
                2,
                lambda rule, raw: "本轮跳过"
                if rule in optionals and not json.loads(raw)[optionals[rule]].strip()
                else scope.evaluate(rule, raw) or "本轮未检出",
            )
            coverage = _align(db, previous, prior or {}, keys, total, unknown)
            scope.hold(db, coverage, bool(previous and keys))
            step = "整理规则证据"
            progress(step, total)
            db.execute("CREATE INDEX by_rule ON hits(rule,change)")
            amounts = dict(db.execute("SELECT rule,count(*) FROM hits WHERE line IS NOT NULL GROUP BY rule"))
            bad = db.execute("SELECT count(distinct line) FROM hits WHERE line IS NOT NULL").fetchone()[0]
            findings = sum(amounts.values())
            summary = [
                dict(
                    id=r["id"],
                    checked=total - skipped[r["id"]],
                    skipped=skipped[r["id"]],
                    failed=amounts.get(r["id"], 0),
                )
                for r in rules
            ]
            unchecked = sum(
                1 for item in summary if not item["checked"] or scope.stats.get(item["id"], {}).get("unknown")
            )
            blockers = sum(amounts.get(r["id"], 0) for r in rules if r["level"] == "阻断")
            changes = dict(db.execute("SELECT change,count(*) FROM hits GROUP BY change"))
            _seal(db)
            population_stats = guard.summary() if guard else saved_population
            return dict(
                rows=total,
                issues=findings,
                bad=bad,
                clean=total - bad,
                blockers=blockers,
                unchecked=unchecked,
                coverage=coverage,
                counts=summary,
                changes=changes,
                evaluated=sum(s["checked"] for s in summary),
                **({"conditions": list(scope.stats.values())} if scope.stats else {}),
                **({"population": population_stats} if population_stats else {}),
            )
        except sqlite3.OperationalError:
            if error:
                raise error
            raise
