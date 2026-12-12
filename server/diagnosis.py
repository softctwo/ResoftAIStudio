"""Review recurring delivery issues. Private observations and public knowledge have independent lifetimes."""

from __future__ import annotations
from collections import Counter
import datetime as dt
import json
import time
from uuid import uuid4

from . import diagnosis_patterns as patterns, operations
from .workbench import checked
from .reconciliation import required

SCHEMA = """
CREATE TABLE IF NOT EXISTS investigations(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id), current INTEGER NOT NULL,updated INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS dx_project ON investigations(project,updated);
CREATE TABLE IF NOT EXISTS diagnosis_versions(
 record TEXT NOT NULL REFERENCES investigations(id), version INTEGER NOT NULL,
 created INTEGER NOT NULL, editor TEXT NOT NULL, actor TEXT NOT NULL, op TEXT NOT NULL, stage TEXT NOT NULL,
 comment TEXT NOT NULL, facts TEXT NOT NULL, content TEXT NOT NULL, PRIMARY KEY(record,version)
);
CREATE TABLE IF NOT EXISTS diagnosis_cases(
 record TEXT NOT NULL, version INTEGER NOT NULL, ticket TEXT NOT NULL REFERENCES cases(id), revision INTEGER NOT NULL,
 PRIMARY KEY(record,version,ticket),FOREIGN KEY(record,version) REFERENCES diagnosis_versions(record,version)
);
CREATE INDEX IF NOT EXISTS dx_cases_ticket ON diagnosis_cases(ticket);
CREATE TABLE IF NOT EXISTS diagnosis_publications(
 record TEXT NOT NULL,version INTEGER NOT NULL,item TEXT NOT NULL REFERENCES knowledge(id),edition INTEGER NOT NULL,
 created INTEGER NOT NULL, PRIMARY KEY(record,version,item),
 FOREIGN KEY(record,version) REFERENCES diagnosis_versions(record,version)
);
"""
LIMITS = dict(
    title=120,
    theme=24,
    layer=24,
    owner=40,
    due=10,
    impact=1000,
    reason=2000,
    solution=2000,
    prevention=1200,
    proof=1200,
)
STAGES = {"save": "草稿", "submit": "待复核", "approve": "已复核", "return": "已退回", "withdraw": "已撤回"}
FACTS = (
    "id",
    "title",
    "category",
    "owner",
    "status",
    "version",
    "priority",
    "external",
    "task",
    "theme",
    "reopened",
)
BASE = """SELECT i.project,d.*,
         EXISTS(SELECT 1 FROM diagnosis_cases a JOIN cases b ON a.ticket=b.id
          WHERE a.record=d.record AND a.version=d.version AND (a.revision<>b.version OR i.project<>b.project)) stale
         FROM investigations i JOIN diagnosis_versions d ON i.id=d.record AND i.current=d.version WHERE i.project=? """


def _get(db, project, key, revision=None):
    row = db.execute(BASE + " AND i.id=?", (project, checked(key, 50))).fetchone()
    if not row:
        raise ValueError("项目中没有此归因记录")
    if revision is not None and (type(revision) is not int or row["version"] != revision):
        raise ValueError("归因记录已更新，请刷新后重新核对")
    return row


def _head(row):
    d = json.loads(row["content"])
    facts = json.loads(row["facts"])
    return dict(
        id=row["record"],
        version=row["version"],
        created=row["created"],
        actor=row["actor"],
        stage=row["stage"],
        stale=bool(row["stale"]),
        count=len(facts),
        **{k: d[k] for k in ("title", "theme", "layer", "owner", "due")},
    )


def _all(db, project):
    return db.execute(BASE + " ORDER BY i.updated DESC,i.rowid DESC", (project,))


def dashboard(db, project, body, person):
    records = []
    reviewed = set()
    covered = set()
    for row in _all(db, project):
        item = _head(row)
        refs = [r["id"] for r in json.loads(row["facts"])]
        covered.update(refs)
        if item["stage"] == "已复核" and not item["stale"]:
            reviewed.update(refs)
        records.append(item)
    selected = checked(body.get("theme", ""), 32)
    q = checked(body.get("q", ""), 100).casefold()
    scope = checked(body.get("scope", ""), 20)
    if scope not in ("all", "open", "new", "reopened", "high", "closed", ""):
        raise ValueError("请选择问题范围")
    page = body.get("page", 1)
    if type(page) is not int or not 1 <= page <= 1000000:
        raise ValueError("页数无效")
    groups = {}
    totals = Counter()
    matches = 0
    rows = []
    for raw in patterns.source(db, project):
        r = patterns.outline(raw)
        key = r["id"]
        closed = r["status"] == "已关闭"
        high = not closed and r["priority"] == "高"
        flags = {
            "all": True,
            "open": not closed,
            "closed": closed,
            "high": high,
            "new": key not in covered,
            "reopened": bool(r["reopened"]),
        }
        totals.update(k for k, v in flags.items() if v)
        if scope and not flags[scope]:
            continue
        if q and not any(
            q in (r[k] or "").casefold() for k in ("title", "external", "id", "area", "owner", "category")
        ):
            continue
        group = groups.setdefault(r["theme"], Counter())
        group.update(k for k, v in flags.items() if v)
        if selected and r["theme"] != selected:
            continue
        if 25 * (page - 1) <= matches < 25 * page:
            rows.append(r | dict(covered=key in covered, reviewed=key in reviewed))
        matches += 1
    return dict(
        records=records,
        groups=[
            dict(theme=k, **s)
            for k, s in sorted(groups.items(), key=lambda x: (-x[1]["high"], -x[1]["all"], x[0]))
        ],
        stats=totals | Counter({"reviewed": len(reviewed)}),
        total=matches,
        items=rows,
        themes=patterns.NAMES,
        layers=patterns.LAYERS,
    )


