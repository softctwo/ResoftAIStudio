"""Project-bound answers. Only a separate reviewer can activate generation."""

from __future__ import annotations

import json
import time
from uuid import uuid4
import zlib

from . import (
    agent_blind as blind,
    agent_discover as discovery,
    mapping_excel,
    scenario_agent as agent,
    scenario_compare as compare,
    scenario_sheet as sheets,
    standard_spec as spec,
    standards,
)

RIGHTS = {
    "scenarioPlan": ("analysis", "生成元数据场景访谈问题"),
    "scenarioSources": ("analysis", "查找候选取数表"),
    "scenarioForm": ("internal", "导出场景访谈单"),
    "scenarioImport": ("analysis", "预检访谈单答复"),
    "scenarioCoach": ("analysis", "本机模型根据元数据补充访谈问题"),
    "scenarioSubmit": ("analysis", "提交出数范围及依据"),
    "scenarioDecide": ("accept", "确认或退回场景访谈"),
    "scenarioRead": ("analysis", "查阅场景答复及复拟稿"),
    "scenarioCheck": ("analysis", "核对初稿和复拟稿"),
    "scenarioExport": ("internal", "导出场景复拟稿或逐字段核对底稿"),
}
WRITES = {"scenarioSubmit", "scenarioDecide"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS scenario_submissions(
 id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),base INTEGER NOT NULL,
 target TEXT NOT NULL,stamp TEXT NOT NULL,round_key TEXT NOT NULL,created INTEGER NOT NULL,
 actor TEXT NOT NULL,creator TEXT NOT NULL,digest TEXT NOT NULL,data TEXT NOT NULL,
 FOREIGN KEY(project,base) REFERENCES mapping_books(project,version),
 UNIQUE(project,round_key,digest)
);
CREATE INDEX IF NOT EXISTS scenario_round ON scenario_submissions(project,round_key,created);
CREATE TABLE IF NOT EXISTS scenario_decisions(
 id TEXT PRIMARY KEY REFERENCES scenario_submissions(id),state TEXT NOT NULL,
 reviewer TEXT NOT NULL,expert TEXT NOT NULL,decided INTEGER NOT NULL,note TEXT NOT NULL,
 signature TEXT NOT NULL,revision TEXT NOT NULL,draft BLOB
);
"""


def identity(person, body, key):
    name = (
        person.name
        if person
        else agent.text(
            body.get(key), "业务专家姓名" if key == "expert" else "访谈整理人", 40
        )
    )
    return (person.id if person else agent.normal(name)), name


def preview(db, project, key):
    return [
        dict(row)
        for row in db.execute(
            """SELECT s.id,s.digest,s.actor,s.created,coalesce(d.state,'待确认') state,d.expert,d.decided
        FROM scenario_submissions s LEFT JOIN scenario_decisions d ON s.id=d.id
        WHERE s.project=? AND s.round_key=? ORDER BY s.created DESC,s.rowid DESC LIMIT 60""",
            (project, key),
        )
    ]


def submit(db, project, body, person, interview, key):
    creator, actor = identity(person, body, "actor")
    basis = agent.text(body.get("basis"), "访谈依据、纪要位置与适用期", 600)
    reply = interview.validate(body.get("reply"))
    data = dict(reply=reply, basis=basis)
    digest = spec.digest([key, creator, actor, data])
    previous = db.execute(
        "SELECT id FROM scenario_submissions WHERE project=? AND round_key=? AND digest=?",
        (project, key, digest),
    ).fetchone()
    if previous:
        return previous["id"], digest
    ident = uuid4().hex
    db.execute(
        "INSERT INTO scenario_submissions VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            ident,
            project,
            body["version"],
            body["target"],
            body["stamp"],
            key,
            int(time.time()),
            actor,
            creator,
            digest,
            spec.dump(data),
        ),
    )
    return ident, digest


def read(db, project, key, ident, digest):
    if not isinstance(ident, str):
        raise ValueError("请选择本轮的访谈记录")
    row = db.execute(
        """SELECT s.*,d.state,d.expert,d.reviewer,d.decided,d.note,d.signature,d.revision,d.draft
        FROM scenario_submissions s LEFT JOIN scenario_decisions d ON s.id=d.id
        WHERE s.project=? AND s.round_key=? AND s.id=?""",
        (project, key, ident),
    ).fetchone()
    if not row or row["digest"] != digest:
        raise ValueError("答复已变化或不属于本轮，请重新核对")
    data = json.loads(row["data"])
    if digest != spec.digest([key, row["creator"], row["actor"], data]):
        raise ValueError("答复与登记指纹不一致")
    out = {
        k: row[k]
        for k in (
            "id",
            "actor",
            "created",
            "stamp",
            "digest",
            "expert",
            "decided",
            "note",
            "signature",
            "revision",
        )
    }
    out.update(**data, state=row["state"] or "待确认")
    draft = None
    if row["state"]:
        signed = spec.digest(
            [
                row["id"],
                digest,
                row["reviewer"],
                row["expert"],
                row["state"],
                row["note"],
                row["decided"],
            ]
        )
        if row["signature"] != signed:
            raise ValueError("签认记录不一致")
        if row["state"] == "已确认":
            try:
                draft = json.loads(zlib.decompress(row["draft"]))
            except (TypeError, ValueError, zlib.error):
                raise ValueError("复拟稿损坏") from None
            if spec.digest([signed, draft]) != row["revision"]:
                raise ValueError("复拟稿与确认依据不一致")
    return out, draft, row["creator"]


def decide(db, body, person, interview, record, creator):
    if record["state"] != "待确认":
        raise ValueError("该答复已处理，请刷新访谈记录")
    decision = body.get("decision")
    if decision not in ("确认", "退回") or body.get("confirmed") is not True:
        raise ValueError("请明确确认或退回本轮完整答复")
    reviewer, expert = identity(person, body, "expert")
    if creator == reviewer or agent.normal(record["actor"]) == agent.normal(expert):
        raise ValueError("请由访谈整理人以外的业务专家独立确认")
    note = agent.text(body.get("note"), "专家意见及确认范围", 600)
    state = "已确认" if decision == "确认" else "已退回"
    now = int(time.time())
    signed = spec.digest(
        [record["id"], record["digest"], reviewer, expert, state, note, now]
    )
    revision, payload = "", None
    if state == "已确认":
        draft = interview.generate(record["reply"])
        revision = spec.digest([signed, draft])
        payload = zlib.compress(spec.dump(draft).encode(), 4)
    db.execute(
        "INSERT INTO scenario_decisions VALUES(?,?,?,?,?,?,?,?,?)",
        (record["id"], state, reviewer, expert, now, note, signed, revision, payload),
    )


def suggested(directory, plan, request=None, query=None):
    keys = set()
    for r in plan["routes"]:
        keys.add(r["source"])
        keys.update(h["source"] for h in r["helpers"])
    keys.update(plan["alternatives"])
    if request:
        for r in request["routes"]:
            keys.add(r["source"])
            keys.update(h["source"] for h in r["links"])
    menu = set(keys)
    term = agent.normal(query) if isinstance(query, str) else ""
    for sid, ref in directory.tables.items():
        if len(menu) >= 200 + len(keys):
            break
        if not term or term in agent.normal(
            " ".join([sid, *ref, directory.catalog.labels[ref]])
        ):
            menu.add(sid)
    return [
        directory.item(directory.lookup(s))
        for s in sorted(menu, key=lambda k: (k not in keys, k))
    ]


def execute(db, project, op, body, person):
    if person:
        person.require(project, "analysis")
        person.require(project, RIGHTS[op][0])
    book, _, targets, pins = discovery.context(
        db, project, dict(version=body.get("version"), target=body.get("target"))
    )
    if body.get("token") != discovery.blind_token(project, pins, targets):
        raise ValueError("字典或目标表发生变化，请重新分析")
    a, before, stamp = blind.infer(db, project, pins, targets)
    if body.get("stamp") != stamp:
        raise ValueError("元数据初稿已变化，请重新分析")
    directory = agent.Directory(a.catalog)
    interview = agent.Interview(directory, a.target, before, a)
    plan = interview.prompt()
    key = spec.digest(
        [project, stamp, plan, spec.digest(list(a.catalog.cols.values()))]
    )
    if op == "scenarioPlan":
        return dict(
            **plan,
            round=key,
            history=preview(db, project, key),
            menu=suggested(directory, plan),
            total=len(directory.ids),
        )
    if key != body.get("round"):
        raise ValueError("访谈提纲与当前元数据不一致，请重新生成")
    if op == "scenarioCoach":
        from . import scenario_coach

        return scenario_coach.ask(interview, plan)
    if op == "scenarioSources":
        term = agent.text(body.get("query"), "表名或来源", 120)
        return dict(menu=suggested(directory, plan, query=term))
    if op == "scenarioForm":
        return standards.download(
            mapping_excel.write_workbook(sheets.form(interview, plan, key)),
            "RegPilot-Scope",
        )
    if op == "scenarioImport":
        data = sheets.parse(interview, plan, key, body.get("encoded"))
        return dict(**data, menu=suggested(directory, plan, data["reply"]))
    ident, digest = body.get("id"), body.get("digest")
    if op == "scenarioSubmit":
        ident, digest = submit(db, project, body, person, interview, key)
    record, draft, creator = read(db, project, key, ident, digest)
    if op == "scenarioDecide":
        decide(db, body, person, interview, record, creator)
        record, draft, _ = read(db, project, key, ident, digest)
    if op in ("scenarioRead", "scenarioSubmit", "scenarioDecide"):
        return dict(
            record=record,
            history=preview(db, project, key),
            menu=suggested(directory, plan, record["reply"]),
            diff=compare.changes(interview.fields, before, draft) if draft else None,
        )
    if not draft or record["revision"] != body.get("revision"):
        raise ValueError("请先由专家确认并核对生成指纹")
    if op == "scenarioExport" and body.get("file") == "mapping":
        workbook = sheets.mapping(interview, record, draft)
        return standards.download(
            mapping_excel.write_workbook(workbook), "RegPilot-Scenario-Mapping"
        )
    if op == "scenarioCheck" or body.get("file") == "comparison":
        diff = compare.compare(
            blind.saved(book, a.target), before, draft, a.catalog.cols
        )
        if op == "scenarioCheck":
            return diff
    elif body.get("file") == "changes":
        diff = compare.changes(interview.fields, before, draft)
    else:
        raise ValueError("请选择本次复拟稿或两版对照")
    return standards.download(
        mapping_excel.write_workbook(sheets.audit(interview, record, diff)),
        "RegPilot-Scenario-Audit",
    )
