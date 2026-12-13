"""Read-only, paged views of a completed batch. Search never changes the persisted evidence."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager

from .reconciliation import TIPS
from .workbench import checked


@contextmanager
def reader(path):
    if not path.is_file():
        raise ValueError("本批次结果文件缺失，请从备份恢复")
    db = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        yield db
    finally:
        db.close()


def paging(body):
    page, size = body.get("page", 1), body.get("size", 50)
    if type(page) is not int or type(size) is not int or not 1 <= page <= 10_000_000 or not 1 <= size <= 200:
        raise ValueError("页码或分页大小无效")
    return size, (page - 1) * size


def _table(body, cfg):
    view = body.get("view", "results")
    if view not in ("results", "changes", "rollups", "checks"):
        raise ValueError("核对视图不存在")
    return ("rollups" if view == "rollups" and cfg["mode"] == "detail" else "results"), view


def _entry(row):
    item = {k: row[k] for k in row.keys() if k != "ord"}
    item["key"] = json.loads(item["k"])
    item["group"] = json.loads(item.pop("g"))
    item["tags"] = json.loads(item["tags"])
    return item


def locations(db, entry):
    for row in db.execute("SELECT * FROM grid_refs WHERE k=?", (entry["k"],)):
        side = "left" if row["side"] == 0 else "right"
        entry[side + "Addr"] = row["addr"]
        entry[side + "Title"] = row["title"]


def records(path, cfg, body):
    table, view = _table(body, cfg)
    size, offset = paging(body)
    cond = ["1"]
    params = []
    q = checked(body.get("q", ""), 160)
    selector = checked(body.get("filter", ""), 64)
    order = "r.flag DESC,r.ord DESC,r.k"
    source = f"{table} r"
    fields = "r.*"
    if view == "checks":
        source = "checks c JOIN results r ON c.k=r.k"
        fields += ",c.line,c.rule,c.actual,c.expected"
        if selector:
            cond.append("c.rule=?")
            params.append(selector)
        order = "c.line,c.rule"
    elif view == "changes":
        cond.append("r.change<>''")
        if selector:
            cond.append("r.change=?")
            params.append(selector)
    else:
        cond.append("r.reason<>'已移除'")
        if selector == "diff":
            cond.append("r.flag=1")
        elif selector == "ok":
            cond.append("r.flag=0")
        elif selector:
            cond.append("r.reason=?")
            params.append(selector)
    if q:
        if cfg.get("grid"):
            cond.append(
                "(instr(lower(r.k),lower(?))>0 OR r.k IN (SELECT k FROM grid_refs WHERE instr(lower(addr),lower(?))>0 OR instr(lower(title),lower(?))>0))"
            )
            params.extend([q, q, q])
        else:
            cond.append("(instr(lower(r.k),lower(?))>0 OR instr(lower(r.g),lower(?))>0)")
            params.extend([q, q])
    if body.get("group") is not None:
        if view != "results" or cfg["mode"] != "detail":
            raise ValueError("请在明细视图筛选分组")
        group = checked(body.get("group"), 30000)
        cond.append("EXISTS(SELECT 1 FROM raw a WHERE a.g=? AND a.k=r.k)")
        params.append(group)
    if body.get("order") == "key":
        order = "r.k" + (",c.line,c.rule" if view == "checks" else "")
    sql = f" FROM {source} WHERE " + " AND ".join(cond)
    with reader(path) as db:
        total = db.execute("SELECT count(*)" + sql, params).fetchone()[0]
        items = [
            _entry(row)
            for row in db.execute(
                "SELECT " + fields + sql + " ORDER BY " + order + " LIMIT ? OFFSET ?", [*params, size, offset]
            )
        ]
        if cfg.get("grid"):
            for item in items:
                locations(db, item)
    return dict(total=total, items=items)


def _source(row):
    return dict(
        line=row["line"],
        key=json.loads(row["k"]),
        group=json.loads(row["g"]),
        raw=row["raw"],
        amount=row["amount"],
        fields=json.loads(row["fields"]),
    )


def _original(path, k):
    if not path:
        return None
    with reader(path) as db:
        prior = db.execute("SELECT * FROM results WHERE k=?", (k,)).fetchone()
        if not prior:
            return None
        result = _entry(prior)
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type=\u0027table\u0027 AND name=\u0027grid_refs\u0027"
        ).fetchone():
            locations(db, result)
        return result


def evidence(path, cfg, body, previous=None):
    table, view = _table(body, cfg)
    k = checked(body.get("k"), 40000)
    size, offset = paging(body)
    joint = "g" if table == "rollups" else "k"
    with reader(path) as db:
        row = db.execute(f"SELECT * FROM {table} WHERE k=?", (k,)).fetchone()
        if not row:
            raise ValueError("找不到所选记录")
        info = _entry(row)
        if cfg.get("grid"):
            locations(db, info)
        sources = {}
        for side, name in enumerate(("left", "right")):
            sources[name] = [
                _source(s)
                for s in db.execute(
                    f"SELECT * FROM raw WHERE {joint}=? AND side=? ORDER BY line LIMIT ? OFFSET ?",
                    (k, side, size, offset),
                )
            ]
        failed = []
        if table == "results":
            failed = [
                dict(s)
                for s in db.execute(
                    "SELECT line,rule,actual,expected FROM checks WHERE k=? ORDER BY line,rule LIMIT ? OFFSET ?",
                    (k, size, offset),
                )
            ]
        return dict(
            record=info,
            sources=sources,
            checks=failed,
            suggestion=TIPS.get(info["reason"], ""),
            prior=_original(previous, k) if table == "results" else None,
        )
