"""Route findings into the existing issue ledger, without losing any row-level observations."""

from __future__ import annotations

import json
import time
from uuid import uuid4

from . import operations
from .reconciliation import TIPS, OK, dump, required
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS batch_issues(
 family TEXT NOT NULL, reason TEXT NOT NULL, ticket TEXT UNIQUE NOT NULL REFERENCES cases(id),
 first_run TEXT NOT NULL, PRIMARY KEY(family,reason)
);
CREATE TABLE IF NOT EXISTS batch_hits(
 run TEXT NOT NULL, ticket TEXT NOT NULL REFERENCES cases(id), amount INTEGER NOT NULL,
 PRIMARY KEY(run,ticket)
);
CREATE INDEX IF NOT EXISTS batch_hits_ticket ON batch_hits(ticket);
"""

CRITICAL = {
    "主键重复",
    "主键缺失",
    "分组缺失",
    "金额无效",
    "本次缺失",
    "基准缺失",
    "疑似单位偏差",
    "符号相反",
    "汇总不平",
}


def _update(db, key, d, now, create=False, project=None):
    log = {
        k: d[k]
        for k in ("actor", "owner", "status", "note", "priority", "due", "retest", "title", "category")
    }
    d["history"].append(log | {"time": now})
    if create:
        db.execute("INSERT INTO cases VALUES(?,?,1,?,?,?)", (key, project, now, now, dump(d)))
    else:
        db.execute("UPDATE cases SET version=version+1,updated=?,content=? WHERE id=?", (now, dump(d), key))


def _patterns(summary, cfg):
    result = {k: v for k, v in summary["reasons"].items() if k not in OK and k != "规则未通过"}
    if summary["groupDiff"] and cfg["mode"] == "detail":
        result["汇总不平"] = summary["groupDiff"]
    for rule, count in summary["ruleCounts"].items():
        result["规则 · " + rule] = count
    if summary["changes"].get("已移除"):
        result["已移除"] = summary["changes"]["已移除"]
    return result


def capture(db, run, summary, cfg):
    now = int(time.time())
    family, rev = run["family"], run["revision"]
    patterns = _patterns(summary, cfg)
    linked = {
        r["reason"]: r
        for r in db.execute(
            """SELECT b.reason,c.id,c.content,h.amount FROM batch_issues b JOIN cases c ON b.ticket=c.id
           LEFT JOIN batch_hits h ON h.ticket=b.ticket AND h.run=? WHERE b.family=?""",
            (run["parent"], family),
        )
    }
    rules = {"规则 · " + r["id"]: r for r in cfg["rules"]}
    for reason in sorted(set(linked) | set(patterns)):
        count = patterns.get(reason, 0)
        old = linked.get(reason)
        if not old:
            key = uuid4().hex
            rule = rules.get(reason, {})
            hint = rule.get("message") or TIPS.get(reason, "逐组核对笔数、差额与单位，并留意明细正负抵销。")
            d = dict(
                title=(f"{cfg['name']} · {reason}")[:140],
                actor="核对智能体",
                owner="待分派",
                task="",
                status="待处理",
                due="",
                note="",
                retest="",
                history=[],
                category="口径问题" if reason in ("维度差异", "汇总不平", "疑似单位偏差") else "数据问题",
                priority="高" if reason in CRITICAL or rule.get("severity") == "高" else "中",
                evidence=f"交付批次 {family[:8].upper()} · V{rev} · {cfg['date']}\n首次检出 {count:,} 项 · {reason}\n{hint}\n请在交付批次中查阅每条记录的来源与前后版本。",
            )
            _update(db, key, d, now, True, run["project"])
            db.execute("INSERT INTO batch_issues VALUES(?,?,?,?)", (family, reason, key, run["id"]))
        else:
            key = old["id"]
            d = json.loads(old["content"])
            update = False
            if count:
                if d["status"] in ("已关闭", "待复测"):
                    d["status"] = "修复中" if d["owner"] != "待分派" else "待处理"
                note = (
                    f"V{rev} 复测仍有 {count:,} 项，请核实本版证据。"
                    if old["amount"]
                    else f"V{rev} 再次检出 {count:,} 项，已重新打开。"
                )
                update = True
            elif old["amount"] and d["status"] != "已关闭":
                d["status"] = "待复测"
                note = f"V{rev} 未再检出此类主要差异。请核对变化记录后确认是否关闭。"
                update = True
            if update:
                d.update(actor="核对智能体", note=note)
                _update(db, key, d, now)
        db.execute("INSERT INTO batch_hits VALUES(?,?,?)", (run["id"], key, count))


def linked(db, run):
    rows = db.execute(
        """SELECT c.*,h.amount,b.reason FROM batch_hits h
        JOIN batch_issues b USING(ticket) JOIN cases c ON c.id=h.ticket
        WHERE h.run=? AND c.project=? ORDER BY h.amount DESC,b.reason""",
        (run["id"], run["project"]),
    )
    return [dict(reason=r["reason"], count=r["amount"], ticket=operations._ticket(r)) for r in rows]


def revisions(links):
    return {x["ticket"]["id"]: x["ticket"]["version"] for x in links}


def close_verified(db, run, body, summary):
    actor = required(body.get("actor"), 40, "请填写复核人")
    note = checked(body.get("note", ""), 1000)
    if not note or body.get("confirmed") is not True:
        raise ValueError("请确认已核实复测结果并填写处理结论")
    current = linked(db, run)
    versions = body.get("versions")
    if versions != revisions(current):
        raise ValueError("关联问题已更新，请刷新后再操作")
    if (
        not run["parent"]
        or summary["diff"]
        or summary["groupDiff"]
        or summary["failures"]
        or summary["changes"].get("已移除")
    ):
        raise ValueError("本版仍有异常或记录移除，请逐条复核")
    changed = 0
    now = int(time.time())
    for item in current:
        t = item["ticket"]
        if not item["count"] and t["status"] == "待复测":
            d = {k: v for k, v in t.items() if k not in ("version", "id", "created", "updated")}
            d.update(actor=actor, status="已关闭", note=f"交付批次 V{run['revision']} 复测确认 · {note}")
            if d["owner"] == "待分派":
                d["owner"] = actor
            _update(db, t["id"], d, now)
            changed += 1
    if not changed:
        raise ValueError("没有可按本次复测结论关闭的问题")
    return changed
