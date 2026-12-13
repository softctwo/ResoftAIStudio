"""One personal, revision-checked scratchpad per project. Formal records live in immutable handovers."""

from __future__ import annotations
import io
import json
import time
import zipfile
from . import dossier_sources as sources, folio_plan as plan, folio_word, handover, operations
from .etl_runtime import dump
from .workbench import checked

OPS = {"volumePlan", "volumeExcel", "volumeRead", "draft", "saveDraft", "draftZip"}


def load(db, project, member):
    row = db.execute(
        "SELECT version,data,updated FROM folio_drafts WHERE project=? AND member=?", (project, member)
    ).fetchone()
    return (
        dict(form=json.loads(row["data"]), updated=row["updated"], version=row["version"])
        if row
        else dict(form=None, version=0, updated=0)
    )


def save(db, project, body, member):
    from . import dossiers

    expected = body.get("expected")
    previous = load(db, project, member)
    if type(expected) is not int or expected != previous["version"]:
        raise ValueError("个人草稿已有新版本，请先核实另一窗口的修改")
    selected = dossiers._choose(body)
    choices = sources.inventory(db, project, set(selected))
    if set(choices) != set(selected):
        raise ValueError("部分成果已更新或不属于当前项目")
    scope = checked(body.get("scope"), 10)
    if scope not in ("client", "internal"):
        raise ValueError("请选择用途")
    parent = checked(body.get("parent", ""), 40)
    if parent:
        dossiers._row(db, project, parent)
    form = dict(
        stage=dossiers._profile(body.get("stage")),
        scope=scope,
        title=checked(body.get("title", ""), 100),
        note=checked(body.get("note", ""), 1200),
        outward=checked(body.get("outward", ""), 500),
        parent=parent,
        selected=selected,
        folio=plan.profile(body.get("folio")),
    )
    # Keep text and evidence keys, never inherit release intent or a confirmation.
    for v in form["folio"]["volumes"]:
        v["share"] = False
    db.execute(
        """INSERT INTO folio_drafts VALUES(?,?,?,?,?) ON CONFLICT(project,member) DO UPDATE SET
          version=excluded.version,updated=excluded.updated,data=excluded.data""",
        (project, member, expected + 1, int(time.time()), dump(form)),
    )
    return load(db, project, member)


def proof_copy(info, stamp):
    if not info.get("folio"):
        raise ValueError("请先编排成套文档")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for group, part in (("internal", "内部草稿"), ("client", "对外校样")):
            for doc in info["folio"][group]:
                no, label, *_ = plan.SPECS[doc["code"]]
                z.writestr(f"仅限内部/{part}/{no}_{label}.docx", folio_word.render(doc, stamp, draft=True))
    buffer.seek(0)
    return handover.Download(
        buffer, len(buffer.getbuffer()), "RegPilot-Proof-Internal-" + stamp[:12] + ".zip"
    )


def handle(service, body, person, project, op):
    from . import dossiers

    member = person.id if person else ""
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE" if op == "saveDraft" else "BEGIN")
        operations._require_project(db, project)
        if op == "draft":
            return load(db, project, member)
        if op == "saveDraft":
            return save(db, project, body, member)
        if op == "volumePlan":
            keys = dossiers._choose(body)
            items = sources.inventory(db, project, set(keys))
            if set(items) != set(keys):
                raise ValueError("请刷新本项目成果后再编制")
            counts, _ = sources.ledger(db, project)
            db.commit()
            return plan.advise(list(items.values()), counts, body.get("model") is True)
        if op == "volumeRead":
            return plan.parse_excel(checked(body.get("filename"), 180), body.get("data", ""))
        if op == "volumeExcel":
            return plan.excel(body.get("folio"))
        if op == "draftZip":
            info, _, _ = dossiers._prepare(db, project, body)
            stamp = sources.signature(info)
            if body.get("token") != stamp or body.get("confirmed") is not True:
                raise ValueError("清单或文档已变化，请重新预检并确认底稿用途")
            db.commit()
            return proof_copy(info, stamp)
        raise ValueError("未知文档操作")
