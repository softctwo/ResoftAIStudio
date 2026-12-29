"""Interview decisions and their evidence. Immutable revisions stay inside one project."""

from __future__ import annotations

import re
import time
from uuid import uuid4

from . import (
    interview_form as form,
    interviews,
    mapping_store,
    meta_lineage,
    meeting_context as context,
    meeting_notes as notes,
    meeting_book,
    meeting_sample,
    meeting_trials,
    trial_cases,
    meeting_boundary,
    briefings,
    brief_returns,
    brief_dispatch,
    operations,
    standards,
    standard_spec,
    team,
)
from .workbench import checked
from .reconciliation import required
from .etl_runtime import dump


SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS meeting_revisions(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id),
 series TEXT NOT NULL, revision INTEGER NOT NULL, created INTEGER NOT NULL, member TEXT NOT NULL,
 actor TEXT NOT NULL, state TEXT NOT NULL, note TEXT NOT NULL,
 title TEXT NOT NULL, owner TEXT NOT NULL, day TEXT NOT NULL, scene TEXT NOT NULL, tab TEXT NOT NULL,
 base INTEGER NOT NULL, version INTEGER, fields INTEGER, pending INTEGER, digest TEXT NOT NULL,
 payload BLOB NOT NULL, UNIQUE(project,series,revision),
 FOREIGN KEY(project,version) REFERENCES mapping_books(project,version)
);
CREATE INDEX IF NOT EXISTS meetings_by_state ON meeting_revisions(project,state,created);
"""
    + meeting_trials.SCHEMA
    + trial_cases.SCHEMA
    + briefings.SCHEMA
    + brief_returns.SCHEMA
    + brief_dispatch.SCHEMA
)
META = "id,series,revision,created,member,actor,state,note,title,owner,day,scene,tab,base,version,fields,pending,digest"
WRITES = (
    briefings.WRITES
    | brief_dispatch.WRITES
    | {
        "briefAdopt",
        "bridgeSave",
        "append",
        "draft",
        "submit",
        "sign",
        "return",
        "withdraw",
        "trialRun",
        "trialResolve",
    }
)


def header(row, person=None):
    return {k: row[k] for k in META.split(",") if k != "member"} | dict(
        own=not person or row["member"] == person.id
    )


def get(db, project, body):
    row = db.execute(
        "SELECT * FROM meeting_revisions WHERE project=? AND id=?", (project, required(body.get("id"), 40))
    ).fetchone()
    if not row:
        raise ValueError("本项目找不到访谈记录")
    return row


def archive(db, project, person, body):
    scope = checked(body.get("state", ""), 16)
    q = checked(body.get("q", ""), 80).casefold()
    items = []
    for row in db.execute(
        f"""SELECT {META} FROM meeting_revisions r WHERE project=?
        AND revision=(SELECT max(revision) FROM meeting_revisions b WHERE b.project=r.project AND b.series=r.series)
        ORDER BY state='待复核' DESC, created DESC, rowid DESC""",
        (project,),
    ):
        if scope and row["state"] != scope:
            continue
        if (
            q
            and q
            not in " ".join(row[k] for k in ("title", "tab", "owner", "actor", "day", "series")).casefold()
        ):
            continue
        items.append(header(row, person))
    return dict(
        items=items[:200],
        total=len(items),
        reviews=sum(r["state"] == "待复核" for r in items),
        pending=sum(r["pending"] for r in items),
    )


def unpack(row):
    payload = standards.unpack(row["payload"])
    parts = [row[k] for k in ("project", "series", "revision", "state", "actor", "note")]
    if standard_spec.digest([*parts, payload]) != row["digest"]:
        raise ValueError("访谈版本校验失败，请核对备份")
    return payload


def detail(db, project, person, row):
    history = [
        header(r, person)
        for r in db.execute(
            f"SELECT {META} FROM meeting_revisions WHERE project=? AND series=? ORDER BY revision DESC",
            (project, row["series"]),
        )
    ]
    from . import meeting_bridge

    return dict(
        record=header(row, person),
        history=history,
        **unpack(row),
        **meeting_bridge.origins(db, project, row, history),
    )


def opening(a):
    from .meeting_checks import misplaced, prior_conflict

    flags = misplaced(a)
    picks = []
    for f in a["fields"]:
        s = f["suggestion"]
        old = f["prior"]
        if a.get("joins") and old[2]:
            old = old[:2] + [old[1] + "." + old[2]] + old[3:]
        keep = old[3] and (form.independent(old[3]) or all(old[:3]))
        eligible = s["rule"] and (s["origin"] or form.independent(s["rule"])) and not s["flags"]
        action = (
            "保留原值"
            if keep and eligible and old[2:5] == [s["origin"], s["rule"], s["constant"]]
            else "采用"
            if eligible and not any(old[:10])
            else "待追问"
        )
        note = ""
        if f["id"] in flags:
            action = "待追问"
            note = flags[f["id"]]
        elif conflict := prior_conflict(a, f):
            action = "待追问"
            note = conflict
        elif action == "待追问":
            note = " ".join(s["questions"]) or "原取数与访谈结果可能不同，请复核来源、加工逻辑和生效日。"
        picks.append(
            dict(
                id=f["id"],
                action=action,
                refs=s["lines"][-12:],
                field=s["origin"],
                **(dict(backup=s.get("backup", "")) if a.get("joins") else {}),
                rule=s["rule"],
                value=s["constant"],
                codes="",
                note=note,
                ack=False,
            )
        )
    return dict(
        topics={k: a["topics"].get(k, {}).get("value", "") for k in context.TOPICS},
        predicate=a["predicate"] or a["target"]["predicate"],
        allRows=False,
        picks=picks,
        **(
            dict(joins=[dict(table=j["origin"]["table"], ack=False) for j in a["joins"]])
            if a.get("joins")
            else {}
        ),
    )


def version(db, project, body, person, decision=False):
    series = required(body.get("series"), 32)
    if not re.fullmatch("[a-f0-9]{32}", series):
        raise ValueError("访谈编号无效")
    current = db.execute(
        f"SELECT {META} FROM meeting_revisions WHERE project=? AND series=? ORDER BY revision DESC LIMIT 1",
        (project, series),
    ).fetchone()
    rev = body.get("revision")
    if type(rev) is not int or rev != (current["revision"] if current else 0):
        raise ValueError("当前访谈已另存新版，请先查看最新记录")
    if decision:
        if not current or current["state"] != "待复核" or body.get("id") != current["id"]:
            raise ValueError("请选择最新的待复核版本")
    elif current:
        if current["state"] == "待复核":
            raise ValueError("已送审，不能直接修改，请先撤回")
        if current["state"] == "已入版" and body["input"].get("scene") != current["scene"]:
            raise ValueError("后续访谈请沿用已入版的取数场景")
        if person and current["state"] == "草稿" and current["member"] != person.id:
            raise team.Denied("其他成员的草稿，请另存为独立访谈")
    return series, rev + 1, current


def save(db, project, person, series, rev, body, state, payload, book=None):
    ident = uuid4().hex
    actor = person.name if person else standards.actor(body)
    note = checked(body.get("note", ""), 500)
    if state != "草稿":
        required(note, 500, "请填写业务依据或处理意见")
    stamp = int(time.time())
    a = payload["analysis"]
    source = a["source"]
    title = source["title"]
    applied = None
    if book:
        impact = payload["impact"]
        desc = "需求访谈 · " + title
        submitted = db.execute(
            "SELECT actor FROM meeting_revisions WHERE project=? AND series=? AND revision=?",
            (project, series, rev - 1),
        ).fetchone()
        result = mapping_store.save_in(
            db,
            project,
            book,
            source["version"],
            (desc + " · " + actor)[:160],
            author=submitted["actor"] if person else actor,
            reviewer=actor if person else "",
        )
        applied = result["versions"][0]["version"]
        asset = a["origin"].get("id") or None
        snapshot = dict(source=a["origin"] if asset else None, items=impact["changes"], meeting=ident)
        snapshot["from"] = source["version"]
        db.execute(
            "INSERT INTO interview_changes VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                ident,
                project,
                None,
                asset,
                desc,
                applied,
                stamp,
                actor,
                note,
                standards.pack(snapshot),
                dump(impact["summary"]),
            ),
        )
    pending = sum(p["action"] == "待追问" for p in payload["plan"]["picks"])
    fingerprint = standard_spec.digest([project, series, rev, state, actor, note, payload])
    db.execute(
        """INSERT INTO meeting_revisions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            ident,
            project,
            series,
            rev,
            stamp,
            person.id if person else "",
            actor,
            state,
            note,
            title,
            source["owner"],
            source["day"],
            a["scene"],
            a["target"]["table"],
            source["version"],
            applied,
            len(a["fields"]),
            pending,
            fingerprint,
            standards.pack(payload),
        ),
    )
    return header(get(db, project, dict(id=ident)), person)


