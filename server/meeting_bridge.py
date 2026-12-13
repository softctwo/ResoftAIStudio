"""Align editable interview drafts after an unrelated Mapping commit. Never re-use an approval."""

from __future__ import annotations

from copy import copy, deepcopy
from uuid import uuid4

from . import (
    brief_alignment,
    brief_carry,
    brief_progress,
    etl_design,
    mapping_store,
    meeting_book,
    meeting_context as context,
    meeting_trials,
    meta_lineage,
    standard_spec as spec,
    standards,
)
from .reconciliation import required
from .workbench import checked

PAGE = 20
ALLOWED = """FROM meeting_revisions m
    WHERE project=:project AND base<:current AND state IN ('草稿','已撤回')
    AND (:local OR member=:member)
    AND NOT EXISTS(SELECT 1 FROM meeting_revisions n WHERE n.project=m.project
        AND n.series=m.series AND n.revision>m.revision)"""
PREFIX = "草稿换版 · "


class Edition:
    def __init__(self, db, project, v):
        self.db = db
        self.project = project
        self.version = v
        self.raw = mapping_store._validate(meta_lineage.load(db, project, v)[1])
        self.book = etl_design.Workbook(self.raw, v, "2000-01-01")
        self.ed = brief_carry.Edition(self.raw, self.book)

    def context(self, source):
        if not source.get("scene"):
            # A proposed new table is added to the end of a private copy.
            ctx = context.build(
                self.db, self.project, source, preview_book=(self.version, deepcopy(self.raw))
            )
            scope = brief_carry.Edition(ctx.raw, ctx.design).scope(source | dict(scene=ctx.scene))
            scope["目标字段或行号"] = [v for _, v in scope["目标字段或行号"]]
            return ctx, scope
        book = copy(self.book)
        book.date = source["day"]
        ctx = context.build(
            self.db, self.project, source, prepared=book, preview_book=(self.version, self.raw)
        )
        return ctx, self.ed.scope(source)


def comparable(a):
    raw = {k: v for k, v in a.items() if k != "stamp"}
    raw["source"] = {k: v for k, v in a["source"].items() if k != "version"}
    if not a["source"].get("scene"):
        raw["fields"] = [{k: v for k, v in f.items() if k != "line"} for f in a["fields"]]
    return raw


def compare(db, project, row, packet, old, new):
    a = packet["analysis"]
    src = a["source"]
    if src["version"] != row["base"] or a["scene"] != row["scene"]:
        raise ValueError("草稿依据与工作簿版本不符")
    updated, changes = brief_alignment.latest(db, project, src)
    if changes["sources"]:
        raise ValueError("来源字典有新版，先核实客户字段变化")
    before, pre = old.context(src)
    after, post = new.context(updated)
    if context.analyze(before) != a:
        raise ValueError("原版本的原话、来源或提取结果需重新核实")
    different = [k for k, v in pre.items() if post.get(k) != v]
    if different:
        raise ValueError("、".join(different) + "变化")
    current = context.analyze(after)
    if comparable(a) != comparable(current):
        raise ValueError("场景、原话或取数候选已变化")
    prior = packet["plan"]
    # Again validate column identity, order, lines and joins. A scope approval is
    # tied to the original analysis stamp and never migrates implicitly.
    fields = {k: v for k, v in prior.items() if k != "boundary"}
    plan = meeting_book.selections(after, fields)
    if fields != plan:
        raise ValueError("草稿有需重新核实的取数选择")
    result = dict(analysis=current, plan=plan)
    if packet.get("brief"):
        result["brief"] = packet["brief"]
    trial = meeting_trials.last(db, project, row["series"])
    if trial:
        meeting_trials.read(trial)
        result["trial"] = meeting_trials.header(trial) | dict(current=False)
    if trial is None and (packet.get("trial") or packet.get("impact", {}).get("trial")):
        raise ValueError("未找到原业务验算记录")
    summary = dict(
        scope=spec.digest(pre),
        checks=list(pre),
        trial=trial["id"] if trial else "",
        boundary=bool(prior.get("boundary")),
        joins=len(plan.get("joins", [])),
        copied=sum(bool(p["ack"]) and p["action"] != "待追问" for p in plan["picks"]),
        shifts=sum(f["line"] != g["line"] for f, g in zip(a["fields"], current["fields"], strict=True)),
        stamp=spec.digest(result),
    )
    return result, summary


