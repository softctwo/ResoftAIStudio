"""Read one confirmed discrepancy column on the requested page without expanding unrelated cells."""

from __future__ import annotations

import json

from . import wire_read


def column(cfg, pattern, index):
    fields, rules = pattern["fields"], pattern["rules"]
    if type(index) is not int or not 0 <= index < max(len(fields) + len(rules), 1):
        raise ValueError("请选择当前组内的差异字段或规则")
    if index >= len(fields):
        if not rules:
            return None
        return dict(kind="rule", rule=rules[index - len(fields)])
    name, reason = fields[index]
    if cfg.get("wire"):
        kind = "wire"
        pairs = cfg["wire"]["columns"]
    elif reason == "维度差异":
        kind = "g"
        pairs = cfg["groups"]
    else:
        kind = "fields"
        pairs = cfg["fields"]
    hits = [(i, p["right"]) for i, p in enumerate(pairs) if p["left"] == name]
    if len(hits) != 1:
        raise ValueError("字段名不能唯一对应本版约定，请从逐项选择核实")
    n, other = hits[0]
    return dict(kind=kind, index=n, left=name, right=other)


def values(db, cfg, focus, row):
    if not focus:
        return None
    kind = focus["kind"]
    if kind == "rule":
        # One illustrative occurrence only. Rule checks retain excerpts, unlike file comparisons.
        hit = db.execute(
            "SELECT line,actual,expected FROM checks WHERE k=? AND rule=? ORDER BY line LIMIT 1",
            (row["k"], focus["rule"]),
        ).fetchone()
        if hit is None:
            raise ValueError("找不到相应规则命中行")
        return dict(left=hit["actual"], right=hit["expected"], ll=hit["line"], rl=None)
    index = focus["index"]
    if kind == "wire":
        match = next(
            wire_read.rows(
                db, cfg, " WHERE m.line=? AND m.col=? AND " + wire_read.DEFAULT, (row["ll"], index)
            ),
            None,
        )
        if not match or match["k"] != row["k"]:
            raise ValueError("无法核实本笔报文差异")
        return {k: match[k] for k in ("ll", "rl", "left", "right", "lv", "rv")}
    left, right = db.execute("SELECT line,g,fields FROM raw WHERE k=? ORDER BY side", (row["k"],)).fetchall()
    a, b = [json.loads(r[kind])[index] for r in (left, right)]
    return dict(left=a, right=b, ll=left["line"], rl=right["line"])
