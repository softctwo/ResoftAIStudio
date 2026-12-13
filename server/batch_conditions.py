"""Keep reconciliation separate from row-level applicability and historic retests."""

from __future__ import annotations
from contextlib import closing
import json
import sqlite3

from . import rule_conditions as conditions

MANUAL = "需逐笔依据"
BLOCKED = "条件待核"

# A batch has at most 50 rules. Two integer masks preserve exact line coverage without
# duplicating raw customer fields per condition or retaining the source in memory.
TABLES = """
CREATE TABLE trigger_rows(line INTEGER PRIMARY KEY,active INTEGER NOT NULL,unknown INTEGER NOT NULL,exempt INTEGER NOT NULL);
CREATE TABLE trigger_history(
 rule TEXT,k TEXT,origin INTEGER,original INTEGER,certain INTEGER,
 PRIMARY KEY(rule,k)) WITHOUT ROWID;
CREATE TABLE trigger_pending(
 rule TEXT,k TEXT,origin INTEGER,original INTEGER,line INTEGER,reason TEXT,
 PRIMARY KEY(rule,k)) WITHOUT ROWID;
"""


def applicable(cfg):
    return [r for r in cfg["rules"] if r["check"] in conditions.CONDITIONAL]


def status(cfg, summary):
    if not applicable(cfg):
        return ""
    if not summary.get("conditions"):
        return "block"
    manual = False
    for s in summary["conditions"]:
        if s["unknown"] or not s["triggered"] or s["holds"] > s["manual"]:
            return "block"
        manual |= bool(s["manual"])
    return "explain" if manual else "ok"


def note(summary):
    rows = summary.get("conditions")
    if not rows:
        return "旧版缺少触发范围。请按原口径复测后再核验。"
    zero = sum(not s["triggered"] for s in rows)
    unknown = sum(s["unknown"] for s in rows)
    holds = sum(s["holds"] for s in rows)
    manual = sum(s["manual"] for s in rows)
    triggered = sum(s["triggered"] for s in rows)
    message = (
        f"实际触发 {triggered:,} 项，零触发 {zero} 条规则，触发值待核 {unknown:,} 项，历史未重验 {holds:,} 项"
    )
    if exempt := sum(s.get("exempt", 0) for s in rows):
        message += f"，符合例外 {exempt:,} 项"
    if manual:
        message += f"。其中 {manual:,} 项缺少唯一逐笔依据，须核实明细及审批，附说明签收"
    return message


class Coverage(conditions.Coverage):
    def __init__(self, db, cfg):
        super().__init__(applicable(cfg), [])
        self.cfg = cfg
        self.bits = {r["id"]: 1 << i for i, r in enumerate(self.rules)}
        self.tests = {r["id"]: conditions.condition(r) for r in self.rules}
        self.buffer = []
        if self.rules:
            db.executescript(TABLES)

    def evaluate_line(self, line, record):
        active = unknown = exempt = 0
        for rid, fn in self.tests.items():
            before = self.stats[rid]["unknown"]
            excluded = self.stats[rid]["exempt"]
            if not self.skip(rid, fn, record, line):
                active |= self.bits[rid]
            elif before != self.stats[rid]["unknown"]:
                unknown |= self.bits[rid]
            elif excluded != self.stats[rid]["exempt"]:
                exempt |= self.bits[rid]
        self.buffer.append((line, active, unknown, exempt))
        return active

    def flush(self, db):
        if self.buffer:
            db.executemany("INSERT INTO trigger_rows VALUES(?,?,?,?)", self.buffer)
            self.buffer.clear()

    def remember(self, db, reader, revision):
        # A group is not a business key. Never silently certify group substitutions.
        for rid in self.bits:
            db.executemany(
                """INSERT INTO trigger_history VALUES(?,?,?,?,?)
                ON CONFLICT(rule,k) DO UPDATE SET certain=min(trigger_history.certain,excluded.certain)""",
                reader.execute(
                    """SELECT c.rule,c.k,?,min(c.line),min(r.lc=1 AND NOT a.miss AND ?)
                 FROM checks c JOIN results r ON r.k=c.k JOIN raw a ON a.side=0 AND a.line=c.line
                 WHERE c.rule=? GROUP BY c.rule,c.k""",
                    (revision, self.cfg["mode"] == "detail", rid),
                ),
            )

    def reconcile(self, db, previous, revision, legacy):
        if not self.rules:
            return {}
        if previous:
            if db.execute(
                "SELECT 1 FROM prev.sqlite_master WHERE type='table' AND name='trigger_history'"
            ).fetchone():
                db.execute("INSERT INTO trigger_history SELECT * FROM prev.trigger_history")
            else:
                # Only the first upgrade needs to read pre-coverage ancestors, all SHA-verified.
                for n, path in legacy():
                    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as reader:
                        self.remember(db, reader, n)
        for rid, mask in self.bits.items():
            s = self.stats[rid]
            db.execute(
                """INSERT INTO trigger_pending
            SELECT * FROM (
              SELECT h.rule,h.k,h.origin,h.original,
                CASE WHEN r.lc=1 THEN a.line END current_line,
                CASE WHEN r.lc IS NULL OR r.lc=0 THEN '本次缺行'
                     WHEN a.miss THEN '本次空键'
                     WHEN r.lc>1 THEN CASE WHEN NOT EXISTS(
                         SELECT 1 FROM raw x JOIN trigger_rows y ON y.line=x.line
                         WHERE x.k=h.k AND x.side=0 AND (y.active & ?)<>0
                       ) THEN '无对应触发记录' ELSE ? END
                     WHEN (t.unknown & ?)<>0 THEN ?
                     WHEN (t.exempt & ?)<>0 THEN ?
                     WHEN (t.active & ?)=0 THEN ?
                     WHEN h.certain=0 THEN ? END gap
              FROM trigger_history h LEFT JOIN results r ON r.k=h.k
              LEFT JOIN raw a ON a.side=0 AND a.line=r.ll
              LEFT JOIN trigger_rows t ON t.line=a.line
              WHERE h.rule=?
            ) WHERE gap IS NOT NULL""",
                (
                    mask,
                    MANUAL,
                    mask,
                    conditions.UNKNOWN,
                    mask,
                    conditions.EXEMPT,
                    mask,
                    conditions.OUT,
                    MANUAL,
                    rid,
                ),
            )
            s["holds"] = db.execute("SELECT changes()").fetchone()[0]
            s["reasons"] = dict(
                db.execute("SELECT reason,count(*) FROM trigger_pending WHERE rule=? GROUP BY reason", (rid,))
            )
            s["manual"] = s["reasons"].get(MANUAL, 0)
            s["pending"] = [
                dict(origin=n, original=old, line=line, reason=reason)
                for n, old, line, reason in db.execute(
                    "SELECT origin,original,line,reason FROM trigger_pending WHERE rule=? ORDER BY k LIMIT 8",
                    (rid,),
                )
            ]
        self.remember(db, db, revision)
        if any(s["holds"] for s in self.stats.values()):
            db.execute(
                """UPDATE results SET change=? WHERE flag=0 AND reason!='已移除'
                AND k IN (SELECT k FROM trigger_pending)""",
                (BLOCKED,),
            )
        return {"conditions": list(self.stats.values())}


