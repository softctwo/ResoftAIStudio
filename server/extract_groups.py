"""One authorized input mapping per system and table, separate ETL evidence per scene."""

from __future__ import annotations

from collections import defaultdict
import json
import re
import tempfile
import time
from uuid import uuid4

from . import extracts, logbook, materials, standard_spec as spec, standards, volume_limits
from .reconciliation import required
from .workbench import checked

LIMIT = 50


def system_of(book, sid, entry):
    if "system" in entry:
        return entry["system"]
    key = entry["key"]
    direct = {r[2].casefold(): r[2] for _, r in book.links[sid] if r[2] and r[3].casefold() == key}
    if direct:
        return next(iter(direct.values())) if len(direct) == 1 else ""
    fields = {f.casefold() for f in entry["fields"]}
    systems = {s: row[0] for (s, t, f), row in book.sources.items() if s and t == key and f in fields}
    return next(iter(systems.values())) if len(systems) == 1 else ""


def design_group(service, project, body):
    ids = body.get("scenes")
    if (
        not isinstance(ids, list)
        or not 2 <= len(ids) <= LIMIT
        or any(not isinstance(k, str) for k in ids)
        or len(set(ids)) != len(ids)
    ):
        raise ValueError(f"请选择 2 至 {LIMIT} 个不同的可联调场景")
    book = extracts.checked_book(service, project, body)
    designs = []
    specs = {}
    fields = defaultdict(dict)
    owners = {}
    scenes = []
    issues = []
    for sid in ids:
        try:
            d = book.scene(sid).require()
        except ValueError as e:
            raise ValueError(f"{checked(sid, 200)} · {e}") from None
        designs.append(d)
        refs = []
        for src in d.sources:
            system = system_of(book, sid, src)
            physical = src.get("physical", src["table"])
            key = spec.digest([system.casefold(), physical.casefold(), sid if not system else ""])[:32]
            owners[(sid, src["key"])] = key
            s = specs.setdefault(key, dict(key=key, system=system, table=physical, refs=[], join=[]))
            s["refs"].append(dict(scene=sid, role=src["role"], join=src["join"], size=len(src["fields"])))
            refs.append(key)
            for f in src["fields"]:
                fields[key].setdefault(f.casefold(), f)
            limit = volume_limits.material_cols()
            if len(fields[key]) > limit:
                raise ValueError(f"{src['table']} 的合并输入超过 {limit} 列，请拆分场景")
        issues.extend(i | dict(scene=sid) for i in d.issues)
        scenes.append(d.info | dict(where=d.where, sources=refs, sql=spec.digest(d.sql)))
    for key, x in specs.items():
        x.update(
            fields=list(fields[key].values()),
            role=(x["system"] or "系统待核") + " · " + str(len(x["refs"])) + " 场",
        )
    preview = dict(
        version=book.version,
        date=book.date,
        digest=book.digest,
        metaTag=book.meta_tag,
        metadata=book.metadata,
        sources=list(specs.values()),
        scenes=scenes,
        issues=issues,
        warnings=len(issues),
        total=sum(x["total"] for x in scenes),
        references=len(owners),
    )
    preview["scope"] = spec.digest([project, preview])
    return preview, book, designs, owners


