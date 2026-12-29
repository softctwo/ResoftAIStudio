"""Private rule editions with independent approval and immutable links to test evidence."""

from __future__ import annotations

import json
import re
import time
from uuid import uuid4
from . import (
    meeting_context,
    operations,
    requirements,
    rule_decisions,
    rule_exclusions,
    rule_model,
    regime_pack,
    review_gate,
    rule_scope,
    standard_spec,
    standards,
    team,
)
from .reconciliation import required

SCHEMA = """
CREATE TABLE IF NOT EXISTS rule_editions(
 id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),series TEXT NOT NULL,revision INTEGER NOT NULL,
 title TEXT NOT NULL,document TEXT NOT NULL,object TEXT NOT NULL,asset TEXT NOT NULL,
 start TEXT NOT NULL,end TEXT NOT NULL,demo INTEGER NOT NULL,nrules INTEGER NOT NULL,ncases INTEGER NOT NULL,
 state TEXT NOT NULL,created INTEGER NOT NULL,author TEXT NOT NULL,member TEXT NOT NULL,note TEXT NOT NULL,
 reviewer TEXT NOT NULL DEFAULT '',reviewed INTEGER NOT NULL DEFAULT 0,comment TEXT NOT NULL DEFAULT '',
 digest TEXT NOT NULL,payload BLOB NOT NULL,UNIQUE(project,series,revision)
);
CREATE INDEX IF NOT EXISTS rule_editions_project ON rule_editions(project,state,created);
CREATE TABLE IF NOT EXISTS rule_events(
 edition TEXT NOT NULL REFERENCES rule_editions(id),created INTEGER NOT NULL,state TEXT NOT NULL,
 actor TEXT NOT NULL,member TEXT NOT NULL,note TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS rule_events_id ON rule_events(edition);
"""
META = "id,series,revision,title,document,object,asset,start,end,demo,nrules,ncases,state,created,author,member,note,reviewer,reviewed,comment,digest"
WRITES = {"save", "submit", "approve", "reject", "stop", "withdraw"}


def header(row, person=None, actor=""):
    result = {k: row[k] for k in META.split(",") if k != "member"}
    if person:
        mine = row["member"] == person.id
    else:
        mine = bool(actor) and row["author"] == actor
    return result | dict(demo=bool(row["demo"]), mine=mine)


def get(db, project, key):
    row = db.execute(
        "SELECT * FROM rule_editions WHERE project=? AND id=?", (project, required(key, 40, "请选择规则版本"))
    ).fetchone()
    if not row:
        raise ValueError("当前项目中没有该规则版本")
    return row


def packet(row):
    data = standards.unpack(row["payload"])
    if row["digest"] != standard_spec.digest([row["project"], row["series"], row["revision"], data]):
        raise ValueError("规则存档校验失败，请核查项目备份")
    return data


def actor(body, person):
    return person.name if person else standards.actor(body)


def latest(db, project, series):
    return db.execute(
        f"SELECT {META} FROM rule_editions WHERE project=? AND series=? ORDER BY revision DESC LIMIT 1",
        (project, series),
    ).fetchone()


def index(db, project, person, body):
    state = rule_decisions.safe(body.get("state", ""), 20)
    q = rule_decisions.safe(body.get("q", ""), 80).casefold()
    items = []
    reviews = published = total = 0
    for row in db.execute(
        f"""SELECT {META} FROM rule_editions WHERE project=?
       ORDER BY state='待复核' DESC,created DESC,rowid DESC""",
        (project,),
    ):
        reviews += int(row["state"] == "待复核")
        published += int(row["state"] == "已发布")
        if state and state != row["state"]:
            continue
        if (
            q
            and q
            not in " ".join(row[k] for k in ("title", "document", "object", "author", "series")).casefold()
        ):
            continue
        total += 1
        if len(items) < 240:
            items.append(header(row, person, body.get("actor", "")))
    return dict(items=items, total=total, reviews=reviews, published=published)


def edition_trace(db, project, key):
    items = []
    for r in db.execute(
        """SELECT id,revision,created,state,summary,
        json_extract(config,'$.name') file,json_extract(config,'$.book.day') day,
        json_extract(config,'$.demo') demo,sha FROM quality_runs
        WHERE project=? AND json_extract(config,'$.book.id')=? ORDER BY created DESC,rowid DESC LIMIT 120""",
        (project, key),
    ):
        result = json.loads(r["summary"])
        hits = {}
        for t in db.execute(
            """SELECT h.ticket,h.rule,h.amount,c.content,c.version FROM quality_hits h
             JOIN cases c ON c.id=h.ticket WHERE h.run=? AND c.project=?""",
            (r["id"], project),
        ):
            case = json.loads(t["content"])
            hits[t["rule"]] = dict(
                id=t["ticket"],
                amount=t["amount"],
                state=case["status"],
                owner=case["owner"],
                category=case["category"],
                version=t["version"],
            )
        items.append(
            {k: r[k] for k in ("id", "revision", "state", "created", "day", "file", "sha")}
            | dict(
                demo=bool(r["demo"]),
                counts=result.get("counts", []),
                conditions={
                    s["id"]: {k: s.get(k, 0) for k in ("triggered", "inactive", "exempt", "unknown", "holds")}
                    for s in result.get("conditions", [])
                },
                rows=result.get("rows", 0),
                issues=result.get("issues", 0),
                tickets=hits,
            )
        )
    return items


