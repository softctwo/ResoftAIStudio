"""Follow every affected key from dispatch through intervening tests, once per key per group."""

from __future__ import annotations

from contextlib import closing
import json
import sqlite3
from . import govern_evidence as proof, quality_evidence as evidence
from .interview_form import digest
from . import rule_conditions

# A connection-private temporary file keeps identity sets off the Python heap.
# NULL keys are individually visible and cannot pass. No raw records are copied.
SCHEMA = """
PRAGMA temp_store=FILE;
PRAGMA cache_size=-12288;
PRAGMA journal_mode=OFF;
PRAGMA synchronous=OFF;
CREATE TABLE groupset(
    code TEXT PRIMARY KEY,rule TEXT,unit TEXT,start INTEGER,skip TEXT,
    UNIQUE(rule,unit)
);
CREATE TABLE cohort(code TEXT,k TEXT,rev INTEGER,line INTEGER,UNIQUE(code,k));
"""


def _source(db, service, row):
    path = evidence.path_for(service, row)
    db.execute("ATTACH DATABASE ? AS source", (path.as_uri() + "?mode=ro&immutable=1",))
    db.execute("PRAGMA source.cache_size=-12288")


def _capture(db, service, r, cfg, dimension, rules):
    _source(db, service, r)
    unit = proof.dimension(cfg, dimension)
    revision = r["revision"]
    with db:
        db.execute(
            f"""INSERT INTO cohort(code,k,rev,line)
          SELECT g.code,r.k,?,h.line FROM source.hits h JOIN source.records r ON r.line=h.line
          JOIN groupset g ON g.rule=h.rule AND g.unit={unit} AND g.start<=?
          WHERE h.rule IN ({",".join("?" for _ in rules)}) AND h.line IS NOT NULL
          ON CONFLICT(code,k) DO NOTHING""",
            (revision, revision, *rules),
        )
    db.execute("DETACH DATABASE source")


def _current(db, service, current, cfg, field, rows):
    _source(db, service, current)
    db.execute("PRAGMA query_only=ON")
    unit = proof.dimension(cfg, field)
    db.create_function("not_applicable", 2, rule_conditions.by_row(cfg["plan"]["rules"], cfg["headers"]))
    for code, revision, line, old_key, new_line, triggered, moved, skip, value, inactive in db.execute(f"""
       SELECT c.code,c.rev,c.line,c.k IS NOT NULL,r.line,x.rule,
          CASE WHEN r.k IS NULL THEN 0 ELSE {unit}!=g.unit END,g.skip,
          CASE WHEN g.skip IS NOT NULL THEN json_extract(r.raw,g.skip) END,not_applicable(g.rule,r.raw)
       FROM cohort c JOIN groupset g ON g.code=c.code
       LEFT JOIN source.records r ON r.k=c.k AND r.k IS NOT NULL
       LEFT JOIN source.hits x ON x.line=r.line AND x.rule=g.rule
       ORDER BY c.rowid"""):
        row = rows[code]
        if not old_key:
            reason = "unknown"
        elif not new_line:
            reason = "missing"
        elif triggered:
            reason = "persisting"
        elif inactive or (skip and not (value or "").strip()):
            reason = "skipped"
        else:
            reason = "passed"
        row["total"] += 1
        row["counts"][reason] += 1
        if moved:
            row["counts"]["moved"] += 1
        if revision > row["revision"]:
            row["added"] += 1
        if reason != "passed" and len(row["examples"]) < 8:
            row["examples"].append(
                dict(
                    original=line,
                    round=revision,
                    current=new_line,
                    reason=reason,
                    moved=bool(moved),
                    **({"condition": inactive} if inactive else {}),
                )
            )


def _finish(r, t, chain, refs, detail):
    flags = []
    if r["revision"] == r["latest"]:
        flags.append("尚未提交后续复测")
        r["total"] = t["initial"]
    elif r["total"] - r["added"] != t["initial"]:
        raise ValueError("原分派范围与底稿不符，暂停核验")
    elif r["total"] != r["counts"]["passed"]:
        flags.append("整改期间的异常业务键未全部通过")
    if not chain:
        flags.append(detail or "测试序列缺失业务键、存在重复、缺行或跳过旧异常")
    if r["live"]:
        flags.append("本轮同组仍有异常")
    r.update(blocks=flags, eligible=not flags, rounds=sum(v >= r["revision"] for v in refs))
    r["digest"] = digest(
        [[(v, sha) for v, sha in refs.items() if v >= r["revision"]], t["code"], t["version"], r]
    )


def reconcile(service, db, now, field, items):
    """Batch and individual reviews derive exactly the same item digest and examples."""
    cfg = json.loads(now["config"])
    keys = {t["code"]: t for t in items}
    current = now["revision"]
    rules = {v["id"]: v for v in cfg["plan"]["rules"]}
    selected = sorted({t["rule"] for t in items})
    summary = json.loads(now["summary"])
    detail = rule_conditions.barrier(cfg["plan"], summary)
    chain = summary["coverage"]["chain"] and not detail
    refs = {}
    results = {}
    with closing(sqlite3.connect("", uri=True)) as tmp:
        tmp.executescript(SCHEMA)
        with tmp:
            for code, t in keys.items():
                v = rules[t["rule"]]
                path = f"$[{cfg['headers'].index(v['field'])}]" if v["skipBlank"] else None
                tmp.execute(
                    "INSERT INTO groupset VALUES(?,?,?,?,?)",
                    (code, t["rule"], t["unit"], t["sequence"], path),
                )
                results[code] = dict(
                    base=t["anchor"],
                    revision=t["sequence"],
                    initial=t["initial"],
                    total=0,
                    added=0,
                    live=t["current"],
                    run=now["id"],
                    latest=current,
                    counts=dict(unknown=0, missing=0, skipped=0, persisting=0, passed=0, moved=0),
                    examples=[],
                )
        editions = db.execute(
            """SELECT * FROM quality_runs WHERE project=? AND family=? AND state='ready' AND
            revision BETWEEN ? AND ? ORDER BY revision""",
            (now["project"], now["family"], min(t["sequence"] for t in items), current),
        )
        starts = {}
        for run in editions:
            old = json.loads(run["config"])
            if old["plan"] != cfg["plan"]:
                raise ValueError("测试序列包含不同的规则口径，暂停核验")
            rev = run["revision"]
            refs[rev] = run["sha"]
            starts[rev] = run["id"]
            if rev != current:
                _capture(tmp, service, run, old, field, selected)
        if starts.get(current) != now["id"] or any(starts.get(t["sequence"]) != t["anchor"] for t in items):
            raise ValueError("分组与底稿轮次不符，暂停核验")
        _current(tmp, service, now, cfg, field, results)
    for code, t in keys.items():
        _finish(results[code], t, chain, refs, detail)
    return results
