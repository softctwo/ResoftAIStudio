"""问题关闭的复测依据与人员独立性。作者：张彦龙"""

from __future__ import annotations

import json

from . import issue_scope, team
from .workbench import checked

CLOSED = "已关闭"
WAITING = "待复测"
REVIEW = "待复核"
PRACTICE = "huadong"
TEAM_CLOSE = (
    "客户项目关闭正式问题须启用团队模式，并由未参与本次处理和复测提交的另一位成员核实。"
    "单机模式可登记、分派、复测和重新打开，但不能关闭正式问题。"
)


def require_team(db, project):
    """客户项目关闭正式问题前，确认工作区已启用团队模式。"""
    if project != PRACTICE and not team.enabled(db):
        raise ValueError(TEAM_CLOSE)


def independent(db, actor, names):
    if team.enabled(db) and any(team.same_name(actor, n) for n in names if n):
        raise team.Denied("请由未参与本次处理和复测提交的另一位成员核实关闭")


def _submitter(db, task):
    row = db.execute(
        "SELECT u.name FROM team_submission s JOIN team_users u ON u.id=s.member WHERE s.task=?", (task,)
    ).fetchone()
    return row["name"] if row else ""


def _fixer(history):
    """最近一次把问题转为待复测的人。没有转过时，取最近一次转为修复中的人。"""
    for status in (WAITING, "修复中"):
        for i in range(len(history) - 1, -1, -1):
            if history[i]["status"] == status and (i == 0 or history[i - 1]["status"] != status):
                return history[i]["actor"]
    return ""


def handlers(ticket):
    return [ticket["owner"], _fixer(ticket["history"])]


def _latest_batch(db, key):
    return db.execute(
        """SELECT b.actor,b.revision,b.summary,h.amount,i.reason FROM batch_hits h
           JOIN batch_runs b ON b.id=h.run JOIN batch_issues i ON i.ticket=h.ticket
           WHERE h.ticket=? AND b.state='ready' ORDER BY b.revision DESC LIMIT 1""",
        (key,),
    ).fetchone()


def _batch_evidence(batch):
    if batch["amount"]:
        return "最新批次仍检出该问题，请先复测，或由有复核权限的成员登记例外关闭"
    for s in json.loads(batch["summary"]).get("conditions", []):
        if batch["reason"] in ("规则 · " + s["id"], "触发范围 · " + s["id"]) and (
            s["unknown"] or not s["triggered"] or s["holds"] > s["manual"]
        ):
            return "最新批次尚未完整重验该规则，请先复测，或由有复核权限的成员登记例外关闭"
    return ""


def _task_evidence(db, project, key, old, retest):
    if not retest:
        return "请关联修复后的复测任务，或由有复核权限的成员登记例外关闭"
    rows = {
        r["id"]: r
        for r in db.execute(
            "SELECT rowid AS seq,id,kind FROM tasks WHERE project=? AND id IN (?,?)",
            (project, old["task"], retest),
        )
    }
    source, current = rows.get(old["task"]), rows.get(retest)
    if not source or not current or current["seq"] <= source["seq"]:
        return "复测须在原任务之后执行，请重新选择"
    if source["kind"] != current["kind"]:
        return "复测须与原任务使用同一类检查，请重新选择"
    repeated = db.execute(
        """SELECT 1 FROM extract_hits WHERE run=? AND ticket=? AND amount>0
           UNION ALL SELECT 1 FROM quality_hits WHERE run=? AND ticket=? AND amount>0
           UNION ALL SELECT 1 FROM cases WHERE project=? AND id<>? AND json_extract(content,'$.task')=?
             AND json_extract(content,'$.history[0].title')=?""",
        (retest, key, retest, key, project, key, retest, old["history"][0].get("title", old["title"])),
    ).fetchone()
    return "所选复测仍检出同一问题，不能据此关闭" if repeated else ""


