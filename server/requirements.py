"""A clause-level implementation register with versioned decisions and independent review."""

from __future__ import annotations

import datetime as dt
import json
import time
from collections import Counter
from uuid import uuid4

from .bootstrap import install
from . import catalog, notice_pages, operations, review_gate
from .intake import encode
from .reconciliation import required
from .report import CST
from .trace_proof import Proof, FAMILY
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS trace_sources(
 task TEXT PRIMARY KEY REFERENCES tasks(id),asset TEXT NOT NULL REFERENCES catalog_assets(id),created INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS trace_sources_asset ON trace_sources(asset,created);
CREATE TABLE IF NOT EXISTS trace_items(
 id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id), asset TEXT NOT NULL REFERENCES catalog_assets(id),
 ordinal INTEGER NOT NULL,clause TEXT NOT NULL,version INTEGER NOT NULL,state TEXT NOT NULL,updated INTEGER NOT NULL,
 actor TEXT NOT NULL,maker TEXT NOT NULL,data TEXT NOT NULL,UNIQUE(asset,ordinal)
);
CREATE INDEX IF NOT EXISTS trace_items_project ON trace_items(project,state,updated);
CREATE TABLE IF NOT EXISTS trace_events(
 item TEXT NOT NULL REFERENCES trace_items(id), version INTEGER NOT NULL, created INTEGER NOT NULL,
 actor TEXT NOT NULL, verb TEXT NOT NULL, note TEXT NOT NULL, state TEXT NOT NULL, data TEXT NOT NULL,
 PRIMARY KEY(item,version)
);
"""
SIZES = dict(
    title=140,
    owner=40,
    due=10,
    priority=8,
    category=16,
    action=1800,
    criteria=1800,
    conclusion=1600,
    proof=400,
)
ACTIVE = {"待研判", "实施中", "已退回"}
FINAL = {"已验收", "不适用"}
WRITES = {"reuse", "save", "assign", "submit", "review", "return", "reopen"}


def _initial(c):
    category = (
        "跨制度核对"
        if "勾稽" in c["constraints"] and any(t in c["text"] for t in ("跨制度", "EAST", "1104"))
        else "字段与取数"
        if c.get("fieldRelated") or c.get("targets")
        else "数据校验"
        if c["constraints"]
        else "流程与交付"
    )
    return dict(
        title=c["text"][:84],
        owner="",
        priority="中",
        category=category,
        due="",
        action=c["action"][:1800],
        criteria="。".join(c.get("tests", []))[:1800],
        conclusion="",
        proof="",
        fields=[],
        evidence=[],
    )


def register(db, project, task, kind, payload, result, created):
    """Same original text, same register. Repeated analysis never replaces a person's decisions."""
    if kind not in {"policy", "metadata"} or not result.get("clauses"):
        return
    doc = payload.get("document", "")
    if not doc:
        return
    asset = db.execute(
        "SELECT id FROM catalog_assets WHERE project=? AND kind='policy' AND digest=?",
        (project, catalog._digest(doc)),
    ).fetchone()
    if not asset:
        return
    key = asset["id"]
    db.execute("INSERT OR IGNORE INTO trace_sources VALUES(?,?,?)", (task, key, created))
    if db.execute("SELECT 1 FROM trace_items WHERE asset=? LIMIT 1", (key,)).fetchone():
        return
    for i, c in enumerate(result["clauses"], 1):
        if (
            not isinstance(c, dict)
            or not {"id", "line", "text", "topics", "constraints", "action", "dates"} <= c.keys()
        ):
            continue
        ident = uuid4().hex
        data = encode(_initial(c))
        db.execute(
            "INSERT INTO trace_items VALUES(?,?,?,?,?,1,'待研判',?,'解读智能体','',?)",
            (ident, project, key, i, encode(c), created, data),
        )
        db.execute(
            "INSERT INTO trace_events VALUES(?,1,?,'解读智能体','识别原文','','待研判',?)",
            (ident, created, data),
        )