def selected_cases(db, project, refs, verify=True):
    if not isinstance(refs, list) or not 1 <= len(refs) <= 50:
        raise ValueError("每次归因请关联 1 至 50 条本项目问题")
    ids = []
    for ref in refs:
        if not isinstance(ref, dict) or type(ref.get("version")) is not int:
            raise ValueError("需提供准确的问题版本")
        key = checked(ref.get("id"), 50)
        if key in ids:
            raise ValueError("请移除重复问题")
        ids.append(key)
    cond = "AND c.id IN (" + ",".join("?" for _ in ids) + ")"
    current = {r["id"]: patterns.outline(r) for r in patterns.source(db, project, cond, ids)}
    result = []
    for ref in refs:
        row = current.get(ref["id"])
        if not row or (verify and row["version"] != ref["version"]):
            raise ValueError("来源问题不属于此项目或已发生变化，请重新核实证据")
        result.append(row)
    return result


def evidence(db, project, rows):
    items = []
    for r in rows:
        content = json.loads(
            db.execute("SELECT content FROM cases WHERE project=? AND id=?", (project, r["id"])).fetchone()[0]
        )
        external = db.execute(
            "SELECT base FROM issue_keys WHERE ticket=? AND project=?", (r["id"], project)
        ).fetchone()
        entries = content["history"]
        count = sum(
            1
            for old, new in zip(entries, entries[1:])
            if old["status"] == "已关闭" and new["status"] != "已关闭"
        )
        items.append(
            r
            | dict(
                note=content["note"],
                evidence=content["evidence"],
                retest=content["retest"],
                reportedCause=json.loads(external["base"]).get("cause", "") if external else "",
                reopenCount=count,
            )
        )
    return items


def detail(db, project, row, person):
    key = row["record"]
    facts = json.loads(row["facts"])
    current = selected_cases(db, project, facts, False)
    data = json.loads(row["content"])
    versions = db.execute("SELECT * FROM diagnosis_versions WHERE record=? ORDER BY version DESC", (key,))
    history = [
        dict(
            version=v["version"],
            stage=v["stage"],
            actor=v["actor"],
            created=v["created"],
            comment=v["comment"],
            data=json.loads(v["content"]),
            facts=json.loads(v["facts"]),
        )
        for v in versions
    ]
    shared = [
        dict(r)
        for r in db.execute(
            """SELECT p.item,p.version,p.edition,p.created,json_extract(k.content,'$.title') title,
                  json_extract(k.content,'$.kind') kind,json_extract(k.content,'$.status') status FROM diagnosis_publications p
                  JOIN knowledge k ON k.id=p.item WHERE p.record=? ORDER BY p.created DESC,p.rowid DESC""",
            (key,),
        )
    ]
    return _head(row) | dict(
        data=data,
        history=history,
        items=evidence(db, project, current),
        shared=shared,
        selfReview=not independent(db, key, person),
        mine=not person or row["editor"] == person.id,
        linked=[
            dict(x)
            for x in db.execute(
                """SELECT p.ticket,p.item,json_extract(k.content,'$.title') title,
            json_extract(k.content,'$.status') status FROM diagnosis_cases a JOIN product_signals p ON p.ticket=a.ticket
            JOIN knowledge k ON p.item=k.id WHERE a.record=? AND a.version=? AND p.project=?""",
                (key, row["version"], project),
            )
        ],
    )


def independent(db, key, person):
    return (
        not person
        or not db.execute(
            "SELECT 1 FROM diagnosis_versions WHERE record=? AND editor=? AND op IN ('save','submit')",
            (key, person.id),
        ).fetchone()
    )


