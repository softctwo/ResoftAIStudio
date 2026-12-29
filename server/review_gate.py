"""单机与团队共用的独立复核门禁。作者：张彦龙

需求验收、规则发布和应用发布都不得由提交人自行复核。
个人豁免必须写明理由，并写入审计表。
"""

from __future__ import annotations

import time

from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS review_audits(
 id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT NOT NULL, kind TEXT NOT NULL,
 subject TEXT NOT NULL, actor TEXT NOT NULL, reviewer TEXT NOT NULL,
 action TEXT NOT NULL, reason TEXT NOT NULL, created INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS review_audits_project ON review_audits(project, created);
"""


def same_name(left, right):
    return (left or "").strip().casefold() == (right or "").strip().casefold() and bool((left or "").strip())


def audit(db, project, kind, subject, actor, reviewer, action, reason=""):
    db.execute(
        "INSERT INTO review_audits(project,kind,subject,actor,reviewer,action,reason,created) VALUES(?,?,?,?,?,?,?,?)",
        (project, kind, subject, actor or "", reviewer or "", action, reason or "", int(time.time())),
    )


def require_independent(db, project, kind, subject, submitter, reviewer, body):
    """提交人与复核人必须不同。个人豁免须 confirmed、理由，并留审计。"""
    reviewer = checked(reviewer, 40)
    if not reviewer:
        raise ValueError("请填写与提交人不同的复核身份")
    if not same_name(submitter, reviewer):
        return reviewer
    if body.get("exempt") is True:
        reason = checked(body.get("reason", ""), 200)
        if len(reason) < 4 or body.get("confirmed") is not True:
            raise ValueError("个人豁免须确认并填写不少于 4 个字的理由")
        audit(db, project, kind, subject, submitter, reviewer, "豁免", reason)
        return reviewer
    raise ValueError("不得自审自发，请由另一复核身份处理；确需本人处理时请登记带理由的个人豁免")


def require_note(note, message="请填写复核意见"):
    text = checked(note, 800)
    if len(text) < 2:
        raise ValueError(message)
    return text