def fresh(db, project, analysis, *, released=False):
    scoped = rule_scope.build(db, project, analysis["source"])
    if analysis["stamp"] != scoped["stamp"]:
        # A newer suggestion engine alone cannot revoke a published, confirmed rule.
        def evidence(s):
            return [s[k] for k in ("source", "document", "target")] + [
                {k: v for k, v in c.items() if k != "hints"} for c in s["items"]
            ]

        if released and evidence(analysis) == evidence(scoped):
            return scoped
        raise ValueError("条款、适用性或字段定义已变动，请重新研判")
    return scoped


def check_live(db, project, row, day):
    if row["state"] != "已发布":
        raise ValueError("仅可选取已发布且未停用的项目规则")
    if row["start"] > day or row["end"] and row["end"] < day:
        raise ValueError("报告日不在所选规则的适用期")
    last = db.execute(
        """SELECT id,state,revision FROM rule_editions
    WHERE project=? AND series=? AND state IN ('已发布','已停用') AND start<=? AND (end='' OR end>=?)
    ORDER BY revision DESC LIMIT 1""",
        (project, row["series"], day, day),
    ).fetchone()
    if not last or last["id"] != row["id"]:
        raise ValueError("该报告日已由更新版本取代，请核对最新规则及停用记录")
    data = packet(row)
    fresh(db, project, data["analysis"], released=True)
    return data


def execution(db, project, pin):
    """Resolve a new test on the server. Re-tests inherit the original immutable snapshot."""
    if not isinstance(pin, dict):
        raise ValueError("规则引用格式不正确")
    row = get(db, project, pin.get("id"))
    if row["digest"] != pin.get("digest"):
        raise ValueError("规则版本校验不一致，请重新选择")
    day = requirements.due(pin.get("day", ""))
    if not day:
        raise ValueError("请选择本次检查的报告日")
    data = check_live(db, project, row, day)
    a = data["analysis"]
    proof = data["proof"]
    return dict(
        id=row["id"],
        digest=row["digest"],
        title=row["title"],
        revision=row["revision"],
        reference=row["document"],
        object=row["object"],
        asset=row["asset"],
        day=day,
        demo=bool(row["demo"]),
        **({"example": "blank"} if a["source"]["source"].get("example") == "blank" else {}),
        sourceDigest=a["document"]["digest"],
        targetDigest=a["target"]["digest"],
        effective=[row["start"], row["end"]],
        manual=proof["manual"],
        clauses=proof["trace"],
    ), proof["plan"]


def detail(db, project, person, row, actor=""):
    data = packet(row)
    history = [
        header(r, person, actor)
        for r in db.execute(
            f"SELECT {META} FROM rule_editions WHERE project=? AND series=? ORDER BY revision DESC",
            (project, row["series"]),
        )
    ]
    events = [
        dict(r)
        for r in db.execute(
            "SELECT actor,state,created,note FROM rule_events WHERE edition=? ORDER BY rowid", (row["id"],)
        )
    ]
    reason = ""
    updated = False
    try:
        current = fresh(db, project, data["analysis"], released=row["state"] in ("已发布", "已停用"))
        updated = current["stamp"] != data["analysis"]["stamp"]
    except ValueError as exc:
        reason = str(exc)
    return data | dict(
        record=header(row, person, actor),
        history=history,
        events=events,
        stale=reason,
        updated=updated,
        runs=edition_trace(db, project, row["id"]),
    )


def identity(db, project, body, person):
    series = required(body.get("series"), 32)
    if not re.fullmatch(r"[a-f0-9]{32}", series):
        raise ValueError("规则系列编号无效")
    head = latest(db, project, series)
    v = body.get("revision")
    if type(v) is not int or v != (head["revision"] if head else 0):
        raise ValueError("规则已有其他修订，保存前请核对最新版")
    if head and head["state"] == "待复核":
        raise ValueError("尚有待复核的规则版本，请先处理")
    if head and head["state"] == "草稿" and person and head["member"] != person.id:
        raise team.Denied("请将其他人的草稿另存为独立规则集")
    return series, v + 1, head


def event(db, key, state, now, who, person, note):
    db.execute(
        "INSERT INTO rule_events VALUES(?,?,?,?,?,?)",
        (key, now, state, who, person.id if person else "", note),
    )


