"""Versioned Mapping interviews and pinned metadata suggestions inside one customer project."""

from __future__ import annotations

import datetime as dt
import json
import time
from uuid import uuid4
import zlib

from . import (
    etl_design,
    interview_form as form,
    interview_match,
    interview_merge,
    mapping_store,
    meta_lineage,
)
from . import operations, requirements
from .etl_runtime import dump
from .reconciliation import required
from .workbench import checked

from . import source_drafts, mapping_agent

SCHEMA = (
    mapping_agent.SCHEMA
    + source_drafts.SCHEMA
    + """
CREATE TABLE IF NOT EXISTS interviews (
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id), base INTEGER NOT NULL, digest TEXT,
 title TEXT, owner TEXT, due TEXT, actor TEXT, created INTEGER, scenes TEXT, amount INTEGER, ended INTEGER DEFAULT 0,
 FOREIGN KEY(project,base) REFERENCES mapping_books(project,version)
);
CREATE INDEX IF NOT EXISTS interviews_project ON interviews(project,created);
CREATE TABLE IF NOT EXISTS interview_changes (
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id), form TEXT REFERENCES interviews(id),
 asset TEXT REFERENCES customer_versions(id), title TEXT NOT NULL, version INTEGER, created INTEGER, actor TEXT,
 note TEXT, details BLOB, summary TEXT, UNIQUE(project,version),
 FOREIGN KEY(project,version) REFERENCES mapping_books(project,version)
);
CREATE INDEX IF NOT EXISTS interview_source ON interview_changes(form);
CREATE TABLE IF NOT EXISTS interview_status (
 form TEXT REFERENCES interviews(id), actor TEXT, created INTEGER, note TEXT, ended INTEGER);
CREATE TABLE IF NOT EXISTS interview_exports (
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id),
 form TEXT REFERENCES interviews(id), actor TEXT, created INTEGER,
 masked INTEGER, followup INTEGER, scope TEXT);
CREATE INDEX IF NOT EXISTS interview_exports_form ON interview_exports(project,form,created);
"""
)
FIELDS = ("id", "title", "version", "created", "actor", "note", "form", "asset")


def _actor(body):
    return required(body.get("actor"), 40, "请填写操作人")


def _today():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date().isoformat()


def _load(db, project, version=None):
    version, raw = meta_lineage.load(db, project, version)
    if not version:
        raise ValueError("请先保存标准工作簿版本")
    return etl_design.Workbook(raw, version, _today()), raw


def _scenes(body, book):
    ids = body.get("scenes")
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= 1000
        or not all(isinstance(k, str) and k in book.scenes for k in ids)
        or len(ids) != len(set(ids))
    ):
        raise ValueError("请选择 1 到 1,000 个有效且不重复的取数场景")
    if type(body.get("version")) is not int or book.version != body["version"]:
        raise ValueError("工作簿已更新，请刷新后重新选择")
    return ids


def _find(db, project, body):
    row = db.execute(
        "SELECT * FROM interviews WHERE project=? AND id=?", (project, checked(body.get("id"), 40))
    ).fetchone()
    if not row:
        raise ValueError("项目中找不到该访谈批次")
    return row


def _original(db, project, body):
    row = _find(db, project, body)
    if row["ended"]:
        raise ValueError("该访谈已结束，请重新开放后再处理")
    book, _ = _load(db, project, row["base"])
    if row["digest"] != book.digest:
        raise ValueError("发出时工作簿摘要与归档不一致，请核实")
    ids = json.loads(row["scenes"])
    return row, book, ids, form.collect(book, ids)


def _index(db, project):
    version, raw = meta_lineage.load(db, project)
    book = etl_design.Workbook(raw, version, _today()) if version else None
    assets = [
        dict(a)
        for a in db.execute(
            """SELECT id,system,version FROM customer_versions v
        WHERE project=? AND version=(SELECT MAX(version) FROM customer_versions x
        WHERE x.project=v.project AND x.system_key=v.system_key) ORDER BY system""",
            (project,),
        )
    ]
    rounds = []
    for r in db.execute(
        """SELECT f.*,(SELECT count(*) FROM interview_changes c WHERE c.form=f.id) replies
         FROM interviews f WHERE project=? ORDER BY ended=0 DESC,created DESC,rowid DESC LIMIT 500""",
        (project,),
    ):
        rounds.append(
            {
                k: r[k]
                for k in (
                    "id",
                    "base",
                    "title",
                    "owner",
                    "due",
                    "actor",
                    "created",
                    "amount",
                    "ended",
                    "replies",
                )
            }
            | dict(scenes=json.loads(r["scenes"]))
        )
    changes = [
        {k: r[k] for k in FIELDS} | dict(summary=json.loads(r["summary"]))
        for r in db.execute(
            "SELECT id,title,version,created,actor,note,form,asset,summary FROM interview_changes WHERE project=? ORDER BY version DESC LIMIT 500",
            (project,),
        )
    ]
    return dict(
        version=version,
        name=book.name if book else "",
        scenes=form.overview(book) if book else [],
        assets=assets,
        rounds=rounds,
        changes=changes,
        todos=interview_draft.list_todos(db, project, {}),
        todoForms=interview_draft.forms_with_todos(db, project),
    )


