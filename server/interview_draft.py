"""从已导入答复生成修订草稿。已确认行写入新版本，未确认项保留为待办。"""

from __future__ import annotations

from copy import deepcopy
import time
from uuid import uuid4
import zlib

from . import etl_design, interview_form as form, interview_merge, interviews, mapping_store
from .etl_runtime import dump
from .reconciliation import required
from .workbench import checked

OPS = ("draftPreview", "draftSave", "todos")
SCHEMA = """
CREATE TABLE IF NOT EXISTS interview_todos (
 id TEXT PRIMARY KEY, project TEXT NOT NULL, form TEXT NOT NULL,
 sheet TEXT, row INTEGER, subject TEXT, reason TEXT, created INTEGER
);
CREATE INDEX IF NOT EXISTS interview_todos_form ON interview_todos(form);
"""


def _plan(db, project, body):
    latest, raw = interviews._load(db, project)
    row, base, ids, records = interviews._original(db, project, body)
    updates = form.parse(row, records, body.get("encoded"))
    plan = interview_merge.Plan(base, latest, records, ids, updates)
    preview = plan.public([project, row["id"], row["digest"]])
    selected = [item["id"] for item in plan.rows if item["status"] == "可回填"]
    return latest, raw, row, ids, plan, preview, selected


def _book_after(latest, raw, plan, selected):
    draft = deepcopy(raw)
    summary = None
    if selected:
        summary = plan.merge(draft, selected)
        book = etl_design.Workbook(mapping_store._validate(draft), latest.version + 1, latest.date)
    else:
        book = latest
    return book, summary


def _todos(book, ids, plan):
    items = []
    seen = set()
    for item in plan.rows:
        if item["status"] in ("待核实", "并发冲突"):
            key = (item["sheet"], item["row"], item["reason"])
            if key in seen:
                continue
            seen.add(key)
            items.append(
                dict(
                    sheet=item["sheet"],
                    row=item["row"],
                    subject=item["subject"],
                    reason=item["status"] + " · " + item["reason"],
                )
            )
    for key in ids:
        scene = book.scenes.get(key)
        if not scene:
            continue
        fields = book.fields.get(scene[1][1], {})
        for row_no, link in book.links.get(key, []):
            field = fields.get(link[1])
            missing = form.gaps(book, link, field[1] if field else ["", "", "", "", "", "", ""])
            if not missing:
                continue
            subject = key + " · " + link[1]
            reason = "仍缺：" + "、".join(missing)
            mark = ("字段映射", row_no, reason)
            if mark in seen:
                continue
            seen.add(mark)
            items.append(dict(sheet="字段映射", row=row_no, subject=subject, reason=reason))
    return items


def _precheck(book):
    view = book.review()
    return dict(
        version=view["version"],
        ready=view["ready"],
        fields=view["fields"],
        fixCount=view["fixCount"],
        issueCount=view["issueCount"],
        scenes=len(view["scenes"]),
    )


def _store(db, project, form_id, todos):
    now = int(time.time())
    db.execute("DELETE FROM interview_todos WHERE form=?", (form_id,))
    db.executemany(
        "INSERT INTO interview_todos VALUES(?,?,?,?,?,?,?,?)",
        [
            (uuid4().hex, project, form_id, item["sheet"], item["row"], item["subject"], item["reason"], now)
            for item in todos
        ],
    )


def list_todos(db, project, body):
    form_id = body.get("id")
    if form_id:
        interviews._find(db, project, body)
        rows = db.execute(
            """SELECT form,sheet,row,subject,reason,created FROM interview_todos
            WHERE project=? AND form=? ORDER BY created DESC, row""",
            (project, checked(form_id, 40)),
        )
    else:
        rows = db.execute(
            """SELECT form,sheet,row,subject,reason,created FROM interview_todos
            WHERE project=? ORDER BY created DESC, row LIMIT 500""",
            (project,),
        )
    return [dict(r) for r in rows]


def preview(db, project, body):
    latest, raw, row, ids, plan, view, selected = _plan(db, project, body)
    book, summary = _book_after(latest, raw, plan, selected)
    todos = _todos(book, ids, plan)
    return dict(
        id=row["id"],
        title=row["title"],
        version=latest.version,
        token=view["token"],
        confirmed=[item for item in plan.rows if item["status"] == "可回填"],
        todos=todos,
        summary=summary,
        precheck=_precheck(book),
    )


def save(db, project, body):
    if body.get("confirmed") is not True:
        raise ValueError("请确认已核对修订草稿和待办项")
    latest, raw, row, ids, plan, view, selected = _plan(db, project, body)
    if view["token"] != body.get("token"):
        raise ValueError("工作簿、答复或来源已变化，请重新生成草稿")
    actor = interviews._actor(body)
    note = required(body.get("note"), 500, "请填写答复或采纳依据")
    version = latest.version
    summary = None
    entry = None
    if selected:
        summary = plan.merge(raw, selected)
        if summary["regressions"] and body.get("acceptImpact") is not True:
            raise ValueError("请单独确认此前通过预检、回填后需要重新修正的场景")
        result = mapping_store.save_in(
            db,
            project,
            raw,
            latest.version,
            f"访谈修订草稿 · {row['title']} · {len(selected)} 行 · {actor}"[:160],
            author=actor,
        )
        version = result["versions"][0]["version"]
        entry = uuid4().hex
        snapshot = {
            "source": None,
            "from": latest.version,
            "items": [item for item in plan.rows if item["id"] in set(selected)],
        }
        db.execute(
            "INSERT INTO interview_changes VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                entry,
                project,
                row["id"],
                None,
                "访谈修订草稿 · " + row["title"],
                version,
                int(time.time()),
                actor,
                note,
                zlib.compress(dump(snapshot).encode(), 4),
                dump(summary),
            ),
        )
        book, _ = interviews._load(db, project, version)
    else:
        book = latest
    todos = _todos(book, ids, plan)
    _store(db, project, row["id"], todos)
    return dict(
        id=entry,
        version=version,
        saved=bool(selected),
        summary=summary,
        todos=todos,
        precheck=_precheck(book),
        next="源表联调",
    )


def handle(db, project, op, body):
    if op == "todos":
        return list_todos(db, project, body)
    if op == "draftPreview":
        return preview(db, project, body)
    if op == "draftSave":
        return save(db, project, body)
    raise ValueError("未知访谈操作")