def publish(db, project, body, person, a, plan, op):
    series, revision, head = identity(db, project, body, person)
    if head and bool(head["demo"]) != plan["demo"]:
        raise ValueError("合成练习与项目发文不可作为同一规则集修订")
    proof = None
    if op != "save":
        try:
            proof = rule_decisions.preview(a, plan)
        except rule_exclusions.Conflict as e:
            if op == "preview" and body.get("traceConflicts") is True:
                return dict(conflict=e.info)
            raise
        if op == "preview":
            return proof
        if proof["pending"]:
            raise ValueError("规则预检仍有待核实项 · " + proof["pending"][0])
        if body.get("confirmed") is not True or body.get("proof") != proof["proof"]:
            raise ValueError("请重新运行正反例并确认预检依据")
    note = rule_decisions.safe(body.get("note", ""), 500)
    if op == "submit" and not note:
        raise ValueError("请记录发布依据和例外处理")
    if op == "submit":
        regime_pack.require_replaced(db, project)
    state = "草稿" if op == "save" else "待复核"
    now = int(time.time())
    who = actor(body, person)
    data = dict(analysis=a, plan=plan, proof=proof)
    digest = standard_spec.digest([project, series, revision, data])
    key = uuid4().hex
    rules = sum(len(v["rules"]) for v in plan["items"] if v["mode"] == "执行")
    count = proof["tests"]["total"] if proof else 0
    db.execute(
        """INSERT INTO rule_editions(id,project,series,revision,title,document,object,asset,start,end,
       demo,nrules,ncases,state,created,author,member,note,digest,payload)
       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            key,
            project,
            series,
            revision,
            plan["title"],
            a["document"]["title"],
            a["target"]["label"],
            a["document"]["asset"],
            plan["start"],
            plan["end"],
            plan["demo"],
            rules,
            count,
            state,
            now,
            who,
            person.id if person else "",
            note,
            digest,
            standards.pack(data),
        ),
    )
    event(db, key, state, now, who, person, note)
    return header(get(db, project, key), person, who)


def resolve(db, project, body, person, op):
    row = get(db, project, body.get("id"))
    if row["digest"] != body.get("digest") or body.get("confirmed") is not True:
        raise ValueError("请阅读当前版本并确认本次处理")
    note = required(body.get("note"), 500, "请填写复核或处理意见")
    if op == "stop":
        if row["state"] != "已发布":
            raise ValueError("只能停用已发布规则版本")
        state = "已停用"
    else:
        if row["state"] != "待复核":
            raise ValueError("该版本不在待复核状态")
        who = actor(body, person)
        if op == "withdraw":
            if person:
                if row["member"] != person.id:
                    raise team.Denied("仅提交人可撤回")
            elif row["author"] != who:
                raise ValueError("仅提交人可撤回")
            state = "已撤回"
        else:
            if person:
                if row["member"] == person.id:
                    raise team.Denied("请由其他成员独立复核")
            else:
                review_gate.require_independent(
                    db, project, "rulebook", row["id"], row["author"], who, body
                )
                review_gate.require_note(note)
            state = "已退回"
            if op == "approve":
                regime_pack.require_replaced(db, project)
                data = packet(row)
                current = fresh(db, project, data["analysis"])
                plan = rule_decisions.draft(current, data["plan"])
                proof = rule_decisions.preview(current, plan)
                if proof["pending"] or proof["proof"] != data["proof"]["proof"]:
                    raise ValueError("用例或预检结果发生变化，请先退回")
                state = "已发布"
    who = actor(body, person)
    now = int(time.time())
    event(db, row["id"], state, now, who, person, note)
    if op == "stop":
        db.execute("UPDATE rule_editions SET state=? WHERE id=?", (state, row["id"]))
    else:
        db.execute(
            "UPDATE rule_editions SET state=?,reviewer=?,reviewed=?,comment=? WHERE id=?",
            (state, who, now, note, row["id"]),
        )
    return header(get(db, project, row["id"]), person, who)


def handle(service, body, person=None):
    op = required(body.get("op"), 20)
    project = required(body.get("project"), 50)
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE" if op in WRITES else "BEGIN")
        operations._require_project(db, project)
        if op == "index":
            return (
                rule_scope.workspace(db, project) | index(db, project, person, body) | dict(team=bool(person))
            )
        if op == "list":
            return index(db, project, person, body)
        if op == "tables":
            return meeting_context.source_tables(db, project, body)
        if op == "detail" or op in ("excel", "word", "template"):
            row = get(db, project, body.get("id"))
            data = detail(db, project, person, row, body.get("actor", ""))
            if op == "detail":
                return data
            from . import rule_export

            name = db.execute("SELECT name FROM projects WHERE id=?", (project,)).fetchone()[0]
            return rule_export.export(name, data, op)
        if op in ("approve", "reject", "withdraw", "stop"):
            return resolve(db, project, body, person, op)
        if op == "use":
            ref, plan = execution(db, project, body.get("book"))
            return dict(book=ref, plan=plan)
        if op not in ("analyze", "advise", "readings", "preview", "save", "submit"):
            raise ValueError("未知规则工作区操作")
        a = rule_scope.build(db, project, body.get("input"))
        if op == "analyze":
            return dict(series=uuid4().hex, analysis=a, plan=rule_scope.opening(a))
        if a["stamp"] != body.get("stamp"):
            raise ValueError("条款或字段定义变化，请重新研判")
        if op == "readings":
            db.rollback()
            return rule_model.readings(a)
        if op == "advise":
            db.rollback()
            return rule_scope.advise(a, body)
        plan = rule_decisions.draft(a, body.get("plan"))
        return publish(db, project, body, person, a, plan, op)
