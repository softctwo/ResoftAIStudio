"""工作簿版本的编制人、独立复核与使用边界。作者：张彦龙

工作簿内容不可变，复核状态另表保存。送测、勾稽和交付在团队模式检查复核。
作业下载和离线联调工程导出在单机与团队都要求独立复核。
单机复核比较显示名称，个人豁免须理由并写入审计。
"""

from __future__ import annotations

import json
import time

from . import review_gate, team
from .workbench import checked

PENDING = "待复核"
APPROVED = "已复核"
RETURNED = "已退回"
SCHEMA = """
CREATE TABLE IF NOT EXISTS mapping_reviews(
 project TEXT NOT NULL, version INTEGER NOT NULL, author TEXT NOT NULL, state TEXT NOT NULL,
 reviewer TEXT NOT NULL DEFAULT '', reviewed INTEGER NOT NULL DEFAULT 0, opinion TEXT NOT NULL DEFAULT '',
 PRIMARY KEY(project,version), FOREIGN KEY(project,version) REFERENCES mapping_books(project,version)
);
"""


def _state(db, project, version):
    row = db.execute(
        "SELECT state FROM mapping_reviews WHERE project=? AND version=?", (project, version)
    ).fetchone()
    # 本功能上线前的版本没有复核记录，按待复核处理。
    return row["state"] if row else PENDING


def register(db, project, version, author="", reviewer="", opinion=""):
    """登记新版本。已有独立复核的流程可以带入结论，但不能替未复核的基线背书。"""
    approved = (
        bool(author and reviewer)
        and not team.same_name(author, reviewer)
        and team.enabled(db)
        and (version == 1 or _state(db, project, version - 1) == APPROVED)
    )
    db.execute(
        "INSERT INTO mapping_reviews VALUES(?,?,?,?,?,?,?)",
        (
            project,
            version,
            author,
            APPROVED if approved else PENDING,
            reviewer if approved else "",
            int(time.time()) if approved else 0,
            opinion if approved else "",
        ),
    )


def _authors(db, project, version):
    """返回上一复核版本之后的全部编制人，避免借他人的后续版本批准自己的改动。"""
    base = db.execute(
        "SELECT coalesce(max(version),0) FROM mapping_reviews WHERE project=? AND version<? AND state=?",
        (project, version, APPROVED),
    ).fetchone()[0]
    return [
        r["author"]
        for r in db.execute(
            "SELECT author FROM mapping_reviews WHERE project=? AND version>? AND version<=? AND author<>''",
            (project, base, version),
        )
    ]


def decide(db, project, person, body):
    version = body.get("version")
    if (
        type(version) is not int
        or not db.execute(
            "SELECT 1 FROM mapping_books WHERE project=? AND version=?", (project, version)
        ).fetchone()
    ):
        raise ValueError("该项目没有这个版本")
    decision = body.get("decision")
    if decision not in (APPROVED, RETURNED):
        raise ValueError("请选择通过或退回")
    opinion = checked(body.get("opinion", ""), 500)
    if len(opinion) < 2 or body.get("confirmed") is not True:
        raise ValueError("请核对本版口径并填写复核意见")
    if _state(db, project, version) == APPROVED:
        raise ValueError("该版本已经复核通过，如需调整请保存新版本")
    authors = _authors(db, project, version)
    if person:
        person.require(project, "accept")
        reviewer = person.name
        if any(team.same_name(reviewer, name) for name in authors):
            raise team.Denied("本版包含您编制且尚未复核的改动，请由另一位成员复核，或先逐版复核")
    else:
        if team.enabled(db):
            raise ValueError("请先登录后再登记独立复核")
        reviewer_name = checked(body.get("actor", ""), 40)
        matched = next((name for name in authors if review_gate.same_name(name, reviewer_name)), "")
        submitter = matched or (authors[-1] if authors else "")
        reviewer = review_gate.require_independent(
            db, project, "mapping", f"V{version}", submitter, reviewer_name, body
        )
    db.execute(
        """INSERT INTO mapping_reviews VALUES(?,?,'',?,?,?,?) ON CONFLICT(project,version) DO UPDATE SET
           state=excluded.state,reviewer=excluded.reviewer,reviewed=excluded.reviewed,opinion=excluded.opinion""",
        (project, version, decision, reviewer, int(time.time()), opinion),
    )


def blocker(db, project, version):
    if not team.enabled(db):
        return ""
    state = _state(db, project, version)
    return "" if state == APPROVED else f"工作簿 V{version} {state}，请先由另一位成员复核取数口径"


def export_blocker(db, project, version):
    """作业下载和离线工程导出使用的复核门禁，单机与团队都执行。"""
    state = _state(db, project, version)
    if state == APPROVED:
        return ""
    if team.enabled(db):
        return f"工作簿 V{version} {state}，请先由另一位成员复核取数口径"
    return f"工作簿 V{version} {state}，下载或导出前须由另一复核身份确认"


def require(db, project, version):
    if reason := blocker(db, project, version):
        raise ValueError(reason)


def require_export(db, project, version):
    if reason := export_blocker(db, project, version):
        raise ValueError(reason)


def require_material(db, project, key):
    """核对送测材料的来源版本。重新上传同一份联调结果时，同样适用。"""
    if not team.enabled(db):
        return
    versions = {
        json.loads(r["config"])["version"]
        for r in db.execute(
            """SELECT r.config FROM materials s JOIN materials m ON m.project=s.project AND m.sha=s.sha
               JOIN extract_runs r ON r.output=m.id AND r.project=m.project WHERE s.project=? AND s.id=?
               UNION ALL
               SELECT g.config FROM materials s JOIN materials m ON m.project=s.project AND m.sha=s.sha
               JOIN extract_merges g ON g.output=m.id AND g.project=m.project WHERE s.project=? AND s.id=?""",
            (project, key, project, key),
        )
    }
    reasons = [blocker(db, project, v) for v in sorted(versions)]
    if reasons and all(reasons):
        raise ValueError(reasons[-1])