def init(db):
    from . import policy_changes

    install(db, SCHEMA)
    install(db, policy_changes.SCHEMA)
    # Old databases may contain readable tasks without a traceability register.
    for r in db.execute("""SELECT id,project,kind,payload,result,created FROM tasks t WHERE kind IN ('policy','metadata')
        AND status IN ('waiting','done') AND json_array_length(result,'$.clauses')>0
        AND NOT EXISTS(SELECT 1 FROM trace_sources a WHERE a.task=t.id) ORDER BY created,rowid"""):
        register(
            db,
            r["project"],
            r["id"],
            r["kind"],
            json.loads(r["payload"]),
            json.loads(r["result"]),
            r["created"],
        )


def today():
    return dt.datetime.now(CST).date().isoformat()


def due(value):
    date = checked(value, 10)
    if date:
        try:
            if dt.date.fromisoformat(date).isoformat() != date:
                raise ValueError
        except ValueError:
            raise ValueError("请填写有效的计划日期") from None
    return date


def documents(db, project):
    return [
        dict(r)
        for r in db.execute(
            """SELECT a.id,a.task,a.title,a.version,a.created,a.digest,
         (SELECT count(*) FROM trace_items i WHERE i.asset=a.id) total,
         (SELECT count(*) FROM trace_sources t WHERE t.asset=a.id) analyses
        FROM catalog_assets a WHERE a.kind='policy' AND a.project=?
         AND EXISTS (SELECT 1 FROM trace_items i WHERE i.asset=a.id)
        ORDER BY a.version DESC""",
            (project,),
        )
    ]


def get(db, project, key, version=None):
    row = db.execute(
        "SELECT * FROM trace_items WHERE id=? AND project=?", (checked(key, 40), project)
    ).fetchone()
    if not row:
        raise ValueError("本项目没有这条监管要求")
    if version is not None and (type(version) is not int or row["version"] != version):
        raise ValueError("要求已更新，请刷新并重新核对")
    return row


def _effective(proof, row, *, detail=False):
    data = json.loads(row["data"])
    clause = json.loads(row["clause"])
    stored = row["state"]
    fields = proof.refresh(data["fields"]) if data["fields"] else []
    evidence = proof.bind(data["evidence"]) if data["evidence"] else []
    problems = proof.check(data, evidence, fields)
    if clause.get("pdf"):
        try:
            notice_pages.cite(proof.db, proof.project, clause["pdf"])
        except ValueError as err:
            problems.append(str(err))
    if stored in ("待验收", "已验收"):
        for old, new in zip(data["evidence"], evidence, strict=True):
            if old.get("caseVersion") and new["caseVersion"] != old["caseVersion"]:
                problems.append(new["title"] + " · 问题记录已有改动，请重新提交")
    state = "待重验" if stored == "已验收" and problems else stored
    closed = state in FINAL
    late = bool(not closed and data["due"] and data["due"] < today())
    item = dict(
        id=row["id"],
        asset=row["asset"],
        version=row["version"],
        ordinal=row["ordinal"],
        updated=row["updated"],
        actor=row["actor"],
        state=state,
        recorded=stored,
        closed=closed,
        late=late,
        blocked=bool(problems),
        number=clause["id"],
        line=clause["line"],
        pdf=clause.get("pdf"),
        article=clause.get("article", ""),
        text=clause["text"],
        topics=clause["topics"],
        fieldCount=len(fields),
        evidenceCount=len(evidence),
        **{k: data[k] for k in ("title", "category", "priority", "owner", "due")},
    )
    if detail:
        item.update(clause=clause, details=data | dict(fields=fields, evidence=evidence), problems=problems)
    return item


def by_asset(db, project, asset):
    key = checked(asset, 40)
    found = db.execute(
        "SELECT * FROM catalog_assets WHERE id=? AND project=? AND kind='policy'", (key, project)
    ).fetchone()
    if not found:
        raise ValueError("请选择本项目的监管发文")
    return found


def matrix(db, project, key, proof, detail=False):
    doc = by_asset(db, project, key)
    records = [
        _effective(proof, r, detail=detail)
        for r in db.execute(
            "SELECT * FROM trace_items WHERE project=? AND asset=? ORDER BY ordinal", (project, doc["id"])
        )
    ]
    counts = Counter(r["state"] for r in records)
    summary = dict(
        total=len(records),
        pending=counts["待研判"],
        active=counts["实施中"] + counts["已退回"],
        review=counts["待验收"],
        accepted=counts["已验收"],
        excluded=counts["不适用"],
        stale=counts["待重验"],
        late=sum(r["late"] for r in records),
        unassigned=sum(not r["owner"] and not r["closed"] for r in records),
        mapped=sum(r["fieldCount"] > 0 for r in records),
    )
    return dict(items=records, summary=summary, book=proof.version)


