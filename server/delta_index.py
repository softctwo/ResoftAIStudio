"""Index observable differences once per reconciliation, before the result digest is taken."""

from __future__ import annotations

from functools import lru_cache
import json
import sqlite3

from .reconciliation import dump
from .standard_spec import digest

# A group identifies an observation pattern. It never predicts a cause.
# rowid belongs to the final immutable batch, tokens are the existing investigation references.
LAYOUT = """
CREATE {temp} TABLE delta_patterns (
 id INTEGER PRIMARY KEY, stamp TEXT UNIQUE, scope TEXT, pattern TEXT,
 total INTEGER, higher INTEGER, lower INTEGER, equal INTEGER, blocked INTEGER
);
CREATE {temp} TABLE delta_members (
 scope TEXT, member INTEGER, token TEXT, pattern INTEGER, direction INTEGER,
 PRIMARY KEY(scope,member)
) WITHOUT ROWID;
"""


def _fields(db, cfg, row, table):
    if table != "results" or row["lc"] != 1 or row["rc"] != 1:
        return []
    if cfg.get("wire"):
        # UI tags contain at most five marks. Use all real differences, even in the last column.
        return [
            [cfg["wire"]["columns"][c]["left"], reason]
            for c, reason in db.execute(
                "SELECT col,reason FROM wire_marks WHERE line=? AND category<>'format' ORDER BY col",
                (row["ll"],),
            )
        ]
    if cfg["mode"] == "total" or not (cfg["groups"] or cfg["fields"]):
        return []
    records = db.execute("SELECT g,fields FROM raw WHERE k=? ORDER BY side", (row["k"],)).fetchall()
    if len(records) != 2:
        raise ValueError("无法对齐原始行，请重新核对本批明细")
    return [
        [field["left"], label]
        for key, columns, label in (("g", "groups", "维度差异"), ("fields", "fields", "属性差异"))
        if records[0][key] != records[1][key]
        for field, x, y in zip(
            cfg[columns], json.loads(records[0][key]), json.loads(records[1][key]), strict=True
        )
        if x != y
    ]


def describe(db, cfg, row, table):
    checks = (
        [r[0] for r in db.execute("SELECT DISTINCT rule FROM checks WHERE k=? ORDER BY rule", (row["k"],))]
        if row["failures"]
        else []
    )
    return dump(
        dict(
            reason=row["reason"],
            change=row["change"],
            tags=json.loads(row["tags"]),
            fields=_fields(db, cfg, row, table),
            rules=checks,
        )
    )


def index_scope(db, project, key, cfg, table, progress):
    @lru_cache(maxsize=384)
    def identify(data):
        stamp = digest([project, key, table, data])
        n = db.execute("SELECT id FROM delta_patterns WHERE stamp=?", (stamp,)).fetchone()
        if n:
            return n[0]
        return db.execute(
            "INSERT INTO delta_patterns (stamp,scope,pattern) VALUES (?,?,?)", (stamp, table, data)
        ).lastrowid

    def entries():
        # The WHERE clauses match delta_facts.prepare, including removals that are NOT fixes.
        rows = db.execute(f"SELECT rowid AS member,* FROM {table} WHERE flag=1 OR reason='已移除'")
        for pos, row in enumerate(rows, 1):
            if pos % 3000 == 0:
                progress("按字段与现象整理待查项", pos)
            token = digest([project, key, table, row["k"]])[:18].upper()
            pattern = identify(describe(db, cfg, row, table))
            change = row["delta"]
            direction = 2 if change is None else 0 if change == "0" else -1 if change.startswith("-") else 1
            yield table, row["member"], token, pattern, direction

    db.executemany("INSERT INTO delta_members VALUES(?,?,?,?,?)", entries())


def create(db, project, key, cfg, progress, *, temporary=False):
    previous = db.row_factory
    db.row_factory = sqlite3.Row
    try:
        db.executescript(LAYOUT.format(temp="TEMP" if temporary else ""))
        index_scope(db, project, key, cfg, "results", progress)
        if cfg["mode"] == "detail" and not cfg.get("wire"):
            index_scope(db, project, key, cfg, "rollups", progress)
        schema = "temp" if temporary else "main"
        db.executescript(f"""
          CREATE UNIQUE INDEX {schema}.members_by_token ON delta_members(token);
          CREATE INDEX {schema}.members_by_pattern ON delta_members(pattern,member,direction);
          UPDATE delta_patterns AS g
            SET total=n, higher=a,lower=b,equal=c,blocked=d
            FROM (SELECT pattern,count(*) n,sum(direction=1) a,sum(direction=-1) b,
                  sum(direction=0) c,sum(direction=2) d FROM delta_members GROUP BY pattern) s
            WHERE g.id=s.pattern;
          CREATE INDEX {schema}.patterns_by_scope ON delta_patterns(scope,total DESC,id);
        """)
        db.commit()
    finally:
        db.row_factory = previous
