"""One ticket per extraction finding across a controlled series of source changes."""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing

from . import issue_closure, issue_scope, operations
from .etl_runtime import dump
from .reconciliation import required
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS extract_hits(
 run TEXT NOT NULL REFERENCES extract_runs(id), ticket TEXT NOT NULL REFERENCES cases(id),
 signature TEXT NOT NULL, position INTEGER NOT NULL, amount INTEGER NOT NULL, prior INTEGER NOT NULL,
 PRIMARY KEY(run,signature), UNIQUE(run,ticket)
);
CREATE INDEX IF NOT EXISTS extract_family ON extract_runs(project,json_extract(config,'$.family'));
CREATE INDEX IF NOT EXISTS extract_hits_ticket ON extract_hits(ticket);
"""


def newest(db, project, family):
    row = db.execute(
        """SELECT id FROM extract_runs WHERE project=? AND json_extract(config,'$.family')=?
           AND state NOT IN ('failed','cancelled') ORDER BY rowid DESC LIMIT 1""",
        (project, family),
    ).fetchone()
    return row["id"] if row else ""


def attach(db, project, cfg, run, parent):
    if not parent:
        cfg.update(family=run, parent="", round=1)
        return
    row = db.execute("SELECT * FROM extract_runs WHERE project=? AND id=?", (project, parent)).fetchone()
    if not row or row["state"] not in ("blocked", "ready"):
        raise ValueError("请选择本项目已完成的联调记录作为复测起点")
    old = json.loads(row["config"])
    if newest(db, project, old["family"]) != parent:
        raise ValueError("已有更新的联调记录，请从最新一轮发起复测")
    if any(cfg[k] != old[k] for k in ("version", "scene", "date", "digest", "sql", "demo")):
        raise ValueError("复测须保留原工作簿、场景、报送日和数据性质。请从全簿检查另行发起")
    cfg.update(family=old["family"], parent=parent, round=old["round"] + 1)


def compare(current_path, previous_path, prior, progress):
    """Compare distinct non-null composite keys. A smaller input must not silently hide a missed case."""
    with closing(sqlite3.connect(current_path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("ATTACH DATABASE ? AS prev", (previous_path.as_uri() + "?mode=ro&immutable=1",))
        db.execute("PRAGMA query_only=ON")
        db.set_progress_handler(lambda: (progress("核对复测覆盖", 0), 0)[1], 200000)

        def delta(a, b):
            return db.execute(f"""SELECT count(*) FROM (
                SELECT DISTINCT business_key FROM {a}.records x WHERE x.business_key IS NOT NULL
                AND NOT EXISTS(SELECT 1 FROM {b}.records y WHERE x.business_key=y.business_key)
                )""").fetchone()[0]

        def unknown(schema):
            return db.execute(f"SELECT count(*) FROM {schema}.records WHERE business_key IS NULL").fetchone()[
                0
            ]

        added = delta("main", "prev")
        removed = delta("prev", "main")
        missed = unknown("prev")
        current_unknown = unknown("main")
        # If any earlier comparison could not be verified leave the decision to per-ticket human review.
        covered = (
            not removed
            and not missed
            and not current_unknown
            and prior["rows"] > 0
            and prior.get("comparison", {}).get("covered", True)
        )
        return dict(
            added=added,
            removed=removed,
            priorMissing=missed,
            missing=current_unknown,
            previous=prior["issues"],
            priorRows=prior["rows"],
            covered=covered,
        )


def signature(group):
    return dump([group[k] for k in ("origin", "field", "reason")])


def capture(db, project, key, cfg, receipt, summary, now):
    previous = {
        r["signature"]: r
        for r in db.execute(
            """
        SELECT h.signature,h.amount,h.ticket,c.content FROM extract_hits h JOIN cases c ON c.id=h.ticket
        WHERE h.run=? AND c.project=?""",
            (cfg["parent"], project),
        )
    }
    current = {signature(g): (i, g["count"]) for i, g in enumerate(summary["groups"])}
    reused = {idx for label, (idx, _) in current.items() if label in previous}
    operations.capture(db, project, key, "etl", receipt, now, reused=reused)
    for label in sorted(current.keys() | previous.keys()):
        idx, amount = current.get(label, (-1, 0))
        old = previous.get(label)
        prior = old["amount"] if old else 0
        ticket = old["ticket"] if old else f"{key}-{idx}"
        if old and (amount or prior):
            issue = json.loads(old["content"])
            if amount:
                status = issue["status"]
                if status in ("已关闭", "待复测"):
                    status = "修复中" if issue["owner"] != "待分派" else "待处理"
                text = f"仍检出 {amount:,} 项" if prior else f"再次检出 {amount:,} 项"
            elif issue["status"] != "已关闭":
                status = "待复测"
                text = (
                    "未再检出，请确认主键覆盖和取数范围后复核"
                    if summary["rows"]
                    else "本轮未产生投影，需复核关联及筛选范围"
                )
            else:
                status = None
            if status:
                issue.update(
                    status=status,
                    actor="联调智能体",
                    retest=key,
                    note=f"源表联调第 {cfg['round']} 轮 · {text}。",
                )
                operations.write_ticket(db, ticket, issue, now)
        db.execute("INSERT INTO extract_hits VALUES(?,?,?,?,?,?)", (key, ticket, label, idx, amount, prior))


def linked(db, run):
    rows = db.execute(
        """SELECT h.*,c.version,c.content FROM extract_hits h JOIN cases c ON h.ticket=c.id
                        WHERE h.run=? AND c.project=? ORDER BY h.position<0,h.position,h.signature""",
        (run["id"], run["project"]),
    )

    def card(row):
        issue = json.loads(row["content"])
        origin, field, reason = json.loads(row["signature"])
        return dict(
            id=row["ticket"],
            version=row["version"],
            title=issue["title"],
            status=issue["status"],
            owner=issue["owner"],
            count=row["amount"],
            prior=row["prior"],
            origin=origin,
            field=field,
            reason=reason,
        )

    return [card(row) for row in rows]


def close(db, run, body):
    issue_closure.require_team(db, run["project"])
    cfg = json.loads(run["config"])
    if newest(db, run["project"], cfg["family"]) != run["id"]:
        raise ValueError("请从最新一轮联调记录确认复测")
    if run["state"] != "ready" or not json.loads(run["summary"]).get("comparison", {}).get("covered"):
        raise ValueError("复测存在未覆盖的主键或仍有异常，请逐条复核")
    actor = required(body.get("actor"), 40, "请填写复核人")
    note = checked(body.get("note", ""), 1000)
    if not note:
        raise ValueError("请填写复核结论")
    if body.get("confirmed") is not True:
        raise ValueError("请确认已核对业务范围、异常项和修复依据")
    issue_closure.independent(db, actor, [run["actor"]])
    links = linked(db, run)
    versions = body.get("versions")
    if (
        not isinstance(versions, dict)
        or not all(type(v) is int for v in versions.values())
        or versions != {r["id"]: r["version"] for r in links}
    ):
        raise ValueError("关联问题已更新，请刷新后复核")
    now = int(time.time())
    changes = 0
    for item in links:
        if item["count"] or item["status"] != "待复测":
            continue
        issue = json.loads(
            db.execute(
                "SELECT content FROM cases WHERE id=? AND project=?", (item["id"], run["project"])
            ).fetchone()[0]
        )
        issue_closure.independent(db, actor, issue_closure.handlers(issue))
        compared = issue_scope.require(
            db, run["project"], issue.get("task", ""), run["id"], body.get("scopeReason", "")
        )
        issue.update(
            actor=actor,
            status="已关闭",
            note=f"联调第 {cfg['round']} 轮复测确认 · {note}",
            retest=run["id"],
            closure=dict(
                kind="关联任务复测",
                reason=compared["reason"] if compared["shrink"] else "",
                approver=actor,
                scope=compared,
            ),
        )
        if issue["owner"] == "待分派":
            issue["owner"] = actor
        operations.write_ticket(db, item["id"], issue, now)
        changes += 1
    if not changes:
        raise ValueError("当前没有待确认的复测问题")
    return dict(changed=changes)
