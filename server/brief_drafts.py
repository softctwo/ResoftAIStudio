"""Preflight several answered outlines without accepting a single Mapping choice."""

from __future__ import annotations
from copy import copy
from uuid import uuid4
from . import (
    brief_alignment,
    brief_names,
    brief_progress,
    brief_sources,
    brief_questions,
    briefings,
    etl_design,
    mapping_store,
    meta_lineage,
    standard_spec as spec,
    standards,
)
from .reconciliation import required
from .workbench import checked

PAGE = 20
ACTIVE = """ FROM brief_versions b WHERE b.project=:project AND b.meeting=''
AND NOT EXISTS (SELECT 1 FROM brief_versions n WHERE n.project=b.project
 AND n.brief=b.brief AND n.revision>b.revision) """
MODES = {"": "", "full": " AND b.resolved=b.total", "open": " AND b.resolved<b.total"}


def pool(db, project, version, body):
    q = checked(body.get("q", ""), 100)
    offset = body.get("offset", 0)
    demo = body.get("demo", False)
    mode = checked(body.get("mode", ""), 12)
    if (
        type(offset) is not int
        or not 0 <= offset <= 1_000_000
        or offset % PAGE
        or type(demo) is not bool
        or mode not in MODES
    ):
        raise ValueError("请重新选择整理范围和页码")
    args = dict(project=project, current=version, demo=demo, q=q, offset=offset, page=PAGE)
    rows = db.execute(
        f"""SELECT {brief_progress.DEMO} sample,count(*) total,
        sum(version<>:current) stale,sum(version=:current AND resolved=0) empty,
        sum(version=:current AND resolved>0) answered
        {ACTIVE} GROUP BY sample""",
        args,
    )
    scope = {str(r["sample"]): dict(r) for r in rows}
    cond = f"""{ACTIVE} AND b.version=:current AND b.resolved>0 AND {brief_progress.DEMO}=:demo
        AND instr(lower(title||' '||tab||' '||actor),lower(:q))>0 {MODES[mode]}"""
    total = db.execute("SELECT count(*)" + cond, args).fetchone()[0]
    records = db.execute(
        "SELECT b.*" + cond + " ORDER BY (b.resolved=b.total) DESC,b.rowid DESC LIMIT :page OFFSET :offset",
        args,
    ).fetchall()
    return dict(
        version=version, demo=demo, scope=scope, total=total, offset=offset, q=q, mode=mode, page=PAGE
    ), records


def prepare(db, project, r, p, raw, book, binding=None):
    if r["kind"] == brief_names.PENDING:
        raise ValueError("核名待复核")
    if brief_alignment.latest(db, project, p["source"])[1]["sources"]:
        raise ValueError("来源字典已换版，先从原提纲核实变化")
    args = {}
    if p["source"].get("scene"):
        prepared = copy(book)
        prepared.date = p["source"]["day"]
        args = dict(preview_book=(book.version, raw), prepared=prepared)
    preview, packet = briefings.assemble(db, project, r, p, binding=binding, **args)
    a = packet["analysis"]
    refs = {v["key"]: v for v in preview["refs"]}
    from .meeting_checks import misplaced

    checks = misplaced(a)
    questions = {c["fieldId"]: c for c in p["cards"] if c["kind"] == brief_questions.FIELD}
    if set(questions) != {f["id"] for f in a["fields"]}:
        raise ValueError("字段标识或题目已变化，请打开原提纲核实")
    rows = []
    for f, d in zip(a["fields"], packet["plan"]["picks"], strict=True):
        card = questions[f["id"]]
        k = card["keyId"]
        answer = p["answers"].get(k)
        ref = refs.get(k, {})
        line = ref.get("line", 0)
        grounded = bool(line and line in d["refs"])
        if d["action"] == "待追问":
            state = "待追问"
        elif not grounded:
            state = "核实其他原话"
        else:
            state = "候选待核"
        rows.append(
            dict(
                id=f["id"],
                key=k,
                field=f["field"],
                label=f["name"],
                row=f["line"],
                owner=card["role"],
                status=answer["status"] if answer else "未答",
                line=line,
                text=ref.get("text", ""),
                basis=answer["basis"] if answer else "",
                author=answer["author"] if answer else "",
                day=answer["day"] if answer else "",
                prior=card.get("prior", ""),
                refs=d["refs"],
                state=state,
                action=d["action"],
                column=d["field"],
                rule=d["rule"],
                note=d["note"],
                flags=f["suggestion"]["flags"],
                misplaced=f["id"] in checks,
            )
        )
    counts = preview["counts"] | dict(
        misplaced=len(checks),
        grounded=sum(r["state"] == "候选待核" for r in rows),
        other=sum(r["state"] == "核实其他原话" for r in rows),
        follow=sum(r["state"] == "待追问" for r in rows),
    )
    if counts["statements"] != r["resolved"] or counts["fields"] != counts["follow"] + counts["candidates"]:
        raise ValueError("提纲答复数量与整理结果不符，请核实原始资料")
    return dict(
        rows=rows,
        refs=preview["refs"],
        counts=counts,
        risk=a["risk"],
        source=a["origin"].get("table", ""),
        stamp=preview["token"],
    ), packet


