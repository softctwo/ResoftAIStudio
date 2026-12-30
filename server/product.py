"""Organization-wide demand tracking with private project evidence and versioned project feedback."""

from __future__ import annotations

import datetime as dt
import json
import time

from . import knowledge, product_exports, product_round
from .reconciliation import required
from .workbench import checked

SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS product_plans(
 item TEXT PRIMARY KEY REFERENCES knowledge(id),priority TEXT,owner TEXT,due TEXT,cycle INTEGER,updated INTEGER
);
CREATE TABLE IF NOT EXISTS product_signals(
 item TEXT REFERENCES knowledge(id),project TEXT REFERENCES projects(id),ticket TEXT NOT NULL DEFAULT '',
 created INTEGER,PRIMARY KEY(item,project,ticket)
);
CREATE INDEX IF NOT EXISTS signals_by_project ON product_signals(project,ticket);
CREATE UNIQUE INDEX IF NOT EXISTS product_issue_unique ON product_signals(project,ticket) WHERE ticket<>'';
CREATE TABLE IF NOT EXISTS product_feedback(
 item TEXT REFERENCES knowledge(id),cycle INTEGER,project TEXT REFERENCES projects(id),version INTEGER,
 state TEXT,note TEXT,actor TEXT,ref TEXT,kind TEXT,created INTEGER,PRIMARY KEY(item,cycle,project,version)
);
CREATE TABLE IF NOT EXISTS product_events(
 item TEXT REFERENCES knowledge(id),version INTEGER,created INTEGER,previous TEXT,state TEXT,
 priority TEXT,owner TEXT,due TEXT,release TEXT,note TEXT,PRIMARY KEY(item,version)
);
"""
    + product_round.SCHEMA
)
OWNERS = ("待分派", "报送平台组", "ETL 研发组", "制度研发组", "数据质量组", "测试工具组", "部署运维组")
NEXT = {
    "待评估": ("已排期",),
    "已排期": ("待评估", "研发中"),
    "研发中": ("已排期", "待验收"),
    "待验收": ("研发中", "已验收"),
    "已验收": ("研发中",),
}
TITLES = (
    "标题",
    "适用模块",
    "优先级",
    "状态",
    "负责组",
    "目标版本",
    "完成日期",
    "涉及项目",
    "关联问题",
    "回访通过",
    "回访未通过",
    "验收标准",
)


def initialize(db, key, project, ticket, now):
    new = db.execute(
        "INSERT OR IGNORE INTO product_plans VALUES(?,'P2','待分派','',0,?)", (key, now)
    ).rowcount
    if new:
        db.execute("INSERT OR IGNORE INTO product_signals VALUES(?,?,?,?)", (key, project, ticket or "", now))
        if not db.execute("SELECT 1 FROM product_signals WHERE item=?", (key,)).fetchone():
            db.execute("INSERT INTO product_signals VALUES(?,?,?,?)", (key, project, "", now))


def backfill(db):
    for row in db.execute("""SELECT id,project,ticket,created FROM knowledge WHERE json_extract(content,'$.kind')='产品需求'
        AND id NOT IN (SELECT item FROM product_plans)"""):
        initialize(db, row["id"], row["project"], row["ticket"], row["created"])


def candidates(db, project, body):
    old, plan = _product(db, body)
    return product_round.candidates(
        db, project, old["id"], plan["cycle"], json.loads(old["content"])["status"]
    )


def dashboard(db, project):
    from . import delta_reuse, reuse_trials

    private = delta_reuse.project_links(db, project)
    result = []
    inventory = product_round.Evidence(db)
    # Only aggregate participation leaves the source projects.
    products = db.execute("""SELECT p.*,k.content,k.version,k.updated changed,k.project origin FROM product_plans p
        JOIN knowledge k ON p.item=k.id ORDER BY p.priority ASC,k.updated DESC,k.rowid DESC""")
    for r in products:
        key = r["item"]
        src = json.loads(r["content"])
        totals = db.execute(
            "SELECT count(DISTINCT project),count(nullif(ticket,'')) FROM product_signals WHERE item=?",
            (key,),
        ).fetchone()
        mine = [
            t["ticket"]
            for t in db.execute(
                "SELECT ticket FROM product_signals WHERE item=? AND project=?", (key, project)
            )
        ]
        rule = product_round.policy(db, key, r["cycle"])
        feedback = product_round.latest(db, key, r["cycle"])
        counts = product_round.tally(db, key, r["cycle"], rule, feedback, inventory, project)
        notes = [
            dict(e)
            for e in db.execute(
                "SELECT * FROM product_events WHERE item=? ORDER BY version DESC LIMIT 50", (key,)
            )
        ]
        own_replies = [
            {k: f[k] for k in ("cycle", "version", "actor", "note", "ref", "kind", "state", "created")}
            | dict(trial=json.loads(f["record"]) if f["record"] else None)
            for f in db.execute(
                """SELECT f.*,t.record FROM product_feedback f LEFT JOIN product_trials t USING(item,cycle,project,version)
                   WHERE f.item=? AND f.project=? ORDER BY f.cycle DESC,f.version DESC LIMIT 50""",
                (key, project),
            )
        ]
        item = dict(
            id=key,
            version=r["version"],
            updated=r["changed"],
            own=r["origin"] == project,
            priority=r["priority"],
            owner=r["owner"],
            due=r["due"],
            cycle=r["cycle"],
            projects=totals[0],
            evidence=totals[1],
            involved=bool(mine),
            tickets=[t for t in mine if t],
            passed=counts["passed"],
            failed=counts["failed"],
            response=counts["response"],
            feedbackVersion=counts["feedbackVersion"],
            round=product_round.public(rule, counts),
            comments=own_replies,
            events=notes,
            next=NEXT.get(src["status"], ()),
        )
        exercise = reuse_trials.identify(src)
        if exercise:
            item["exercise"] = exercise
        if key in private:
            item["investigations"] = private[key]
        result.append(
            item
            | {k: src[k] for k in ("title", "context", "area", "solution", "acceptance", "status", "release")}
        )
    return dict(items=result, owners=OWNERS, stages=knowledge.PRODUCT_STEPS)


def export(db, project):
    return product_exports.company(db, dashboard(db, project)["items"], TITLES)


def project_record(db, project, body):
    old, _ = _product(db, body)
    return product_exports.private(db, project, old)


def _product(db, body):
    row = knowledge.original(db, body)
    if not row or json.loads(row["content"])["kind"] != "产品需求":
        raise ValueError("请选择有效的产品需求")
    return row, db.execute("SELECT * FROM product_plans WHERE item=?", (row["id"],)).fetchone()


def signal(db, project, body):
    old, plan = _product(db, body)
    ticket = checked(body.get("ticket", ""), 50)
    key = old["id"]
    already = db.execute(
        "SELECT 1 FROM product_signals WHERE project=? AND item=?", (project, key)
    ).fetchone()
    if ticket:
        if not db.execute("SELECT 1 FROM cases WHERE project=? AND id=?", (project, ticket)).fetchone():
            raise ValueError("请选择本项目的问题")
        if db.execute(
            "SELECT 1 FROM product_signals WHERE project=? AND ticket=?", (project, ticket)
        ).fetchone():
            raise ValueError("此问题已关联产品需求，请勿重复提交")
    elif already:
        raise ValueError("当前项目已登记，请直接关联本项目问题")
    db.execute("INSERT INTO product_signals VALUES(?,?,?,?)", (key, project, ticket, int(time.time())))


def move(service, db, body):
    if body.get("confirmed") is not True:
        raise ValueError("请确认进度说明可在公司共享")
    old, plan = _product(db, body)
    src = json.loads(old["content"])
    previous = src["status"]
    next_state = checked(body.get("status"), 20)
    if next_state != previous and next_state not in NEXT[previous]:
        raise ValueError("状态跨度不正确，请按研发流程逐步推进")
    if next_state == previous and previous in ("待验收", "已验收"):
        raise ValueError("验收阶段已锁定版本，需先退回研发")
    priority = checked(body.get("priority"), 10)
    owner = checked(body.get("owner"), 50)
    release = checked(body.get("release", ""), 60)
    note = checked(body.get("note", ""), 500)
    due = checked(body.get("due", ""), 10)
    if priority not in ("P0", "P1", "P2", "P3") or owner not in OWNERS or not note:
        raise ValueError("请选择优先级和负责组，并记录变更依据")
    if next_state != "待评估" and (not release or owner == "待分派" or not due):
        raise ValueError("排期后须填写目标版本、负责组和计划完成日期")
    if due:
        try:
            if dt.date.fromisoformat(due).isoformat() != due:
                raise ValueError
        except ValueError:
            raise ValueError("计划完成日期无效") from None
    knowledge.screen(db, release + " " + note, old["project"])
    cycle = plan["cycle"]
    if next_state == "待验收":
        cycle += 1
        product_round.start(db, old["id"], cycle, release, body)
    if previous == "待验收":
        accepted = next_state == "已验收"
        if accepted and release != src["release"]:
            raise ValueError("验收时不能更换已回访的目标版本")
        product_round.finish(service, db, old["id"], cycle, accepted, body)
    now = int(time.time())
    db.execute(
        "UPDATE product_plans SET priority=?,owner=?,due=?,cycle=?,updated=? WHERE item=?",
        (priority, owner, due, cycle, now, old["id"]),
    )
    db.execute(
        "INSERT INTO product_events VALUES(?,?,?,?,?,?,?,?,?,?)",
        (old["id"], old["version"] + 1, now, previous, next_state, priority, owner, due, release, note),
    )
    knowledge.revision(db, old, src | dict(status=next_state, release=release), now)


def feedback(service, db, project, body):
    old, plan = _product(db, body)
    if json.loads(old["content"])["status"] != "待验收":
        raise ValueError("仅待验收的版本接受回访")
    if not db.execute(
        "SELECT 1 FROM product_signals WHERE item=? AND project=?", (old["id"], project)
    ).fetchone():
        raise ValueError("请先登记本项目受影响范围")
    state = checked(body.get("state"), 10)
    actor = required(body.get("actor"), 40, "请填写回访经办人")
    note = checked(body.get("note", ""), 1200)
    if state not in ("通过", "未通过") or not note:
        raise ValueError("请选择结果并填写本项目的回访依据")
    ref = checked(body.get("ref", ""), 50)
    kind = checked(body.get("kind", ""), 20)
    if ref:
        if kind == "batch":
            valid = db.execute(
                "SELECT 1 FROM batch_runs WHERE project=? AND id=? AND state='ready'", (project, ref)
            ).fetchone()
        elif kind == "task":
            valid = db.execute(
                """SELECT 1 FROM tasks WHERE project=? AND id=? AND kind NOT IN ('weekly','delivery','ssh','deploy','package')
                AND (status='done' OR (?='未通过' AND status='waiting'))""",
                (project, ref, state),
            ).fetchone()
        else:
            valid = False
        if not valid:
            raise ValueError("请选择本项目已完成的测试任务或交付批次")
    version = db.execute(
        "SELECT coalesce(max(version),0) FROM product_feedback WHERE item=? AND cycle=? AND project=?",
        (old["id"], plan["cycle"], project),
    ).fetchone()[0]
    if type(body.get("feedbackVersion")) is not int or body["feedbackVersion"] != version:
        raise ValueError("回访记录已更新，请刷新后再填写")
    db.execute(
        "INSERT INTO product_feedback VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            old["id"],
            plan["cycle"],
            project,
            version + 1,
            state,
            note,
            actor,
            ref,
            kind if ref else "",
            int(time.time()),
        ),
    )

    product_round.trial(service, db, project, old["id"], plan["cycle"], version + 1, state, body)


def report_rows(service, project):
    """Project-local history with only fields suitable for a status report."""
    rows = []
    with service.db() as db:
        db.execute("BEGIN")
        for (item,) in db.execute("SELECT DISTINCT item FROM product_signals WHERE project=?", (project,)):
            links = [
                (t, bool(c))
                for t, c in db.execute(
                    "SELECT created,ticket FROM product_signals WHERE item=? AND project=?", (item, project)
                )
            ]
            events = [
                dict(event)
                for event in db.execute(
                    """SELECT version,created,state,priority,owner,due FROM product_events
                    WHERE item=? ORDER BY version""",
                    (item,),
                )
            ]
            versions = [
                dict(snapshot)
                for snapshot in db.execute(
                    """SELECT version,updated,json_extract(content,'$.status') status,
                    json_extract(content,'$.title') title,json_extract(content,'$.release') release FROM (
                      SELECT version,updated,content FROM knowledge_versions WHERE item=?
                      UNION ALL SELECT version,updated,content FROM knowledge WHERE id=?
                    ) ORDER BY version""",
                    (item, item),
                )
            ]
            feedback = [
                dict(reply)
                for reply in db.execute(
                    """SELECT created,state,cycle,version FROM product_feedback
                     WHERE item=? AND project=? ORDER BY cycle,version""",
                    (item, project),
                )
            ]
            rows.append(dict(id=item, links=links, events=events, versions=versions, feedback=feedback))
    return rows
