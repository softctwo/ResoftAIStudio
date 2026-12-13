"""Project-only mapping selections. Resume unchanged decisions, never silently replace current edits."""

import json
import time
from uuid import uuid4

from . import interview_form as form, source_rank as rank
from .etl_runtime import dump
from .reconciliation import required
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS source_drafts(
 id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),scene TEXT,
 system_key TEXT,table_name TEXT,book INTEGER,asset TEXT NOT NULL REFERENCES customer_versions(id),
 actor TEXT,created INTEGER,note TEXT,amount INTEGER,fingerprint TEXT UNIQUE,content BLOB,
 FOREIGN KEY(project,book) REFERENCES mapping_books(project,version)
);
CREATE INDEX IF NOT EXISTS source_drafts_key ON source_drafts(project,scene,system_key,table_name,created);
"""


def scope(project, match, src):
    return (project, match["scene"], src["system_key"], match["table"])


def recent(db, project, match, src):
    return [
        dict(r)
        for r in db.execute(
            """SELECT d.id,d.book,d.actor,d.created,d.note,d.amount,v.version
        FROM source_drafts d JOIN customer_versions v ON d.asset=v.id WHERE d.project=? AND d.scene=?
        AND d.system_key=? AND d.table_name=? ORDER BY d.created DESC,d.rowid DESC LIMIT 40""",
            scope(project, match, src),
        )
    ]


def _target(book, r):
    tid, sid, fid = r.key
    return form.digest([book.tables[tid], book.scenes[sid][1], book.fields[tid][fid][1], r.values])


def _definitions(db, src, table):
    return {
        r["field"]: form.digest(list(r))
        for r in db.execute(
            """SELECT field,datatype,name,table_label,nullable,is_key,domain,note
         FROM customer_fields WHERE asset=? AND table_name=? AND status!='移除'""",
            (src["id"], table),
        )
    }


def save(db, project, match, src, book, records, picks, body):
    actor = required(body.get("actor"), 40, "请填写经办人")
    note = checked(body.get("note", ""), 180)
    sources = _definitions(db, src, match["table"])
    values = []
    for t in match["rows"]:
        if t["id"] not in picks:
            continue
        p = picks[t["id"]]
        values.append(
            dict(
                id=t["id"],
                target=t["field"],
                field=p["field"],
                direct=p["direct"],
                definition=_target(book, records[t["id"]]),
                origin=sources[p["field"]],
                safe=t["safe"],
                count=t["total"],
            )
        )
    digest = form.digest([project, match["token"], values, actor, note])
    existing = db.execute(
        "SELECT id FROM source_drafts WHERE project=? AND fingerprint=?", (project, digest)
    ).fetchone()
    ident = existing["id"] if existing else uuid4().hex
    if not existing:
        db.execute(
            """INSERT INTO source_drafts VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                ident,
                *scope(project, match, src),
                book.version,
                src["id"],
                actor,
                int(time.time()),
                note,
                len(values),
                digest,
                dump(values),
            ),
        )
    return dict(id=ident, items=recent(db, project, match, src), duplicate=bool(existing))


def resume(db, project, match, src, book, records, body):
    row = db.execute(
        """SELECT * FROM source_drafts WHERE project=? AND scene=? AND system_key=? AND table_name=? AND id=?""",
        (*scope(project, match, src), checked(body.get("draft"), 40)),
    ).fetchone()
    if not row:
        raise ValueError("请选择本项目、当前场景与源表对应的草稿")
    sources = _definitions(db, src, match["table"])
    targets = {r["id"]: r for r in match["rows"]}
    cols = {c["field"]: c for c in match["columns"]}
    picks = []
    skipped = []
    for prev in json.loads(row["content"]):
        key = prev["id"]
        field = prev["field"]
        t = targets.get(key)
        if not t or t["locked"]:
            reason = t["locked"] if t else "目标已移除"
        elif prev["definition"] != _target(book, records[key]):
            reason = "目标、场景或已有取数已变化"
        elif prev["origin"] != sources.get(field):
            reason = "来源定义变化或移除"
        elif prev["safe"] != t["safe"] or prev["count"] != t["total"]:
            reason = "候选范围或风险发生变化"
        else:
            review = rank.review(book, t, src, match["table"], cols[field])
            reason = review["block"] or ("需重新核实直取" if prev["direct"] and not review["direct"] else "")
            if not reason:
                picks.append(dict(id=key, field=field, direct=prev["direct"], review=review))
                continue
        skipped.append(dict(target=prev["target"], field=field, reason=reason))
    return dict(picks=picks, skipped=skipped)