def earlier(service, project, run, cfg):
    from . import batches

    with service.db() as db:
        previous = list(
            db.execute(
                """SELECT * FROM batch_runs WHERE family=? AND project=? AND state='ready' AND revision<?
               ORDER BY revision ASC""",
                (run["family"], project, run["revision"]),
            )
        )
    prior = ""
    for row in previous:
        old = json.loads(row["config"])
        if row["parent"] != prior or any(
            old.get(k) != cfg.get(k) for k in ["mode", "rules", "groups", "keys", "right"]
        ):
            raise ValueError("历史批次链路或规则口径不一致，请核实后复测")
        yield row["revision"], batches.verify_result(service, project, row)
        prior = row["id"]
    if prior != run["parent"]:
        raise ValueError("缺少原批次的条件依据")


def evidence(db, cfg, rule, kind, find=""):
    rules = applicable(cfg)
    ids = [r["id"] for r in rules]
    if rule not in ids or kind not in ("unknown", "holds", "exempt"):
        raise ValueError("请选择条件规则及待核类型")
    args = [rule]
    if kind in ("unknown", "exempt"):
        column, label = (
            ("t.unknown", conditions.UNKNOWN) if kind == "unknown" else ("t.exempt", conditions.EXEMPT)
        )
        sql = f"""SELECT a.k,t.line,? rule,NULL origin,NULL original,? reason
          FROM trigger_rows t JOIN raw a ON a.side=0 AND t.line=a.line WHERE ({column} & ?)<>0"""
        args.extend((label, 1 << ids.index(rule)))
        key = "a.k"
        order = "t.line"
    else:
        sql = """SELECT k,line,rule,origin,original,reason FROM trigger_pending WHERE rule=?"""
        key = "k"
        order = key
    if find:
        sql += f" AND instr(lower({key}),lower(?))"
        args.append(find)
    return sql, args, " ORDER BY " + order


def records(path, cfg, summary, body):
    from . import batch_queries
    from .workbench import checked

    size, offset = batch_queries.paging(body)
    rid = checked(body.get("rule"), 50)
    kind = checked(body.get("kind"), 16)
    find = checked(body.get("q", ""), 160)
    metric = next((s for s in summary.get("conditions", []) if s["id"] == rid), None)
    if not metric or (kind == "exempt" and "exempt" not in metric):
        raise ValueError("当前批次未记录该条件覆盖明细")
    with batch_queries.reader(path) as db:
        sql, args, order = evidence(db, cfg, rid, kind, find)
        total = metric[kind] if not find else db.execute(f"SELECT count(*) FROM ({sql})", args).fetchone()[0]
        items = [
            dict(
                key=json.loads(r["k"]),
                line=r["line"],
                original=r["original"],
                origin=r["origin"],
                reason=r["reason"],
            )
            for r in db.execute(sql + order + " LIMIT ? OFFSET ?", (*args, size, offset))
        ]
        return dict(total=total, items=items)


def export(archive, db, item):
    for kind, title in (("holds", "历史未重验"), ("unknown", "触发值待核"), ("exempt", conditions.EXEMPT)):
        stats = [s for s in item["summary"].get("conditions", []) if s.get(kind)]
        if not stats:
            continue

        def rows():
            for s in stats:
                sql, args, order = evidence(db, item["config"], s["id"], kind)
                for r in db.execute(sql + order, args):
                    yield (r["rule"], r["k"], r["origin"], r["original"], r["line"], r["reason"])

        archive.csv(
            "底稿/" + title + ".csv",
            ["规则", "业务键或分组 JSON", "首次版本", "首次异常行", "本次对应行", "原因"],
            rows(),
        )
