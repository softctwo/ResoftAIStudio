"""One stable issue per failing rule in a frozen plan, with every affected record in the run evidence."""

from __future__ import annotations

import json
import time

from . import issue_closure, issue_scope, operations, rule_conditions
from .reconciliation import required
from .workbench import checked


def newest(db, run):
    row = db.execute(
        """SELECT id FROM quality_runs WHERE project=? AND family=? AND state NOT IN ('failed','cancelled')
                     ORDER BY revision DESC LIMIT 1""",
        (run["project"], run["family"]),
    ).fetchone()
    return row["id"] if row else ""


def capture(db, run, cfg, summary, now):
    old = {
        r["rule"]: r
        for r in db.execute(
            """SELECT h.*,c.content FROM quality_hits h JOIN cases c ON c.id=h.ticket
       WHERE h.run=? AND c.project=?""",
            (run["parent"], run["project"]),
        )
    }
    key = run["id"]
    label = f"第 {run['revision']} 轮"
    kind = {"cross": "跨表勾稽", "compliance": "合规校验"}.get(cfg["plan"]["kind"], "单表测试")
    conditions = {r["id"]: r for r in summary.get("conditions", [])}
    for pos, (rule, count) in enumerate(zip(cfg["plan"]["rules"], summary["counts"], strict=True)):
        ident = rule["id"]
        previous = old.get(ident)
        amount = count["failed"]
        if not amount and previous is None:
            continue
        if previous is None:
            ticket = f"{key}-{pos}"
            info = (
                f"{cfg['plan']['name']} · {label}\n{cfg['name']} · {cfg['sha']}\n"
                f"规则 {ident} · 字段 {rule['field']} · {rule['check']} {rule['arg']}\n"
                f"口径 {rule['message']}\n{amount:,} 条异常。全部源行及业务键详见该轮的{kind}底稿。"
            )
            if cfg.get("book"):
                book = cfg["book"]
                link = next(v for v in book["clauses"] if v["id"] == ident)
                info += (
                    f"\n发文 {book['reference']} · {link['article']} {link['ref']} · 原文第 {link['line']} 行"
                )
                info += f"\n检查依据 {book['title']} R{book['revision']} · 报告日 {book['day']} · 规则版本 {book['id']}"
                info += f"\n引用 {link['text'][:400]}"
            d = dict(
                actor="测试智能体",
                owner="待分派",
                task=key,
                status="待处理",
                due="",
                note="",
                retest="",
                history=[],
                title=(f"{ident} · {rule['field']} · {rule['message']}")[:140],
                evidence=info.strip()[:4000],
                category="数据问题",
                priority="高" if rule["level"] == "阻断" else "中",
            )
            operations.write_ticket(db, ticket, d, now, True, run["project"])
            prior = 0
        else:
            ticket = previous["ticket"]
            prior = previous["amount"]
            d = json.loads(previous["content"])
            if amount:
                if d["status"] in ("待复测", "已关闭"):
                    d["status"] = "待处理" if d["owner"] == "待分派" else "修复中"
                text = f"再次触发 {amount:,} 条" if not prior else f"还存在 {amount:,} 条，上轮 {prior:,} 条"
            elif (
                (c := conditions.get(ident))
                and (c["holds"] or c["unknown"] or not c["triggered"])
                and d["status"] != "已关闭"
            ):
                d["status"] = "待复测"
                text = f"条件触发 {c['triggered']:,} 条，触发值待核 {c['unknown']:,} 条，历史异常未重验 {c['holds']:,} 条，请核实条件数据"
            elif d["status"] != "已关闭":
                d["status"] = "待复测"
                text = (
                    "本轮未检出，请复核修复依据"
                    if summary["coverage"]["covered"] and count["checked"]
                    else "未再检出，覆盖不全，须逐条复核"
                )
            else:
                text = ""
            if text:
                d.update(actor="测试智能体", retest=key, note=f"{kind}{label} · {text}")
                operations.write_ticket(db, ticket, d, now)
        db.execute("INSERT INTO quality_hits VALUES(?,?,?,?,?)", (key, ticket, ident, amount, prior))
    db.execute("INSERT INTO indexed_tasks VALUES(?)", (key,))