def resolve(service, db, project, body, op, person):
    series, rev, latest = version(db, project, body, person, True)
    own = person and latest["member"] == person.id
    if op == "withdraw":
        if person and not own:
            raise team.Denied("仅提交人可撤回")
    elif own:
        raise team.Denied("请由另一位有权成员独立复核")
    row = get(db, project, body)
    if body.get("digest") != row["digest"] or body.get("confirmed") is not True:
        raise ValueError("请核实当前待复核版本并确认")
    packet = unpack(row)
    book = None
    if op == "sign":
        ctx = context.build(db, project, packet["analysis"]["source"])
        a = context.analyze(ctx)
        if a != packet["analysis"]:
            raise ValueError("访谈解析、字典或工作簿已经变化，请退回重核")
        book, impact = meeting_book.compile_plan(
            db, ctx, meeting_book.selections(ctx, packet["plan"]), a, series
        )
        meeting_trials.apply(service, db, project, book, impact, series, a, True, person)
        meeting_boundary.apply(a, packet["plan"], impact, True, "boundary" not in packet["impact"])
        if impact["proof"] != packet["impact"]["proof"]:
            raise ValueError("预检依据已经变化，请退回重核")
        if impact["risk"] and body.get("acceptImpact") is not True:
            raise ValueError("请核实本次取数风险和未决问题")
    state = {"return": "已退回", "withdraw": "已撤回", "sign": "已入版"}[op]
    return save(db, project, person, series, rev, body, state, packet, book)


