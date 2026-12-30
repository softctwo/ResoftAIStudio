"""从已导入答复生成修订草稿。已确认行写入新版本，未确认项保留为待办。"""

from __future__ import annotations

from copy import deepcopy
import json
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
    updates, formulas = form.parse(row, records, body.get("encoded"), body.get("solidify") is True)
    plan = interview_merge.Plan(base, latest, records, ids, updates)
    preview = plan.public([project, row["id"], row["digest"], formulas])
    selected = [item["id"] for item in plan.rows if item["status"] == "可回填"]
    return latest, raw, row, ids, plan, preview, selected, formulas


def _book_after(latest, raw, plan, selected):
    draft = deepcopy(raw)
    summary = None
    if selected:
        summary = plan.merge(draft, selected)
        book = etl_design.Workbook(mapping_store._validate(draft), latest.version + 1, latest.date)
    else:
        book = latest
    return book, summary


def _reply_todos(plan):
    items = []
    seen = set()
    for item in plan.rows:
        held = item.get("held") or []
        if item["status"] in ("待核实", "并发冲突"):
            reason = item["status"] + " · " + item["reason"]
            extra = [name for name in held if name not in item["reason"]]
            if item["status"] == "待核实" and extra:
                reason += "；未写入冲突列 " + "、".join(extra)
        elif held:
            reason = "并发冲突 · 未写入冲突列 " + "、".join(held)
        else:
            continue
        key = (item["sheet"], item["row"], reason)
        if key in seen:
            continue
        seen.add(key)
        items.append(
            dict(
                sheet=item["sheet"],
                row=item["row"],
                subject=item["subject"],
                reason=reason,
            )
        )
    return items


def _gap_todos(book, ids):
    items = []
    seen = set()
    tables = set()
    for key in ids:
        scene = book.scenes.get(key)
        if not scene:
            continue
        table_id = scene[1][1]
        if table_id not in tables:
            tables.add(table_id)
            table = book.tables.get(table_id)
            if not table or not table[1]:
                items.append(
                    dict(
                        sheet="目标表目录",
                        row=book.table_lines.get(table_id, 0),
                        subject=table_id,
                        reason="仍缺：目标表",
                    )
                )
        fields = book.fields.get(table_id, {})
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


def _todos(book, ids, plan):
    return _reply_todos(plan) + _gap_todos(book, ids)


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
        rows = [
            dict(r)
            for r in db.execute(
                """SELECT form,sheet,row,subject,reason,created FROM interview_todos
            WHERE project=? AND form=? ORDER BY created DESC, row""",
                (project, checked(form_id, 40)),
            )
        ]
    else:
        rows = [
            dict(r)
            for r in db.execute(
                """SELECT form,sheet,row,subject,reason,created FROM interview_todos
            WHERE project=? ORDER BY created DESC, row LIMIT 500""",
                (project,),
            )
        ]
    if not rows:
        return []
    latest, _ = interviews._load(db, project)
    grouped = {}
    for item in rows:
        grouped.setdefault(item["form"], []).append(item)
    refreshed = []
    for key, items in grouped.items():
        form_row = db.execute("SELECT scenes FROM interviews WHERE project=? AND id=?", (project, key)).fetchone()
        ids = json.loads(form_row["scenes"]) if form_row else []
        kept = [item for item in items if not item["reason"].startswith("仍缺")]
        created = items[0]["created"]
        current = kept + [
            dict(form=key, created=created, **gap) for gap in _gap_todos(latest, ids)
        ]
        refreshed.extend(current)
    return refreshed


def preview(db, project, body):
    latest, raw, row, ids, plan, view, selected, formulas = _plan(db, project, body)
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
        formulas=formulas,
    )


def save(db, project, body):
    if body.get("confirmed") is not True:
        raise ValueError("请确认已核对修订草稿和待办项")
    latest, raw, row, ids, plan, view, selected, formulas = _plan(db, project, body)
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
            "formulas": formulas,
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


def _todo_tokens(item, current):
    """按对象标识匹配待办，避免工作簿重排后仍用旧行号。"""
    subject = item["subject"]
    matched = []
    for token, record in current.items():
        if form.LAYOUT[record.sheet].sheet != item["sheet"]:
            continue
        names = {record.where}
        if record.fixed:
            names.add(record.fixed[0])
        if record.sheet == 3 and len(record.fixed) >= 2:
            names.add(record.fixed[0] + " · " + record.fixed[1])
        if subject in names or record.where.startswith(subject + " · "):
            matched.append(token)
    return matched


def _field_token(record):
    if record.sheet != 3:
        return None
    tid, _sid, fid = record.key
    return form.digest([1, (tid, fid)])[:24]


def forms_with_todos(db, project):
    """列出仍有未确认项的批次，不受项目待办展示上限影响。"""
    forms = [
        row[0]
        for row in db.execute("SELECT DISTINCT form FROM interview_todos WHERE project=?", (project,))
    ]
    return [form_id for form_id in forms if list_todos(db, project, dict(id=form_id))]


def retire_applied(db, project, form_id, subjects):
    """采纳后去掉已处理的答复待办，并按当前工作簿重算缺项。"""
    stored = [
        dict(r)
        for r in db.execute(
            """SELECT sheet,row,subject,reason FROM interview_todos
            WHERE project=? AND form=?""",
            (project, form_id),
        )
    ]
    if not stored:
        return
    latest, _ = interviews._load(db, project)
    form_row = db.execute(
        "SELECT scenes FROM interviews WHERE project=? AND id=?", (project, form_id)
    ).fetchone()
    ids = json.loads(form_row["scenes"]) if form_row else []
    kept = [
        item
        for item in stored
        if not item["reason"].startswith("仍缺") and item["subject"] not in subjects
    ]
    _store(db, project, form_id, kept + _gap_todos(latest, ids))


def followup(db, project, body, mask=True):
    """按未确认待办生成追问清单。答复仍导入原批次，走同一预检与审计。"""
    row, _base, ids, issued = interviews._original(db, project, body)
    todos = list_todos(db, project, dict(id=row["id"]))
    if not todos:
        raise ValueError("当前没有未确认项，无需生成追问清单")
    latest, _ = interviews._load(db, project)
    current = form.collect(latest, ids, strict=False)
    wanted = set()
    kept = []
    for item in todos:
        tokens = [token for token in _todo_tokens(item, current) if token in issued]
        if "目标定义" in item["reason"]:
            for token in list(tokens):
                field = _field_token(current[token])
                if field and field in issued:
                    tokens.append(field)
        if not tokens:
            continue
        wanted.update(tokens)
        kept.append((item, tokens))
    records = {token: record for token, record in issued.items() if token in wanted}
    if not records:
        raise ValueError("未确认项已不在本批发出范围内，请重新创建访谈")
    positions = {}
    counts = {}
    for token, record in records.items():
        counts[record.sheet] = counts.get(record.sheet, 0) + 1
        positions[token] = (form.LAYOUT[record.sheet].name, counts[record.sheet] + 1)
    listed = []
    seen = set()
    for item, tokens in kept:
        for token in tokens:
            if token not in positions or token in seen:
                continue
            seen.add(token)
            sheet, line = positions[token]
            listed.append(
                dict(sheet=sheet, row=line, subject=item["subject"], reason=item["reason"])
            )
    return form.workbook(row, records, followup=listed, mask=mask)


def handle(db, project, op, body):
    if op == "todos":
        return list_todos(db, project, body)
    if op == "draftPreview":
        return preview(db, project, body)
    if op == "draftSave":
        return save(db, project, body)
    raise ValueError("未知访谈操作")
