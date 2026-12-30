"""Only curated content crosses a project boundary. Evidence and review records stay with the source."""

import json
import re
import time
from uuid import uuid4

from . import knowledge_screen
from .workbench import checked


SCHEMA = """
CREATE TABLE IF NOT EXISTS knowledge (
 id TEXT PRIMARY KEY, project TEXT REFERENCES projects(id),
 ticket TEXT, task TEXT, version INTEGER, created INTEGER, updated INTEGER, content TEXT);
CREATE TABLE IF NOT EXISTS adoption (
 project TEXT REFERENCES projects(id), item TEXT REFERENCES knowledge(id), version INTEGER,
 created INTEGER, content TEXT, PRIMARY KEY (project,item));
CREATE TABLE IF NOT EXISTS knowledge_versions(
 item TEXT REFERENCES knowledge(id),version INTEGER,updated INTEGER,content TEXT,
 PRIMARY KEY(item,version));
CREATE TABLE IF NOT EXISTS knowledge_inbox(
 id TEXT PRIMARY KEY,project TEXT REFERENCES projects(id),creator TEXT,author TEXT,created INTEGER,
 state TEXT, content TEXT, reviewer TEXT DEFAULT '',reviewed INTEGER DEFAULT 0,comment TEXT DEFAULT '',item TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS knowledge_inbox_project ON knowledge_inbox(project,created);
""" + knowledge_screen.SCHEMA
PRODUCT_STEPS = ("待评估", "已排期", "研发中", "待验收", "已验收")
LIMITS = dict(
    title=100,
    kind=20,
    area=60,
    context=1200,
    solution=3000,
    acceptance=1200,
    status=20,
    release=60,
    rules=20000,
)
SENSITIVE = re.compile(
    r"\d{11,}|[\w.-]+@[\w.-]+\.\w+|(?:\d{1,3}\.){3}\d{1,3}|(?:口令|密码|secret|token|password)\s*[:=：]|rp_[\w-]{32,}|-----BEGIN [A-Z ]*PRIVATE KEY|(?:ssh|https?|jdbc|sftp)://|/(?:Users|home)/|[A-Z]:\\|Bearer\s+[\w.-]{10,}",
    re.I,
)


def screen(db, text, project=None):
    hits = knowledge_screen.inspect(db, text, project, SENSITIVE)
    if hits:
        raise ValueError(knowledge_screen.message(hits, override=False))


def _items(db, project):
    from . import delta_reuse, reuse_trials

    links = delta_reuse.project_links(db, project)
    result = []
    tickets = {}
    for k, ticket in db.execute(
        "SELECT item,ticket FROM product_signals WHERE project=? AND ticket<>''", (project,)
    ):
        tickets.setdefault(k, []).append(ticket)
    for row in db.execute(
        """SELECT k.*, a.version adopted,a.content copy,
                (SELECT COUNT(*) FROM adoption WHERE item=k.id) uses
                FROM knowledge k LEFT JOIN adoption a ON a.item=k.id AND a.project=?
                ORDER BY k.updated DESC,k.rowid DESC""",
        (project,),
    ):
        item = json.loads(row["content"])
        own = row["project"] == project
        item.update({k: row[k] for k in ["id", "version", "created", "updated", "adopted", "uses"]}, own=own)
        if own:
            item.update(ticket=row["ticket"], task=row["task"])
        if row["id"] in links:
            item["investigations"] = links[row["id"]]
        if row["id"] in tickets:
            item["projectTickets"] = tickets[row["id"]]
        if row["copy"]:
            item["snapshot"] = json.loads(row["copy"])
            reuse_trials.decorate(item["snapshot"])
        reuse_trials.decorate(item)
        result.append(item)
    return result


def original(db, body):
    key = checked(body.get("id", ""), 48)
    if not key:
        return None
    row = db.execute("SELECT * FROM knowledge WHERE id=?", (key,)).fetchone()
    if not row or type(body.get("version")) is not int or row["version"] != body["version"]:
        raise ValueError("条目已更新，请刷新核对最新版本")
    return row