def advise(a, body):
    f = next((f for f in a["fields"] if f["id"] == body.get("field")), None)
    if not f:
        raise ValueError("请选择目标字段")
    refs = body.get("refs")
    if (
        not isinstance(refs, list)
        or not 1 <= len(refs) <= 40
        or any(type(i) is not int or not 1 <= i <= len(a["lines"]) for i in refs)
    ):
        raise ValueError("请从纪要选择 1 至 40 段原话")
    columns = sorted(a["columns"], key=lambda c: c["field"] not in f["suggestion"]["choices"])
    suggestion = notes.ask_model([a["lines"][i - 1] for i in refs], f, columns)
    if suggestion["line"]:
        n = refs[suggestion["line"] - 1]
        quotes = [q for q in f["suggestion"]["quotes"] if q["line"] == n]
        suggestion["line"] = n if quotes else 0
        if not any(q["physical"] and q["fields"] == [suggestion["field"]] and not q["flags"] for q in quotes):
            suggestion["field"] = ""
    return suggestion


def replies(db, project, person, body, packet, op):
    from . import meeting_answers

    if op == "questions":
        return meeting_answers.download(packet)
    result = meeting_answers.read(packet, body)
    if op == "answers":
        return result
    if body.get("confirmed") is not True or result["digest"] != body.get("digest"):
        raise ValueError("请复核业务答复及文件摘要")
    row = packet["record"]
    a = packet["analysis"]
    old = a["source"]
    current = meta_lineage.load(db, project)[0]
    prior = old["version"]
    date = max([old["day"], *(v["day"] for v in result["answers"])])
    if date > interviews._today():
        raise ValueError("答复确认日期不能晚于今天")
    refs = [old["text"]]
    for v in result["answers"]:
        refs.append(v["statement"])
        refs.append(f"〔答复记录〕{v['author']} / {v['day']} / {v['ref']} / 行 {v['line']}")
    inputs = old | dict(version=current, text="\n".join(refs), day=date)
    if row["version"]:
        inputs.update(scene=row["scene"])
        inputs.pop("table", None)
    series, rev, _ = version(
        db, project, dict(input=inputs, series=row["series"], revision=row["revision"]), person
    )
    ctx = context.build(db, project, inputs)
    next_analysis = context.analyze(ctx)
    plan = opening(next_analysis)
    # A reply never silently approves a field. Preserve decisions on unaffected
    # fields of the same draft, but invalidate acknowledgements for a fresh review.
    if prior == current and a["scene"] == ctx.scene and a["topics"] == next_analysis["topics"]:
        for i, f in enumerate(ctx.fields):
            if a["fields"][i] == next_analysis["fields"][i]:
                plan["picks"][i] = packet["plan"]["picks"][i] | dict(ack=False)
        plan.update({k: packet["plan"][k] for k in ("topics", "predicate", "allRows")})
    payload = dict(analysis=next_analysis, plan=meeting_book.selections(ctx, plan), replies=result)
    note = f"回收 R{row['revision']} · {len(result['answers'])} 项业务答复 · SHA-256 {result['digest']}"
    return save(db, project, person, series, rev, body | dict(note=note), "草稿", payload)