def _batch_title(title, index, total):
    if total == 1:
        return title
    suffix = f"（{index}/{total}）"
    return title[: 90 - len(suffix)] + suffix


def _insert(db, project, book, ids, title, owner, due, actor):
    records = form.collect(book, ids)
    key = uuid4().hex
    now = int(time.time())
    db.execute(
        """INSERT INTO interviews(id,project,base,digest,title,owner,due,actor,created,scenes,amount)
                  VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        (key, project, book.version, book.digest, title, owner, due, actor, now, dump(ids), len(records)),
    )
    db.execute("INSERT INTO interview_status VALUES(?,?,?,?,0)", (key, actor, now, "创建访谈"))
    return key


def split_plan(db, project, body):
    book, _ = _load(db, project)
    return form.suggest_split(book, _scenes(body, book))


def create(db, project, body):
    book, _ = _load(db, project)
    ids = _scenes(body, book)
    if body.get("confirmed") is not True:
        raise ValueError("请核实场景范围与使用授权")
    title = required(body.get("title"), 90, "请填写访谈主题")
    owner = required(body.get("owner"), 40, "请填写访谈责任人")
    due = requirements.due(body.get("due", ""))
    actor = _actor(body)
    plan = form.suggest_split(book, ids)
    if plan["blocked"]:
        raise ValueError(plan["blocked"])
    if plan["over"] and body.get("split") is not True:
        raise ValueError(
            f"所选范围共 {plan['links']} 条取数映射、{plan['rows']} 行记录，"
            f"超过每批 5,000 条取数映射或 15,000 行。已按场景建议拆成 {len(plan['batches'])} 批，请确认后拆批创建"
        )
    groups = plan["batches"]
    keys = [
        _insert(db, project, book, batch["scenes"], _batch_title(title, i, len(groups)), owner, due, actor)
        for i, batch in enumerate(groups, 1)
    ]
    return dict(id=keys[0], ids=keys)


def toggle(db, project, body):
    row = _find(db, project, body)
    ended = body.get("ended")
    if type(ended) is not bool or bool(row["ended"]) == ended:
        raise ValueError("访谈状态已有变化，请刷新")
    note = required(body.get("note"), 300, "请填写访谈结论或重新开放原因")
    now = int(time.time())
    db.execute("UPDATE interviews SET ended=? WHERE id=?", (int(ended), row["id"]))
    db.execute(
        "INSERT INTO interview_status VALUES(?,?,?,?,?)", (row["id"], _actor(body), now, note, int(ended))
    )
    return dict(id=row["id"])


def _review(db, project, op, body):
    latest, raw = _load(db, project)
    method = checked(body.get("method"), 20)
    asset_id = None
    form_id = None
    info = None
    formulas = []
    if method == "answer":
        row, base, ids, records = _original(db, project, body)
        updates, formulas = form.parse(row, records, body.get("encoded"), body.get("solidify") is True)
        plan = interview_merge.Plan(base, latest, records, ids, updates)
        form_id = row["id"]
        title = "访谈回填 · " + row["title"]
        identity = [project, form_id, row["digest"], formulas]
    elif method == "match":
        ids = _scenes(body, latest)
        records = form.collect(latest, ids)
        updates, hints, concerns, info = interview_match.suggestions(db, project, body.get("asset"), records)
        plan = interview_merge.Plan(latest, latest, records, ids, updates, hints)
        plan.rows.extend(concerns)
        asset_id = info["id"]
        title = "字典匹配 · " + info["system"] + f" V{info['version']}"
        identity = [project, asset_id, info["digest"], ids]
    else:
        raise ValueError("请选择访谈答复或客户字典匹配")
    preview = plan.public(identity)
    if op == "preview":
        return preview | dict(source=info, title=title, formulas=formulas if method == "answer" else [])
    if preview["token"] != body.get("token"):
        raise ValueError("工作簿、答复或来源已变化，请重新预检")
    selected = body.get("selected")
    summary = plan.merge(raw, selected)
    stamp = form.digest([preview["token"], selected, summary])
    if op == "impact":
        return dict(stamp=stamp, summary=summary)
    if body.get("confirmed") is not True or stamp != body.get("stamp"):
        raise ValueError("请预检并确认所选修改及其影响范围")
    if summary["regressions"] and body.get("acceptImpact") is not True:
        raise ValueError("请单独确认此前通过预检、回填后需要重新修正的场景")
    actor = _actor(body)
    note = required(body.get("note"), 500, "请填写答复或采纳依据")
    entry = uuid4().hex
    accepted = set(selected)
    snapshot = {
        "source": info,
        "from": latest.version,
        "items": [r for r in plan.rows if r["id"] in accepted],
        "formulas": formulas if method == "answer" else [],
    }
    result = mapping_store.save_in(
        db, project, raw, latest.version, f"{title} · {len(selected)} 行 · {actor}"[:160], author=actor
    )
    version = result["versions"][0]["version"]
    db.execute(
        "INSERT INTO interview_changes VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            entry,
            project,
            form_id,
            asset_id,
            title,
            version,
            int(time.time()),
            actor,
            note,
            zlib.compress(dump(snapshot).encode(), 4),
            dump(summary),
        ),
    )
    if form_id:
        interview_draft.retire_applied(
            db,
            project,
            form_id,
            {item["subject"] for item in plan.rows if item["id"] in accepted},
        )
    return dict(id=entry, version=version, summary=summary)


def _exporter(body, person):
    if person is not None and getattr(person, "name", ""):
        return checked(person.name, 40)
    return _actor(body)


def export_form(db, project, body, person=None):
    """导出访谈表。默认脱敏；含原文须确认范围，并记录导出人和范围。"""
    followup = body.get("followup") is True
    masked = body.get("mask") is not False
    actor = _exporter(body, person)
    if masked:
        scope = checked(body.get("scope") or "脱敏导出", 200)
    else:
        if body.get("confirmed") is not True:
            raise ValueError("导出含原文的访谈表前，请确认授权范围")
        scope = required(body.get("scope"), 200, "请填写导出范围")
    if followup:
        book = interview_draft.followup(db, project, body, mask=masked)
        form_id = checked(body.get("id"), 40)
    else:
        row, _, _, records = _original(db, project, body)
        book = form.workbook(row, records, mask=masked)
        form_id = row["id"]
    db.execute(
        "INSERT INTO interview_exports VALUES(?,?,?,?,?,?,?,?)",
        (uuid4().hex, project, form_id, actor, int(time.time()), int(masked), int(followup), scope),
    )
    return book


def handle(service, body, person=None):
    project = checked(body.get("project"), 50)
    op = checked(body.get("op"), 20)
    from . import source_design

    if op in mapping_agent.OPS:
        return mapping_agent.handle(service, project, op, body, person)
    with service.db() as db:
        db.execute(
            "BEGIN IMMEDIATE"
            if op in ("create", "toggle", "apply", "sourceApply", "sourceDraft", "draftSave", "download")
            else "BEGIN"
        )
        operations._require_project(db, project)
        if op in source_design.OPS:
            return source_design.handle(db, project, op, body)
        if op == "index":
            return _index(db, project)
        if op == "history":
            r = _find(db, project, body)
            events = [
                dict(x) | dict(kind="status")
                for x in db.execute(
                    """SELECT actor,created,note,ended FROM interview_status
            WHERE form=? ORDER BY rowid DESC""",
                    (r["id"],),
                )
            ]
            events.extend(
                dict(
                    actor=row["actor"],
                    created=row["created"],
                    note=("脱敏导出" if row["masked"] else "含原文导出")
                    + (" · 追问清单" if row["followup"] else " · 访谈表")
                    + " · "
                    + row["scope"],
                    ended=0,
                    kind="export",
                )
                for row in db.execute(
                    """SELECT actor,created,masked,followup,scope FROM interview_exports
            WHERE form=? ORDER BY created DESC, rowid DESC""",
                    (r["id"],),
                )
            )
            events.sort(key=lambda item: item["created"], reverse=True)
            return events
        if op == "change":
            r = db.execute(
                "SELECT details FROM interview_changes WHERE project=? AND id=?",
                (project, checked(body.get("id"), 40)),
            ).fetchone()
            if not r:
                raise ValueError("本项目中找不到此记录")
            return json.loads(zlib.decompress(r["details"]))
        if op == "split":
            return split_plan(db, project, body)
        if op == "create":
            return create(db, project, body)
        if op == "toggle":
            return toggle(db, project, body)
        if op == "download":
            return export_form(db, project, body, person)
        if op in ("preview", "impact", "apply"):
            return _review(db, project, op, body)
        if op in interview_draft.OPS:
            return interview_draft.handle(db, project, op, body)
        raise ValueError("未知访谈操作")


# 草稿模块依赖本模块的批次读取，放在文件末尾避免循环导入。
from . import interview_draft  # noqa: E402