def inspect(db, project, body):
    version, raw = meta_lineage.load(db, project)
    result, records = pool(db, project, version, body)
    selections = brief_sources.requested(body.get("bindings", {}), records)
    catalog = brief_sources.Catalog(db, project)
    ready = {}
    items = []
    book = None
    for r in records:
        p = briefings.read(r)
        item = dict(
            id=r["id"],
            title=r["title"],
            table=r["tab"],
            day=r["day"],
            owner=p["source"]["owner"],
            scene=p["scene"],
            sceneId=p["source"].get("scene", ""),
            revision=r["revision"],
            digest=r["digest"],
            total=r["total"],
            answered=r["answered"],
            resolved=r["resolved"],
            hold="",
        )
        try:
            if p["source"].get("scene") and not book:
                book = etl_design.Workbook(mapping_store._validate(raw), version, r["day"])
            detail, packet = prepare(db, project, r, p, raw, book)
            token = selections.get(r["id"])
            if not detail["source"]:
                info, evidence = catalog.inspect(r, p, packet["analysis"])
                if token:
                    option = brief_sources.choice(info, token)
                    base = detail
                    detail, packet = prepare(db, project, r, p, raw, book, binding=option)
                    info["selected"] = token
                    info["before"] = base["counts"]
                    packet["brief"]["binding"] = brief_sources.origin(
                        option, info, base["counts"], detail["counts"]
                    )
                    for field, old in zip(detail["rows"], base["rows"], strict=True):
                        field["before"] = old["state"]
                item["lookup"] = info
                detail["evidence"] = evidence
            elif token:
                raise ValueError("已指定主来源，不可通过整理覆盖")
        except ValueError as e:
            if r["id"] in selections:
                raise ValueError(f"{r['title']} · {e}，请重新核对来源") from None
            item["hold"] = str(e)
        else:
            item.update({k: detail[k] for k in ("source", "risk", "counts", "stamp")})
            ready[r["id"]] = (r, p, packet, detail)
        items.append(item)
    result["items"] = items
    result["token"] = spec.digest(
        [
            "brief-draft.v2",
            project,
            version,
            result["demo"],
            result["mode"],
            result["offset"],
            result["q"],
            items,
        ]
    )
    return result, ready


def selection(body, ready):
    ids = body.get("ids")
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= PAGE
        or any(not isinstance(k, str) or k not in ready for k in ids)
        or len(set(ids)) != len(ids)
    ):
        raise ValueError("请选择本页通过核对且不重复的提纲")
    return ids


def commit(db, project, person, body, ids, ready):
    from . import meetings

    if (
        any(ready[k][0]["resolved"] != ready[k][0]["total"] for k in ids)
        and body.get("acceptOpen") is not True
    ):
        raise ValueError("部分题仍待答复或补证，转草稿后旧提纲停止接收答复，请另行确认")
    note = required(body.get("note"), 280, "填写本次整理的沟通或交接依据")
    if any(ready[k][2]["brief"].get("binding") for k in ids) and body.get("acceptSources") is not True:
        raise ValueError("请另行确认起草时所选的客户字典及主表")
    batch = uuid4().hex
    saved = []
    for key in ids:
        row, p, packet, detail = ready[key]
        source = dict(batch=batch, note=note, order=len(saved) + 1, count=len(ids))
        packet["brief"].update(source)
        m = meetings.save(
            db,
            project,
            person,
            uuid4().hex,
            1,
            body
            | dict(
                note=f"来自会前提纲 {row['brief'][:8]} R{row['revision']} · 整理批次 {batch[:8]} · {note}"
            ),
            "草稿",
            packet,
        )
        p["change"] = dict(keys=[], meeting=m["id"], **source)
        if binding := packet["brief"].get("binding"):
            p["change"]["binding"] = binding
        v = briefings.save(db, project, person, body, p, "转访谈草稿", row, m["id"])
        saved.append(
            dict(
                id=m["id"],
                title=row["title"],
                brief=v["record"]["id"],
                origin=key,
                fields=detail["counts"]["fields"],
                pending=detail["counts"]["pending"],
                follow=detail["counts"]["follow"],
            )
        )
    return dict(batch=batch, items=saved)


def handle(db, project, body, person):
    plan, ready = inspect(db, project, body)
    op = body["op"]
    if op == "briefDraftPlan":
        return plan
    if body.get("token") != plan["token"]:
        raise ValueError("当前答复或取数依据已变化，请重新核对")
    if op == "briefDraftRows":
        key = required(body.get("id"), 40)
        if key not in ready:
            raise ValueError("请选择本页通过核对的提纲")
        return ready[key][3]
    standards.confirm(body, plan["token"])
    ids = selection(body, ready)
    if op == "briefDraftSheet":
        from .brief_draft_sheet import download

        return download(plan, ready, ids)
    if op != "briefDraftSave":
        raise ValueError("请重新选择操作")
    return commit(db, project, person, body, ids, ready)
