"""专业知识库公司范围发布前的敏感筛查。

作者：张彦龙
项目内资料仍只在本项目可见。公司范围发布复用交付经验库的筛查规则，并保存命中清单。
"""

from __future__ import annotations

import json
import time

from . import knowledge, knowledge_screen


def text_of(db, row):
    parts = [row["title"] or "", row["filename"] or "", row["metadata"] or "", row["summary"] or ""]
    for page in db.execute("SELECT text FROM atlas_pages WHERE doc=? ORDER BY n", (row["id"],)):
        parts.append(page["text"] or "")
    return "\n".join(parts)


def inspect_doc(db, row):
    return knowledge_screen.inspect(db, text_of(db, row), row["project"], knowledge.SENSITIVE)


def remember(db, doc, hits):
    db.execute(
        "INSERT OR REPLACE INTO atlas_screen_hits(doc,hits,updated) VALUES(?,?,?)",
        (doc, json.dumps(hits, ensure_ascii=False), int(time.time())),
    )


def saved(db, doc):
    row = db.execute("SELECT hits FROM atlas_screen_hits WHERE doc=?", (doc,)).fetchone()
    if not row:
        return []
    try:
        data = json.loads(row["hits"] if hasattr(row, "keys") else row[0])
    except (TypeError, ValueError):
        return []
    return data if isinstance(data, list) else []


def guard(db, row, body, actor):
    if row["space"] != "*":
        return ""
    hits = inspect_doc(db, row)
    remember(db, row["id"], hits)
    reason = knowledge_screen.enforce(hits, body)
    if reason:
        knowledge_screen.audit(db, row["project"], row["title"], actor, reason, hits)
    return reason