def handle(service, body, person=None):
    project = required(body.get("project"), 50)
    op = required(body.get("op"), 20)
    files = brief_returns.unpack(body) if op in ("briefReceive", "briefAdopt") else None
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE" if op in WRITES else "BEGIN")
        operations._require_project(db, project)
        if op in ("bridgeIndex", "bridgePlan", "bridgeSave"):
            from . import meeting_bridge

            return meeting_bridge.handle(db, project, body, person)
        if op in brief_dispatch.OPS:
            return brief_dispatch.handle(db, project, body, person)
        if op in brief_returns.OPS:
            return brief_returns.handle(db, project, body, person, files)
        if op in briefings.READS or op in briefings.WRITES:
            return briefings.handle(db, project, person, body)
        if op == "index":
            return (
                context.workspace(db, project)
                | archive(db, project, person, body)
                | dict(team=bool(person), day=interviews._today())
            )
        if op == "list":
            return archive(db, project, person, body)
        if op == "tables":
            return context.source_tables(db, project, body)
        if op == "file":
            return notes.text_from_file(body)
        if op == "target":
            return context.parse_target(db, body)
        if op == "template":
            return standards.download(standard_spec.workbook(standard_spec.SAMPLE), "RegPilot-Target")
        if op == "sample":
            fill = meeting_sample.multi if body.get("multi") is True else meeting_sample.sample
            return fill(meta_lineage.load(db, project)[0], interviews._today())
        if op in ("detail", "excel", "word", "questions", "answers", "append"):
            row = get(db, project, body)
            packet = detail(db, project, person, row)
            if op in ("questions", "answers", "append"):
                return replies(db, project, person, body, packet, op)
            if op == "detail":
                return packet
            from . import meeting_export

            name = db.execute("SELECT name FROM projects WHERE id=?", (project,)).fetchone()[0]
            return meeting_export.export(name, packet, op)
        if op in ("sign", "return", "withdraw"):
            return resolve(service, db, project, body, op, person)
        if op in ("trialCases", "trialCheck", "trialResolve"):
            return trial_cases.handle(db, project, person, body)
        if op in meeting_trials.ARCHIVE:
            return meeting_trials.archive(db, project, body)
        if (
            op
            not in (
                "analyze",
                "draft",
                "preview",
                "submit",
                "advise",
                "rangeReview",
                "rangeExcel",
                "fieldReview",
                "fieldAdvice",
            )
            and op not in meeting_trials.DESIGN
        ):
            raise ValueError("未知访谈操作")
        ctx = context.build(db, project, body.get("input"))
        a = context.analyze(ctx)
        if op == "analyze":
            return dict(series=uuid4().hex, analysis=a, plan=opening(a))
        if a["stamp"] != body.get("stamp"):
            raise ValueError("访谈原话或来源已变化，请重新研判")
        if op == "advise":
            db.rollback()
            return advise(a, body)
        series, rev, _ = version(db, project, body, person)
        plan = meeting_book.selections(ctx, body.get("plan"))
        if op in ("fieldReview", "fieldAdvice"):
            from . import meeting_review

            summary = meeting_review.assess(ctx, a, plan, opening(a))
            db.rollback()
            return summary if op == "fieldReview" else meeting_review.rank(summary, body)
        if op in ("rangeReview", "rangeExcel"):
            result = meeting_boundary.inspect(a, plan)
            return result if op == "rangeReview" else meeting_boundary.export(result)
        packet = dict(analysis=a, plan=plan)
        if op == "draft":
            prior = meeting_trials.last(db, project, series)
            if prior:
                packet["trial"] = meeting_trials.header(prior) | dict(current=False)
            return save(db, project, person, series, rev, body, "草稿", packet)
        book, impact = meeting_book.compile_plan(db, ctx, plan, a, series)
        if op in meeting_trials.DESIGN:
            return meeting_trials.handle(
                service, db, project, person, body, series, rev, book, impact, packet
            )
        meeting_trials.apply(service, db, project, book, impact, series, a, op == "submit")
        meeting_boundary.apply(a, plan, impact, op == "submit")
        if op == "preview":
            return impact
        if body.get("proof") != impact["proof"] or body.get("confirmed") is not True:
            raise ValueError("预检结果已变化，请重新核实")
        if impact["risk"] and body.get("acceptImpact") is not True:
            raise ValueError("请确认来源、风险和受影响场景")
        packet["impact"] = impact
        if person:
            return save(db, project, person, series, rev, body, "待复核", packet)
        return save(db, project, person, series, rev, body, "已入版", packet, book)
