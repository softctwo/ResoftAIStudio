"""关闭正式问题前比较原轮次与复测轮次的报告日、机构范围和材料摘要。作者：张彦龙"""

from __future__ import annotations

import json
from hashlib import sha256

from .etl_runtime import dump
from .workbench import checked

SHRINK = "复测范围小于原轮次，须填写范围缩小理由"
DAY = "复测报告日与原轮次不一致，范围缩小须填写理由"
ORG = "复测机构范围小于原轮次，范围缩小须填写理由"
ORG_FIELDS = {"org", "机构", "机构号", "报送机构", "org_code", "bank_id"}


def _org_field(name):
    return name in ORG_FIELDS or "机构" in name


def _codes(groups):
    chosen = [g for g in groups if _org_field(g.get("field", ""))]
    if not chosen and groups:
        chosen = groups[:1]
    codes = []
    for group in chosen:
        for code in group.get("codes") or []:
            if code not in codes:
                codes.append(code)
    return codes


def _roster_codes(roster):
    if not roster:
        return []
    fields = roster.get("fields") or []
    index = next((i for i, name in enumerate(fields) if _org_field(name)), 0 if fields else None)
    if index is None:
        return []
    codes = []
    for entry in roster.get("entries") or []:
        values = entry.get("codes") or []
        if index < len(values) and values[index] not in codes:
            codes.append(values[index])
    return codes


def _quality(row):
    cfg = json.loads(row["config"])
    plan = cfg.get("plan") or {}
    population = plan.get("population") or {}
    day = (
        (cfg.get("book") or {}).get("day")
        or population.get("asOf")
        or plan.get("date")
        or (cfg.get("wire") or {}).get("date")
        or (cfg.get("single") or {}).get("date")
        or ""
    )
    return dict(
        day=day,
        orgs=_codes(population.get("groups") or []) or _roster_codes(population.get("roster")),
        sha=cfg.get("sha") or row["sha"] or "",
    )


def _batch(db, row):
    cfg = json.loads(row["config"])
    left = (cfg.get("left") or {}).get("id")
    sha = ""
    if left:
        doc = db.execute("SELECT sha FROM materials WHERE id=?", (left,)).fetchone()
        sha = doc["sha"] if doc else ""
    return dict(day=cfg.get("date") or "", orgs=[], sha=sha or row["sha"] or "")


def _extract(row):
    cfg = json.loads(row["config"])
    bindings = cfg.get("bindings") or []
    shas = [item["sha"] for item in bindings if isinstance(item, dict) and item.get("sha")]
    sha = sha256(dump(shas).encode()).hexdigest() if shas else row["sha"] or ""
    return dict(day=cfg.get("date") or "", orgs=[], sha=sha)


def snapshot(db, project, task):
    """读取一轮任务的报告日、机构范围和材料摘要。"""
    if not task:
        return dict(day="", orgs=[], sha="")
    quality = db.execute(
        "SELECT * FROM quality_runs WHERE project=? AND id=?", (project, task)
    ).fetchone()
    if quality:
        return _quality(quality)
    batch = db.execute("SELECT * FROM batch_runs WHERE project=? AND id=?", (project, task)).fetchone()
    if batch:
        return _batch(db, batch)
    extract = db.execute(
        "SELECT * FROM extract_runs WHERE project=? AND id=?", (project, task)
    ).fetchone()
    if extract:
        return _extract(extract)
    row = db.execute("SELECT payload FROM tasks WHERE project=? AND id=?", (project, task)).fetchone()
    payload = json.loads(row["payload"]) if row and row["payload"] else {}
    return dict(
        day=payload.get("报告日") or payload.get("date") or "",
        orgs=[],
        sha=payload.get("输入摘要") or payload.get("sha") or "",
    )


def compare(origin, retest):
    """比较两轮范围。报告日变化或机构代码减少视为缩小。"""
    notes = []
    if origin["day"] and origin["day"] != retest["day"]:
        notes.append(DAY)
    missing = [code for code in origin["orgs"] if code not in retest["orgs"]]
    if origin["orgs"] and (not retest["orgs"] or missing):
        notes.append(ORG)
    known = origin["day"] or origin["orgs"] or origin["sha"]
    if known and not origin["orgs"] and retest["orgs"]:
        notes.append(ORG)
    return dict(
        origin=origin,
        retest=retest,
        shrink=bool(notes),
        notes=notes,
        message="；".join(notes) or SHRINK,
    )


def require(db, project, origin, retest, reason=""):
    """关闭前自动比较范围；缩小时必须填写理由。"""
    reason = checked(reason, 1000)
    compared = compare(snapshot(db, project, origin), snapshot(db, project, retest))
    if compared["shrink"] and not reason:
        raise ValueError(compared["message"])
    compared["reason"] = reason
    return compared


def origin_of(db, ticket, old):
    if old.get("task"):
        return old["task"]
    row = db.execute("SELECT first_run FROM batch_issues WHERE ticket=?", (ticket,)).fetchone()
    return row["first_run"] if row else ""