def apply(db, project, person, body, choices, before, after):
    from . import meetings

    ids = body.get("ids")
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= PAGE
        or any(not isinstance(k, str) or k not in choices for k in ids)
        or len(set(ids)) != len(ids)
    ):
        raise ValueError("仅可选择本页中取数依据未变的草稿，每份选择一次")
    note = required(body.get("note"), 280, "请填写两版取数依据的核对记录")
    retain = body.get("retain", False)
    if type(retain) is not bool or (retain and body.get("acceptChecked") is not True):
        raise ValueError("请另行确认是否沿用原草稿中已核实的字段标记")
    if retain and sum(choices[k][2]["copied"] for k in ids) == 0:
        raise ValueError("本次没有可沿用的字段标记")
    batch = uuid4().hex
    updated = []
    for k in ids:
        row, packet, check = choices[k]
        plan = packet["plan"]
        for p in plan["picks"]:
            if not retain or p["action"] == "待追问":
                p["ack"] = False
        for join in plan.get("joins", []):
            join["ack"] = False
        bridge = dict(
            batch=batch,
            fromId=k,
            fromDigest=row["digest"],
            before=before,
            after=after,
            scope=check["scope"],
            checks=check["checks"],
            kept=check["copied"] if retain else 0,
            prior=check["copied"],
            boundary=check["boundary"],
            joins=check["joins"],
            trial=check["trial"],
            shifts=check["shifts"],
            note=note,
        )
        record = meetings.save(
            db,
            project,
            person,
            row["series"],
            row["revision"] + 1,
            body | dict(note=PREFIX + f"V{before} → V{after} · {note}"),
            "草稿",
            packet | dict(bridge=bridge),
        )
        updated.append(dict(row=record, kept=bridge["kept"]))
    return dict(batch=batch, before=before, after=after, items=updated)


def handle(db, project, body, person):
    from . import meetings

    current = db.execute(
        "SELECT coalesce(max(version),0) FROM mapping_books WHERE project=?", (project,)
    ).fetchone()[0]
    args = dict(project=project, current=current, local=not person, member=person.id if person else "")
    if body["op"] == "bridgeIndex":
        groups = [
            dict(r)
            for r in db.execute(
                f"""SELECT base,{brief_progress.DEMO} demo,count(*) total,sum(fields) fields
           {ALLOWED} GROUP BY base,demo ORDER BY demo,base DESC""",
                args,
            )
        ]
        return dict(current=current, groups=groups)
    before = body.get("version")
    offset = body.get("offset", 0)
    demo = body.get("demo", False)
    q = checked(body.get("q", ""), 90)
    if (
        type(before) is not int
        or not 0 <= before < current
        or type(demo) is not bool
        or type(offset) is not int
        or not 0 <= offset <= 1_000_000
        or offset % PAGE
    ):
        raise ValueError("请重新选择原工作簿版本和访谈范围")
    args.update(before=before, offset=offset, demo=demo, q=q, page=PAGE)
    cond = (
        ALLOWED
        + f""" AND base=:before AND {brief_progress.DEMO}=:demo AND
     instr(lower(title||' '||tab||' '||scene||' '||owner),lower(:q))>0"""
    )
    total = db.execute("SELECT count(*) " + cond, args).fetchone()[0]
    rows = db.execute(
        "SELECT * " + cond + " ORDER BY m.rowid DESC LIMIT :page OFFSET :offset", args
    ).fetchall()
    choices = {}
    items = []
    old = Edition(db, project, before)
    new = Edition(db, project, current)
    for row in rows:
        payload = meetings.unpack(row)
        item = {
            k: row[k]
            for k in (
                "id",
                "digest",
                "series",
                "revision",
                "state",
                "title",
                "tab",
                "day",
                "pending",
                "fields",
                "owner",
            )
        }
        item["hold"] = ""
        try:
            packet, summary = compare(db, project, row, payload, old, new)
        except ValueError as e:
            item["hold"] = str(e)
        else:
            item.update(summary)
            choices[row["id"]] = (row, packet, summary)
        items.append(item)
    result = dict(
        total=total, items=items, before=before, after=current, offset=offset, page=PAGE, q=q, demo=demo
    )
    token = spec.digest(["meeting-bridge.v1", project, old.book.digest, new.book.digest, result])
    if body["op"] == "bridgePlan":
        return result | dict(token=token)
    standards.confirm(body, token)
    return apply(db, project, person, body, choices, before, current)


def origins(db, project, row, history):
    """Display the origin and last alignment as history; never imply unchanged text on subsequent revisions."""
    from . import meetings

    info = {}
    candidates = [r for r in history if r["revision"] <= row["revision"]]
    if candidates and candidates[-1]["revision"] == 1:
        first = meetings.unpack(meetings.get(db, project, candidates[-1]))
        if initial := first.get("brief"):
            info["sourceBrief"] = initial
    for h in candidates:
        if h["state"] == "草稿" and h["note"].startswith(PREFIX):
            data = meetings.unpack(meetings.get(db, project, h))
            if bridge := data.get("bridge"):
                info["latestBridge"] = bridge | dict(revision=h["revision"], actor=h["actor"])
                break
    return info