def inspect(service, project, body, db, plan):
    if body.get("scope") != plan["scope"]:
        raise ValueError("取数范围已变化，请重新选择场景")
    srcs = {s["key"]: s for s in plan["sources"]}
    items = body.get("bindings")
    if not isinstance(items, list) or len(items) != len(srcs):
        raise ValueError("请完整绑定本组所需的每张源表")
    clean = {}
    cache = {}
    identity = defaultdict(list)
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("来源绑定格式错误")
        key = checked(item.get("key"), 40)
        if key in clean or key not in srcs:
            raise ValueError("重复或未知的来源，请重新选择")
        s = srcs[key]
        values = item.get("columns")
        raw = item.get("source")
        if not isinstance(raw, dict) or not isinstance(values, dict) or set(values) != set(s["fields"]):
            raise ValueError(f"{s['table']} · 请为每个取数及筛选字段指定文件列")
        doc = materials.get(db, project, raw.get("id"))
        choice = materials.select(doc, raw)
        materials.require_current(db, project, choice, plan["date"])
        ref = spec.digest(
            [
                doc["sha"],
                choice["sheet"],
                choice["delimiter"],
                choice["header"],
                doc.get("encoding"),
                doc.get("format"),
            ]
        )
        identity[ref].append(key)
        path_key = (doc["id"], ref)
        if path_key not in cache:
            with materials.table(service, project, doc, choice) as (headers, rows):
                # This preflight is only structural. All rows are validated by the normal runner.
                next(rows)
                cache[path_key] = headers
        headers = cache[path_key]
        available = {h.casefold(): h for h in headers}
        cols = {f: available.get(checked(values[f], 128).casefold(), "") for f in s["fields"]}
        if any(c not in headers for c in cols.values()) or len(set(cols.values())) != len(cols):
            raise ValueError(f"{s['table']} · 缺少对应列或多个源字段使用了相同的文件列")
        clean[key] = dict(
            key=key,
            source=choice,
            sha=doc["sha"],
            name=doc["name"],
            columns=cols,
            demo=materials.is_exercise(db, project, doc["sha"]),
            renamed=[f for f, c in cols.items() if f.casefold() != c.casefold()],
        )
    links = [clean[k] for k in srcs]
    reused = [keys for keys in identity.values() if len(keys) > 1]
    result = dict(scope=plan["scope"], bindings=links, reused=reused)
    if body["op"] == "groupCheck":
        nonce = uuid4().hex
    else:
        token = checked(body.get("token", ""), 100)
        if not re.fullmatch(r"[a-f0-9]{64}\.[a-f0-9]{32}", token):
            raise ValueError("请先核对本组预检结果")
        nonce = token[-32:]
    result["token"] = spec.digest([project, result, nonce]) + "." + nonce
    return result


def translate(design, owners, source):
    bindings = []
    sid = design.info["id"]
    for item in design.sources:
        b = source[owners[sid, item["key"]]]
        aliases = {f.casefold(): v for f, v in b["columns"].items()}
        bindings.append(
            dict(
                key=item["key"],
                source=b["source"],
                columns={f: aliases[f.casefold()] for f in item["fields"]},
            )
        )
    return bindings


def run(service, project, keys, plan=None, bindings=None):
    from . import extract_stage

    # Preserve ordered execution and the existing six-slot concurrency limit.
    try:
        folder = service.root / project / "extracts"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".group-", dir=folder) as tmp:
            shared = extract_stage.Shared(service, project, tmp, plan, bindings) if plan else None
            for key in keys:
                try:
                    extracts.execute(service, project, key, shared=shared)
                except Exception as exc:
                    logbook.failure(exc, "多场景联调", key)
                    # An unexpected error in cleanup must not strand later siblings.
                    mark_failed(service, project, [key])
    except Exception as exc:
        logbook.failure(exc, "多场景联调", keys[0])
        mark_failed(service, project, keys)


def mark_failed(service, project, keys):
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        for k in keys:
            msg = "执行队列异常，请核对后重新提交"
            if db.execute(
                """UPDATE extract_runs SET state='failed',step=?,completed=?
                WHERE id=? AND project=? AND state IN ('queued','running','stopping')""",
                (msg, int(time.time()), k, project),
            ).rowcount:
                db.execute(
                    "UPDATE tasks SET status='failed',summary=? WHERE id=? AND project=?", (msg, k, project)
                )