def payload(body, strict):
    raw = body.get("data")
    if not isinstance(raw, dict):
        raise ValueError("请补充归因内容")
    data = {k: checked(raw.get(k, ""), v) for k, v in LIMITS.items()}
    if not data["title"] or not data["owner"]:
        raise ValueError("请填写复盘标题与责任人")
    if data["theme"] not in patterns.GUIDES or data["layer"] not in patterns.LAYERS:
        raise ValueError("请选择排查信号和根因所在环节")
    if data["due"]:
        try:
            if dt.date.fromisoformat(data["due"]).isoformat() != data["due"]:
                raise ValueError
        except ValueError:
            raise ValueError("请填写有效的整改日期") from None
    if strict and (
        data["theme"] == "待研判"
        or not all(data[k] for k in ("reason", "impact", "solution", "proof", "prevention"))
    ):
        raise ValueError("提请复核前请选择明确的信号，补齐影响、根因、措施、证据和防复发检查")
    return data


def write(db, project, body, op, person):
    actor = person.name if person else required(body.get("actor", ""), 40, "请填写经办人")
    key = checked(body.get("id", ""), 50)
    now = int(time.time())
    comment = checked(body.get("comment", ""), 1000)
    old = _get(db, project, key, body.get("version", 0)) if key else None
    if old and type(body.get("version")) is not int:
        raise ValueError("请指定当前归因版本")
    version = old["version"] + 1 if old else 1
    if op in ("save", "submit"):
        if old and old["stage"] == "待复核" and not old["stale"]:
            raise ValueError("请先撤回或退回复核")
        rows = selected_cases(db, project, body.get("items"))
        data = payload(body, op == "submit")
        facts = [{k: r[k] for k in FACTS} for r in rows]
        if old and old["stage"] == "已复核" and not comment:
            raise ValueError("修订复核记录需填写变更原因")
        if not key:
            key = uuid4().hex
            db.execute("INSERT INTO investigations VALUES(?,?,?,?)", (key, project, version, now))
    else:
        if not old or old["stage"] != "待复核":
            raise ValueError("仅待复核记录支持此操作")
        if op == "withdraw":
            if person and person.id != old["editor"]:
                raise ValueError("仅提报人可以撤回复核")
        elif not independent(db, key, person):
            raise ValueError("请由未参与撰写的其他复核成员处理")
        if not comment:
            raise ValueError("请记录核实依据或退回、撤回原因")
        if op == "approve" and old["stale"]:
            raise ValueError("问题有变化，请更新归因后重新提交")
        data = json.loads(old["content"])
        facts = json.loads(old["facts"])
    if op != "save" and body.get("confirmed") is not True:
        raise ValueError("请确认操作范围与关联问题")
    db.execute(
        "INSERT INTO diagnosis_versions VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            key,
            version,
            now,
            person.id if person else "",
            actor,
            op,
            STAGES[op],
            comment,
            json.dumps(facts, ensure_ascii=False),
            json.dumps(data, ensure_ascii=False),
        ),
    )
    db.executemany(
        "INSERT INTO diagnosis_cases VALUES(?,?,?,?)", [(key, version, r["id"], r["version"]) for r in facts]
    )
    db.execute("UPDATE investigations SET current=?,updated=? WHERE id=?", (version, now, key))
    return dict(id=key, version=version, stage=STAGES[op])


def similar(db, project, theme, key=""):
    result = []
    for row in _all(db, project):
        if row["record"] == key or row["stage"] != "已复核" or row["stale"]:
            continue
        data = json.loads(row["content"])
        if data["theme"] != theme:
            continue
        result.append(
            _head(row) | dict(solution=data["solution"], proof=data["proof"], prevention=data["prevention"])
        )
        if len(result) >= 5:
            break
    return result


def handle(service, body, person=None):
    project = checked(body.get("project"), 50)
    op = checked(body.get("op"), 24)
    editor = op in STAGES or op == "link"
    from . import diagnosis_links as links

    with service.db() as db:
        db.execute("BEGIN IMMEDIATE" if editor else "BEGIN")
        operations._require_project(db, project)
        if op == "index":
            return dashboard(db, project, body, person)
        if op == "related":
            row = selected_cases(db, project, [body])[0]
            return dict(theme=row["theme"], hints=row["hints"], matches=similar(db, project, row["theme"]))
        if op == "guide":
            theme = checked(body.get("theme"), 30)
            if theme not in patterns.GUIDES:
                raise ValueError("信号不存在")
            return dict(
                **patterns.info(theme),
                private=similar(db, project, theme, checked(body.get("id", ""), 50)),
                library=patterns.related(db, project, theme),
            )
        if op == "analyze":
            rows = selected_cases(db, project, body.get("items"))
            preview = evidence(db, project, rows)
        elif op in STAGES:
            return write(db, project, body, op, person)
        else:
            key = body.get("id")
            row = _get(db, project, key)
            if op == "detail":
                return detail(db, project, row, person)
            if type(body.get("version")) is not int or row["version"] != body["version"]:
                raise ValueError("归因版本发生变化")
            if op == "proposal":
                return links.propose(db, row, body)
            if op == "link":
                return links.link(db, row, body)
            if op == "export":
                return links.export(db, detail(db, project, row, person), body)
            raise ValueError("未知操作")
    return dict(items=preview, **patterns.rank(rows, body.get("model") is True))