def _history(db, key):
    return [
        dict(r)
        for r in db.execute(
            """SELECT version,created,actor,verb,note,state FROM trace_events
         WHERE item=? ORDER BY version DESC""",
            (key,),
        )
    ]


def detail(db, row, proof, person):
    current = _effective(proof, row, detail=True)
    clause = json.loads(row["clause"])
    if clause.get("pdf"):
        notice_pages.cite(db, proof.project, clause["pdf"])
    current["history"] = _history(db, row["id"])
    current["canReview"] = not person or (
        person.id != row["maker"] and "accept" in person.rights(proof.project)
    )
    if not person:
        current["canReview"] = True
    return current


def _save(db, row, state, data, actor, person, verb, note=""):
    now = int(time.time())
    version = row["version"] + 1
    raw = encode(data)
    if len(raw.encode()) > 300000:
        raise ValueError("单项记录过长，请缩小取数引用范围")
    maker = person.id if person else actor
    db.execute(
        "INSERT INTO trace_events VALUES(?,?,?,?,?,?,?,?)",
        (row["id"], version, now, actor, verb, note, state, raw),
    )
    db.execute(
        """UPDATE trace_items SET version=?,state=?,updated=?,actor=?,maker=?,data=? WHERE id=?""",
        (version, state, now, actor, maker, raw, row["id"]),
    )
    return dict(id=row["id"], version=version, state=state, asset=row["asset"])


def _form(proof, body):
    raw = body.get("details")
    if not isinstance(raw, dict):
        raise ValueError("请填写实施要求")
    values = {name: checked(raw.get(name, ""), limit) for name, limit in SIZES.items()}
    if not values["title"]:
        raise ValueError("请填写要求标题")
    if values["priority"] not in {"高", "中", "低"} or values["category"] not in FAMILY:
        raise ValueError("请核对优先级和要求类型")
    values["due"] = due(values["due"])
    values["fields"] = proof.select(raw.get("fields", []))
    values["evidence"] = proof.bind(raw.get("evidence", []))
    return values


def _assign(db, project, body, actor, person):
    owner = required(body.get("owner"), 40, "请选择责任人")
    deadline = due(body.get("due", ""))
    items = body.get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= 500:
        raise ValueError("请勾选 1 至 500 条可编辑的要求")
    for ref in items:
        if not isinstance(ref, dict) or type(ref.get("version")) is not int:
            raise ValueError("请选择有效的要求版本")
        row = get(db, project, ref.get("id"), ref["version"])
        if row["asset"] != body.get("asset") or row["state"] not in ACTIVE:
            raise ValueError("只能分派同一份发文中未提交验收的要求")
        data = json.loads(row["data"])
        data.update(owner=owner, due=deadline or data["due"])
        _save(db, row, row["state"], data, actor, person, "分派", f"责任人 {owner}　{data['due']}")
    return dict(count=len(items))


def change(db, row, body, proof, actor, person):
    op = body["op"]
    state = row["state"]
    if op in ("save", "submit", "check"):
        if state not in ACTIVE:
            raise ValueError("当前状态不能编辑，请先退回或重新打开")
        data = _form(proof, body)
        issues = proof.check(data, data["evidence"], data["fields"])
        if op == "check":
            return dict(problems=issues, details=data)
        if op == "save":
            return _save(db, row, "实施中", data, actor, person, "保存实施方案")
        if issues:
            raise ValueError(issues[0])
        if body.get("confirmed") is not True:
            raise ValueError("请确认条款范围、实施结果和验收依据")
        return _save(db, row, "待验收", data, actor, person, "提交验收", data["conclusion"])
    note = checked(body.get("note", ""), 1000)
    if not note:
        raise ValueError("请填写评审或重开意见")
    data = json.loads(row["data"])
    if op == "reopen":
        if state not in FINAL | {"待验收"}:
            raise ValueError("只能重新打开已提交或已定案的要求")
        return _save(db, row, "实施中", data, actor, person, "重新打开", note)
    if state != "待验收":
        raise ValueError("该项尚未提交验收")
    submitter = row["maker"] or row["actor"]
    reviewer = person.id if person else actor
    if person and row["maker"] == person.id:
        raise ValueError("请由另一位有验收权限的成员独立复核")
    if not person:
        review_gate.require_independent(
            db, proof.project, "requirement", row["id"], submitter, reviewer, body
        )
    if op == "return":
        return _save(db, row, "已退回", data, actor, person, "退回实施", note)
    current = _effective(proof, row, detail=True)
    if current["problems"]:
        raise ValueError("验收依据已发生变化。" + current["problems"][0])
    if body.get("confirmed") is not True:
        raise ValueError("请确认独立核对原文与实施证据")
    state = "不适用" if data["category"] == "不适用" else "已验收"
    return _save(
        db,
        row,
        state,
        current["details"],
        actor,
        person,
        "确认不适用" if state == "不适用" else "验收通过",
        note,
    )