def linked(db, run):
    out = []
    for row in db.execute(
        """SELECT h.*,c.content,c.version FROM quality_hits h JOIN cases c ON c.id=h.ticket
                     WHERE h.run=? AND c.project=? ORDER BY h.rowid""",
        (run["id"], run["project"]),
    ):
        d = json.loads(row["content"])
        out.append(
            dict(
                id=row["ticket"],
                rule=row["rule"],
                count=row["amount"],
                prior=row["prior"],
                version=row["version"],
                status=d["status"],
                title=d["title"],
                owner=d["owner"],
                category=d["category"],
            )
        )
    return out


def close(db, run, body, person=None):
    issue_closure.require_team(db, run["project"])
    if newest(db, run) != run["id"] or run["state"] != "ready":
        raise ValueError("请从最新一轮已完成的测试确认复测")
    summary = json.loads(run["summary"])
    if reason := rule_conditions.barrier(json.loads(run["config"])["plan"], summary):
        raise ValueError(reason + "，复测覆盖不全")
    if not summary["coverage"]["covered"] or summary["issues"] or summary["unchecked"]:
        raise ValueError("异常未清零或覆盖不全，请逐条复核")
    if (
        person
        and db.execute(
            "SELECT 1 FROM team_submission WHERE task=? AND member=?", (run["id"], person.id)
        ).fetchone()
    ):
        raise ValueError("请由另一位拥有签收权限的成员确认复测")
    board = db.execute(
        "SELECT run FROM govern_boards WHERE project=? AND family=?", (run["project"], run["family"])
    ).fetchone()
    if board:
        if board["run"] != run["id"]:
            raise ValueError("请先同步本轮分组整改清单，核实本轮是否有新增或复发")
        if db.execute(
            "SELECT 1 FROM govern_tasks WHERE family=? AND status!='已核验' LIMIT 1", (run["family"],)
        ).fetchone():
            raise ValueError("仍有未核验的分组整改项，请先逐组完成核查")
    actor = required(body.get("actor"), 40, "请填写复核人")
    note = checked(body.get("note", ""), 1000)
    if not note or body.get("confirmed") is not True:
        raise ValueError("请填写结论并确认核实业务范围、修复依据和异常清单")
    items = linked(db, run)
    versions = body.get("versions")
    if (
        not isinstance(versions, dict)
        or not all(type(v) is int for v in versions.values())
        or versions != {i["id"]: i["version"] for i in items}
    ):
        raise ValueError("关联问题已变化，请刷新后复核")
    kind = "跨表勾稽" if json.loads(run["config"])["plan"]["kind"] == "cross" else "单表测试"
    changed = 0
    now = int(time.time())
    for item in items:
        if item["status"] != "待复测" or item["count"]:
            continue
        d = json.loads(
            db.execute(
                "SELECT content FROM cases WHERE project=? AND id=?", (run["project"], item["id"])
            ).fetchone()[0]
        )
        issue_closure.independent(db, actor, issue_closure.handlers(d))
        compared = issue_scope.require(
            db, run["project"], d.get("task", ""), run["id"], body.get("scopeReason", "")
        )
        d.update(
            actor=actor,
            status="已关闭",
            retest=run["id"],
            note=f"{kind}第 {run['revision']} 轮确认 · {note}",
            closure=dict(
                kind="关联任务复测",
                reason=compared["reason"] if compared["shrink"] else "",
                approver=actor,
                scope=compared,
            ),
        )
        if d["owner"] == "待分派":
            d["owner"] = actor
        operations.write_ticket(db, item["id"], d, now)
        changed += 1
    if not changed:
        raise ValueError("当前没有待确认的复测问题")
    return dict(changed=changed)


def governed(db, project, family):
    """A ticket resolution on its own cannot establish a verified test cohort."""
    r = db.execute(
        """SELECT b.run,COUNT(t.code) total,SUM(t.status!='已核验') pending,
       SUM(t.version) stamp FROM govern_boards b JOIN govern_tasks t ON t.family=b.family
       WHERE b.family=? AND b.project=? GROUP BY b.run""",
        (family, project),
    ).fetchone()
    return dict(r) if r else None