def start(service, project, body, person, book, designs, owners, plan, check):
    standards.confirm(body, check["token"])
    if check["reused"] and body.get("acceptShared") is not True:
        raise ValueError("不同物理来源使用同一材料，请另行核实跨表复用")
    note = required(body.get("note"), 240, "请填写本组的来源与取数依据")
    actor = required(body.get("actor"), 40, "请填写经办人")
    by_key = {x["key"]: x for x in check["bindings"]}
    # Replaying one reviewed request returns the same group even after the last child completed.
    group = spec.digest([project, person.id if person else "", check["token"]])[:32]
    keys = []
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute(
            """SELECT id,actor,json_extract(config,'$.group.note') note,
           json_extract(config,'$.group.token') token FROM extract_runs
           WHERE project=? AND json_extract(config,'$.group.id')=?
           ORDER BY json_extract(config,'$.group.index')""",
            (project, group),
        ).fetchall()
        if previous:
            if len(previous) != len(designs) or any(
                r["token"] != check["token"] or r["actor"] != actor or r["note"] != note for r in previous
            ):
                raise ValueError("该预检已提交，请从历史联调组核实依据")
            return dict(id=group, keys=[r["id"] for r in previous])
        extracts.queue_slot(db, project, book)
        for b in by_key.values():
            if materials.get(db, project, b["source"]["id"])["sha"] != b["sha"]:
                raise ValueError("来源材料已更新，请重新预检")
        for index, d in enumerate(designs, 1):
            key = uuid4().hex
            items = translate(d, owners, by_key)
            details = dict(
                id=group,
                index=index,
                count=len(designs),
                token=check["token"],
                note=note,
                sources=len(by_key),
                references=plan["references"],
                shared=len(check["reused"]),
            )
            extracts.enqueue(db, project, person, key, actor, book, d, items, group=details)
            keys.append(key)
    try:
        service.workers.submit(run, service, project, keys, plan, check["bindings"])
    except RuntimeError:
        mark_failed(service, project, keys)
        raise ValueError("联调工作队列已停止，请核实组内记录后重试") from None
    return dict(id=group, keys=keys)


def status(db, project, group):
    records = db.execute(
        """SELECT * FROM extract_runs WHERE project=? AND json_extract(config,'$.group.id')=?
        ORDER BY json_extract(config,'$.group.index')""",
        (project, group),
    ).fetchall()
    if not records:
        raise ValueError("本项目找不到这组联调")
    items = []
    first = None
    for i, r in enumerate(records, 1):
        cfg = json.loads(r["config"])
        row = extracts._view(db, r)
        sources = json.loads(r["summary"]).get("sources", [])
        row["cached"] = sum(1 for s in sources if s.get("stage") == "reuse")
        row["loaded"] = len(sources) - row["cached"]
        g = row["group"]
        if g["index"] != i or g["count"] != len(records) or (first and first["token"] != g["token"]):
            raise ValueError("联调组记录不完整，请核对备份")
        first = first or g
        items.append(
            row
            | dict(
                where=cfg["where"],
                warnings=cfg["warningCount"],
                inputs=[
                    dict(key=x["key"], name=x["name"], sha=x["sha"], source=x["source"])
                    for x in cfg["bindings"]
                ],
            )
        )
    return dict(group=first, items=items)


def history(db, project):
    rows = db.execute(
        """SELECT json_extract(config,'$.group.id') id,
            json_extract(config,'$.group.note') note,
            json_extract(config,'$.date') date,json_extract(config,'$.version') version,
            max(created) created,actor,count(*) total,sum(state='ready') ready,
            sum(state='blocked') blocked,sum(state IN ('running','queued','stopping')) active
        FROM extract_runs WHERE project=? AND json_extract(config,'$.group.id') IS NOT NULL
        GROUP BY json_extract(config,'$.group.id') ORDER BY max(rowid) DESC LIMIT 100""",
        (project,),
    )
    return [dict(r) for r in rows]


def handle(service, project, body, person):
    op = body["op"]
    if op == "groupLab":
        from . import etl_group_lab

        return etl_group_lab.download()
    if op in ("groupStatus", "groupList", "groupStop"):
        with service.db() as db:
            if op == "groupList":
                return history(db, project)
            group = required(body.get("id"), 40)
            if op == "groupStop":
                db.execute("BEGIN IMMEDIATE")
                if body.get("confirmed") is not True:
                    raise ValueError("请确认停止整组未完成的联调")
                db.execute(
                    """UPDATE extract_runs SET state='stopping',step='正在停止'
                    WHERE project=? AND json_extract(config,'$.group.id')=? AND state IN ('queued','running')""",
                    (project, group),
                )
            return status(db, project, group)
    if op not in ("groupPlan", "groupCheck", "groupStart"):
        raise ValueError("未知的多场景联调操作")
    plan, book, designs, owners = design_group(service, project, body)
    if op == "groupPlan":
        return plan
    with service.db() as db:
        db.execute("BEGIN")
        result = inspect(service, project, body, db, plan)
    if op == "groupCheck":
        return result
    return start(service, project, body, person, book, designs, owners, plan, result)
