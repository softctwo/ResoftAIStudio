"""Review, issue, revise and retire a register without changing any client system."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import tempfile
import time
from contextlib import nullcontext
from uuid import uuid4

from . import (
    delta_store,
    ledger_keys,
    ledger_design as design,
    ledger_files,
    ledger_scan as scan,
    ledger_store as store,
    materials,
    meeting_context,
    operations,
    requirements,
    source_design,
    standard_spec as spec,
    standards,
    team,
)
from .reconciliation import required


def install(db, project, staged, form, revision):
    """Install only on successful approval in the same transaction as the decision."""
    size = staged.tell()
    if not 0 < size <= materials.MAX_INPUT:
        raise ValueError(f"合并表超过 {materials.MAX_INPUT // (1024 * 1024)} MB，请分册编制")
    staged.flush()
    os.fsync(staged.fileno())
    staged.seek(0)
    digest = hashlib.sha256()
    while part := staged.read(materials.MIB):
        digest.update(part)
    sha = digest.hexdigest()
    staged.close()
    path = Path(staged.name)
    label = ("演练-" if form["demo"] else "") + ("合并明细" if form["source"] else "独立台账")
    name = f"{label}-{form['code']}-{form['date']}-R{revision}.csv"
    key = uuid4().hex
    meta = dict(format="csv", encoding="utf-8-sig", delimiter=",", warnings=[], sheets=[])
    if db.execute(
        "SELECT 1 FROM materials WHERE project=? AND name=? AND sha=?", (project, name, sha)
    ).fetchone():
        name = name[:-4] + "-" + key[:6] + ".csv"
    db.execute(
        "INSERT INTO materials VALUES(?,?,?,?,?,?,?)",
        (key, project, name, sha, size, int(time.time()), spec.dump(meta)),
    )
    os.replace(path, path.parent / sha)
    return dict(id=key, name=name, sha=sha, size=size)


def base(db, row):
    if not row:
        return {}, 0
    n = db.execute(
        "SELECT max(revision) FROM ledger_events WHERE ledger=? AND op='approve'", (row["id"],)
    ).fetchone()[0]
    return (store.packet(db, row, n), n) if n else ({}, 0)


def prepare(db, project, row, body):
    form, doc = design.design(db, project, body.get("form"))
    prior = store.packet(db, row, row["current"]) if row else {}
    rows = scan.checked_rows(body.get("rows"), form["columns"], prior.get("rows", []))
    if not row:
        if db.execute(
            "SELECT 1 FROM ledger_books WHERE project=? AND code=? AND day=?",
            (project, form["code"], form["date"]),
        ).fetchone():
            raise ValueError("同编号同日期的台账已存在，请在原台账修订")
        return form, doc, rows
    old = prior["form"]
    if any(old[k] != form[k] for k in ("code", "date", "inquiry", "demo")):
        raise ValueError("不得更换已保存的台账编号、日期、调查来源或演练属性")
    if old["source"] and not doc:
        raise ValueError("修订时不能移除已登记的系统明细")
    if [v["field"] for v in old["columns"]] != [v["field"] for v in form["columns"]]:
        raise ValueError("已保存的台账不可替换字段名或列顺序")
    if old["origin"] != form["origin"]:
        raise ValueError("来源字段定义已变化，请按新结构另建台账")
    if (
        old["columns"] != form["columns"]
        and db.execute("SELECT 1 FROM ledger_events WHERE ledger=? AND op='approve'", (row["id"],)).fetchone()
    ):
        raise ValueError("已发布过的台账不可换用其他主键、单位或字段约定")
    return form, doc, rows


def decision(db, row, body, person):
    if not row or row["state"] == "已停用":
        raise ValueError("台账已停用或不存在")
    if body.get("confirmed") is not True:
        raise ValueError("请核实台账版本后确认")
    op = body["op"]
    if op != "stop" and row["state"] != "待复核":
        raise ValueError("仅能处理待复核台账")
    if op == "withdraw":
        if person and row["editor"] != person.id:
            raise team.Denied("仅提交人可以撤回")
    elif not store.independent(db, row["id"], person):
        raise team.Denied("请由未参与编制的授权成员处理")
    return store.packet(db, row, row["current"])


def needs_review(db, project, f):
    if f["inquiry"]:
        r = delta_store.get(db, project, f["inquiry"]["id"])
        investigation = delta_store.packet(db, r["id"], r["current"])
        if (
            r["state"] not in ("待验证", "已验证")
            or "手工台账缺口" not in investigation["proof"]["form"]["causes"]
        ):
            raise ValueError("关联调查须先确认台账缺口并通过复核，再发布台账")


def workflow(service, db, project, body, person):
    op = body["op"]
    row = store.current(db, project, body)
    if op in ("stop", "approve", "withdraw", "reject"):
        prior = decision(db, row, body, person)
        if op != "approve":
            return store.write(db, project, row, body, person, prior)
        payload = prior
        needs_review(db, project, prior["form"])
    else:
        store.edit_check(row, person)
        payload = body
    form, doc, rows = prepare(db, project, row, payload)
    if op == "check":
        return dict(form=form, rows=rows)
    if op in ("template", "import"):
        rev = row["digest"] if row else ""
        if op == "template":
            return ledger_files.template(project, form, rows, rev)
        return ledger_files.parse(project, form, rows, rev, body)
    baseline, number = base(db, row)
    if baseline:
        cols = [i for i, c in enumerate(form["columns"]) if c["key"]]
        actual = {r["id"]: r for r in rows}
        for r in baseline["rows"]:
            if any(r["values"][i] != actual[r["id"]]["values"][i] for i in cols):
                raise ValueError("已发布记录不可直接更改业务键，请停用原记录后新增")
    db.rollback()
    staging = nullcontext(None)
    if op == "approve":
        region = service.root / project / "inputs"
        region.mkdir(mode=0o700, parents=True, exist_ok=True)
        staging = tempfile.NamedTemporaryFile(dir=region, mode="w+b", delete=False, prefix=".ledger-")
    try:
        with staging as sink:
            data = scan.inspect(service, project, form, doc, rows, baseline, sink=sink)
            if sink and sink.tell() > materials.MAX_INPUT:
                raise ValueError(f"合并表超过 {materials.MAX_INPUT // (1024 * 1024)} MB，请分册编制")
            data["changes"]["version"] = number
            old = baseline.get("form", {})
            data["changes"]["fields"] = [
                dict(field=k, old=old.get(k, ""), value=form[k])
                for k in ("name", "expires", "owner", "purpose", "scope", "exit")
                if old and old[k] != form[k]
            ]
            data["changes"]["previous"] = baseline.get("proof", {}).get("source")
            proof = data["proof"]
            if op == "preview":
                return data
            if op in ("submit", "approve"):
                if proof["missing"]:
                    raise ValueError(proof["missing"][0])
                if op == "submit":
                    standards.confirm(body, proof["token"])
                elif data != prior:
                    raise ValueError("台账、系统材料或复核依据已有变化，请退回重新核对")
            db.execute("BEGIN IMMEDIATE")
            # A large file is scanned without holding the write lock. Recheck the head, authorization,
            # metadata and source digest after taking the lock so a concurrent change cannot be adopted.
            row = store.current(db, project, body)
            if op == "approve":
                decision(db, row, body, person)
                needs_review(db, project, form)
            else:
                store.edit_check(row, person)
            if (form, doc, rows) != prepare(db, project, row, payload):
                raise ValueError("材料或台账有变化，请重新核对")
            if doc:
                materials.verify(service, project, doc)
            if op in ("approve", "submit") and form["expires"] <= requirements.today():
                raise ValueError("台账已到停止使用日")
            if op == "approve" and proof["add"]:
                required(body.get("receipt", ""), 240, "请填写复核凭据的编号或位置")
                required(body.get("note", ""), 1200, "请填写复核意见")
                data["material"] = install(db, project, sink, form, row["current"] + 1)
            return store.write(db, project, row, body, person, data)
    finally:
        if op == "approve":
            Path(staging.name).unlink(missing_ok=True)


def handle(service, body, person=None):
    project = required(body.get("project"), 50)
    op = required(body.get("op"), 20)
    if op != body["op"]:
        raise ValueError("无效的台账操作")
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE" if op in ("stop", "withdraw", "reject") else "BEGIN")
        operations._require_project(db, project)
        if op in ("index", "list"):
            result = store.index(db, project, body, person)
            if op == "list":
                return result
            return dict(
                **result,
                team=bool(person),
                states=list(store.STATES.values()),
                day=requirements.today(),
                kinds=design.KINDS,
                book=spec.book_info(db, project),
                assets=[dict(a) for a in source_design.assets(db, project)],
            )
        if op == "advise":
            source, doc = design.source(db, project, body.get("source"))
            if not doc:
                raise ValueError("请先加载系统明细")
            db.rollback()
            return ledger_keys.suggest(service, project, source, doc, body.get("model") is True)
        if op == "launch":
            row = store.get(db, project, body.get("id"))
            if not row["live"] or type(body.get("revision")) is not int or body["revision"] != row["live"]:
                raise ValueError("请打开当前有效的台账版本")
            packet = store.packet(db, row, row["live"])
            output = packet["material"]
            if output["id"] != row["material"]:
                raise ValueError("台账与发布材料不一致")
            materials.require_current(db, project, output, row["day"])
            doc = materials.get(db, project, output["id"])
            materials.verify(service, project, doc)
            parent = ""
            if row["inquiry"] and packet["form"]["source"]:
                ticket = delta_store.get(db, project, row["inquiry"])
                if ticket["state"] == "已作废":
                    raise ValueError("台账的关联调查已作废，请重新核实依据")
                current = db.execute(
                    """SELECT id,state FROM batch_runs WHERE project=? AND family=?
                  AND state NOT IN ('failed','cancelled') ORDER BY revision DESC LIMIT 1""",
                    (project, ticket["family"]),
                ).fetchone()
                if current and current["state"] == "ready":
                    parent = current["id"]
            return dict(material=doc, parent=parent)
        if op == "tables":
            return meeting_context.source_tables(db, project, body)
        if op == "plan":
            return design.propose(service, db, project, body)
        if op in ("detail", "excel"):
            row = store.get(db, project, body.get("id"))
            data = store.detail(db, project, row, person, body.get("revision", row["current"]))
            if op == "detail":
                return data
            return ledger_files.export(
                db.execute("SELECT name FROM projects WHERE id=?", (project,)).fetchone()[0], data
            )
        if op in (*store.STATES, "preview", "import", "template", "check"):
            return workflow(service, db, project, body, person)
        raise ValueError("未知台账操作")