def assess(db, project, key, old, data, person, exception, scope_reason=""):
    """核对一次手工关闭，返回随问题留存的关闭依据。"""
    exception = checked(exception, 1000)
    scope_reason = checked(scope_reason, 1000)
    batch = _latest_batch(db, key)
    names = handlers(old)
    if batch:
        reason = _batch_evidence(batch)
        names.append(batch["actor"])
        basis = f"交付批次 V{batch['revision']} 复测"
    elif old["task"]:
        reason = _task_evidence(db, project, key, old, data["retest"])
        basis = "关联任务复测"
    else:
        reason = ""
        basis = "人工核实"
        if not names[1]:
            names.append(old["history"][0]["actor"])
    if data["retest"]:
        names.append(_submitter(db, data["retest"]))
    independent(db, data["actor"], names)
    compared = None
    origin = issue_scope.origin_of(db, key, old)
    retest = data["retest"]
    if batch:
        latest = db.execute(
            """SELECT b.id FROM batch_hits h JOIN batch_runs b ON b.id=h.run
               WHERE h.ticket=? AND b.state='ready' ORDER BY b.revision DESC LIMIT 1""",
            (key,),
        ).fetchone()
        retest = latest["id"] if latest else retest
    if origin and retest:
        compared = issue_scope.require(db, project, origin, retest, scope_reason or exception)
    if not reason:
        result = dict(
            kind=basis,
            reason=compared["reason"] if compared and compared["shrink"] else "",
            approver=data["actor"],
        )
        if compared:
            result["scope"] = compared
        return result
    if not exception:
        raise ValueError(reason)
    if person:
        person.require(project, "accept")
    result = dict(kind="例外关闭", reason=exception, approver=data["actor"])
    if compared:
        result["scope"] = compared
    return result


def exceptions(links):
    return sum(x["ticket"].get("closure", {}).get("kind") == "例外关闭" for x in links)


SETTLED_SQL = (
    "(json_extract(content,'$.status')='已关闭' AND ("
    "ifnull(json_extract(content,'$.closure.kind'),'')!=''"
    " OR EXISTS (SELECT 1 FROM trial_case_reviews review WHERE review.ticket=cases.id)))"
)


def settled(ticket):
    """只有带关闭依据的已关闭记录才算闭环。"""
    closure = ticket.get("closure") or {}
    return ticket.get("status") == CLOSED and bool(closure.get("kind"))


def settled_in(db, key, ticket):
    """交接统计同时承认验算复核记录，兼容尚未写入 closure 的已关闭验算问题。"""
    if settled(ticket):
        return True
    if ticket.get("status") != CLOSED:
        return False
    return bool(db.execute("SELECT 1 FROM trial_case_reviews WHERE ticket=?", (key,)).fetchone())


def allow_import_close(db, project, person):
    """客户项目导入关闭须团队模式且当前成员有复核权限。"""
    if project == PRACTICE:
        return True
    if not team.enabled(db) or person is None:
        return False
    try:
        person.require(project, "accept")
    except team.Denied:
        return False
    return True


def import_close(db, project, data, person, actor, retest_round="", exception=""):
    """外部导入关闭：绑定复测轮次或例外理由后才关闭，否则保持待复核。"""
    if settled(data):
        return data
    if data.get("status") not in (CLOSED, REVIEW):
        return data
    retest_round = checked(retest_round, 60)
    exception = checked(exception, 1000)
    pending = dict(data)
    pending["status"] = REVIEW
    pending.pop("closure", None)
    if not allow_import_close(db, project, person):
        return pending
    if exception:
        return dict(
            data,
            status=CLOSED,
            closure=dict(
                kind="例外关闭",
                reason=exception,
                approver=actor,
                retestRound=retest_round,
            ),
        )
    if retest_round:
        return dict(
            data,
            status=CLOSED,
            closure=dict(
                kind="外部复测",
                reason=retest_round,
                approver=actor,
                retestRound=retest_round,
            ),
        )
    return pending