def validate(db, project, body):
    if body.get("confirmed") is not True:
        raise ValueError("请确认已完成脱敏")
    old = original(db, body)
    if old and old["project"] != project:
        raise ValueError("仅来源项目可更新已发布条目")
    data = {k: checked(body.get(k, ""), limit) for k, limit in LIMITS.items()}
    if not all(data[k] for k in ("title", "context", "solution", "acceptance", "area")):
        raise ValueError("请补齐适用场景、处理方案与验收标准")
    if data["kind"] not in ("产品需求", "解决方案", "测试规则"):
        raise ValueError("请选择知识类型")
    if data["status"] not in (PRODUCT_STEPS if data["kind"] == "产品需求" else ("已发布",)):
        raise ValueError("进度无效")
    if data["kind"] == "测试规则":
        from .analysis_tools import _table
        from .data_enhanced import validate_rules

        rules = _table(data["rules"], "共享测试规则", ("id", "field", "check", "arg", "message"), 48)
        validate_rules(rules)
    else:
        data["rules"] = ""
    hits = knowledge_screen.inspect(db, " ".join(data.values()), project, SENSITIVE)
    reason = knowledge_screen.enforce(hits, body)
    if old and data["kind"] != json.loads(old["content"])["kind"]:
        raise ValueError("条目类别不可变更")
    sources = {}
    for key, table in (("ticket", "cases"), ("task", "tasks")):
        ref = old[key] if old else checked(body.get(key, ""), 50)
        if (
            ref
            and not db.execute(f"SELECT 1 FROM {table} WHERE id=? AND project=?", (ref, project)).fetchone()
        ):
            raise ValueError("来源不在当前项目内")
        sources[key] = ref
    if "diagnosisId" in body:
        from . import diagnosis_links

        diagnosis_links.validate(db, project, body, sources, data, old)
    if "investigation" in body:
        from . import delta_reuse

        delta_reuse.validate(db, project, body, sources, data, old)
    return old, data, sources, hits, reason


def record_override(db, project, body, data, hits, reason):
    if reason:
        knowledge_screen.audit(
            db,
            project,
            data["title"],
            body.get("actor") or "本机用户",
            reason,
            hits,
        )


def revision(db, old, data, now):
    before = json.loads(old["content"])
    history = before.get("history", [])
    history.append({k: before[k] for k in ["status", "title", "release"]} | {"time": old["updated"]})
    prior = {k: v for k, v in before.items() if k != "history"}
    db.execute(
        "INSERT OR IGNORE INTO knowledge_versions VALUES(?,?,?,?)",
        (old["id"], old["version"], old["updated"], json.dumps(prior, ensure_ascii=False)),
    )
    db.execute(
        "UPDATE knowledge SET content=?,version=version+1,updated=? WHERE id=?",
        (json.dumps(data | dict(history=history), ensure_ascii=False), now, old["id"]),
    )


def publish(db, project, body):
    old, data, sources, hits, reason = validate(db, project, body)
    if data["kind"] == "产品需求":
        if old:
            previous = json.loads(old["content"])
            if previous["status"] != "待评估" or data["status"] not in ("待评估", "已排期"):
                raise ValueError("请在产品需求池变更研发状态")
            if data["status"] == "已排期" and not data["release"]:
                raise ValueError("排期必须指定目标版本")
        elif data["status"] != "待评估":
            raise ValueError("新需求必须从待评估开始")
        if (
            not old
            and sources["ticket"]
            and db.execute(
                "SELECT 1 FROM product_signals WHERE project=? AND ticket=?", (project, sources["ticket"])
            ).fetchone()
        ):
            raise ValueError("来源问题已关联需求，请查看需求池")
    now = int(time.time())
    if old:
        key = old["id"]
        revision(db, old, data, now)
    else:
        key = uuid4().hex
        db.execute(
            "INSERT INTO knowledge VALUES(?,?,?,?,1,?,?,?)",
            (
                key,
                project,
                sources["ticket"],
                sources["task"],
                now,
                now,
                json.dumps(data | dict(history=[]), ensure_ascii=False),
            ),
        )
    if data["kind"] == "产品需求":
        from . import product

        product.initialize(db, key, project, sources["ticket"], now)
    if sources.get("diagnosisId"):
        from . import diagnosis_links

        diagnosis_links.attach(db, project, sources, key, data["kind"] == "产品需求")
    if sources.get("investigation"):
        from . import delta_reuse

        delta_reuse.attach(db, project, sources, key)
    record_override(db, project, body, data, hits, reason)
    return key


def handle(service, body):
    project = checked(body.get("project"), 50)
    if project not in {p["id"] for p in service.projects()}:
        raise ValueError("项目不存在")
    op = body.get("op", "list")
    from . import reuse_trials

    if op in reuse_trials.OPS:
        return reuse_trials.handle(service, project, body)
    with service.db() as db:
        if op == "list":
            return _items(db, project)
        db.execute("BEGIN IMMEDIATE")
        if op == "publish" and body.get("preview") is True:
            return knowledge_screen.preview(db, project, body, SENSITIVE)
        if op == "publish" and body.get("saveWords") is True:
            return dict(words=knowledge_screen.save_words(db, project, body.get("words")))
        if op == "adopt":
            old = original(db, body)
            if not old:
                raise ValueError("请选择知识条目")
            db.execute(
                "INSERT OR REPLACE INTO adoption VALUES (?,?,?,?,?)",
                (project, old["id"], old["version"], int(time.time()), old["content"]),
            )
        elif op == "publish":
            if service.team_enabled:
                raise ValueError("团队模式下请先提交共享复核")
            publish(db, project, body)
        else:
            raise ValueError("未知知识操作")
        return _items(db, project)