def handle(service, body, person=None):
    project = checked(body.get("project"), 50)
    op = checked(body.get("op"), 20)
    if op in ("delta", "deltaSave", "deltaExport", "deltaAdvice"):
        from . import policy_changes

        return policy_changes.handle(service, body, person)
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE" if op in WRITES else "BEGIN")
        operations._require_project(db, project)
        proof = Proof(db, project)
        if op == "index":
            docs = documents(db, project)
            task = checked(body.get("task", ""), 40)
            selected = ""
            if task:
                item = db.execute(
                    "SELECT a.asset FROM trace_sources a JOIN tasks t ON t.id=a.task WHERE a.task=? AND t.project=?",
                    (task, project),
                ).fetchone()
                if item:
                    selected = item["asset"]
            return dict(items=docs, selected=selected)
        if op == "matrix":
            return matrix(db, project, body.get("asset"), proof)
        if op in ("suggest", "reuse"):
            from .trace_reuse import reuse

            return reuse(db, project, body, op == "reuse", person)
        if op == "export":
            if body.get("confirmed") is not True:
                raise ValueError("请确认内部导出范围")
            from .trace_export import export

            return export(db, project, body.get("asset"), proof)
        if op == "options":
            return proof.search(checked(body.get("kind"), 16), checked(body.get("q", ""), 120).casefold())
        actor = required(body.get("actor"), 40, "请填写经办人") if op in WRITES else ""
        if op == "assign":
            return _assign(db, project, body, actor, person)
        row = get(db, project, body.get("id"))
        if op == "detail":
            return detail(db, row, proof, person)
        if op == "snapshot":
            version = body.get("version")
            if type(version) is not int:
                raise ValueError("请选择历史版本")
            entry = db.execute(
                "SELECT * FROM trace_events WHERE item=? AND version=?", (row["id"], version)
            ).fetchone()
            if not entry:
                raise ValueError("未找到该历史版本")
            return dict(entry) | dict(details=json.loads(entry["data"]), data=None)
        if op == "mappings":
            return proof.options(json.loads(row["clause"]), checked(body.get("q", ""), 120).casefold())
        if op not in WRITES | {"check"}:
            raise ValueError("未知要求操作")
        if type(body.get("version")) is not int or body["version"] != row["version"]:
            raise ValueError("要求已更新，请刷新并重新核对")
        return change(db, row, body, proof, actor, person)


def report_rows(service, project):
    """Timeline only. Do not put original clauses, identities or fields in routine progress summaries."""
    with service.db() as db:
        db.execute("BEGIN")
        proof = Proof(db, project)
        rows = [
            dict(r)
            for r in db.execute(
                """SELECT i.id,a.version source,e.version,e.created,e.state,json_extract(e.data,'$.due') due
          FROM trace_items i JOIN trace_events e ON e.item=i.id JOIN catalog_assets a ON a.id=i.asset
          WHERE i.project=? ORDER BY i.asset,i.ordinal,e.version""",
                (project,),
            )
        ]
        stale = {
            r["id"]
            for r in db.execute("SELECT * FROM trace_items WHERE project=? AND state='已验收'", (project,))
            if _effective(proof, r)["state"] == "待重验"
        }
        for row in rows:
            row["stale"] = row["id"] in stale
        return rows
