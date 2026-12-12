"""Curated, sanitized internal knowledge. No raw task payload joins on shared reads."""

import json
import time
import re
from uuid import uuid4
from .workbench import checked


SCHEMA = """
CREATE TABLE IF NOT EXISTS knowledge (
 id TEXT PRIMARY KEY, project TEXT REFERENCES projects(id),
 ticket TEXT, task TEXT, version INTEGER, created INTEGER, updated INTEGER, content TEXT);
CREATE TABLE IF NOT EXISTS adoption (
 project TEXT REFERENCES projects(id), item TEXT REFERENCES knowledge(id), version INTEGER,
 created INTEGER, content TEXT, PRIMARY KEY (project,item));
"""


def _items(db, project):
    items = []
    for row in db.execute(
        """SELECT k.*, a.version adopted,a.content copy,
                (SELECT COUNT(*) FROM adoption WHERE item=k.id) uses
                FROM knowledge k LEFT JOIN adoption a ON a.item=k.id AND a.project=?
                ORDER BY k.updated DESC,k.rowid DESC""",
        (project,),
    ):
        item = json.loads(row["content"])
        own = row["project"] == project
        item.update(
            {k: row[k] for k in ["id", "version", "created", "updated", "adopted", "uses"]}, own=own
        )
        if own:
            item.update(ticket=row["ticket"], task=row["task"])
        if row["copy"]:
            item["snapshot"] = json.loads(row["copy"])
        items.append(item)
    return items


def handle(service, body):
    project = checked(body.get("project"), 50)
    if project not in {p["id"] for p in service.projects()}:
        raise ValueError("项目不存在")
    op = body.get("op", "list")
    with service.db() as db:
        if op == "list":
            return _items(db, project)
        db.execute("BEGIN IMMEDIATE")
        key = checked(body.get("id", ""), 48)
        now = int(time.time())
        old = None
        if key:
            old = db.execute("SELECT * FROM knowledge WHERE id=?", (key,)).fetchone()
            if not old or type(body.get("version")) is not int or old["version"] != body["version"]:
                raise ValueError("条目已更新，请刷新核对最新版本")
        if op == "adopt" and old:
            db.execute(
                "INSERT OR REPLACE INTO adoption VALUES (?,?,?,?,?)",
                (project, key, old["version"], now, old["content"]),
            )
            return _items(db, project)
        if op != "publish" or body.get("confirmed") is not True:
            raise ValueError("请确认已完成脱敏")
        if old and old["project"] != project:
            raise ValueError("仅来源项目可更新已发布条目")
        data = {
            k: checked(body.get(k, ""), n)
            for k, n in [
                ("title", 100),
                ("kind", 20),
                ("area", 60),
                ("context", 1200),
                ("solution", 3000),
                ("acceptance", 1200),
                ("status", 20),
                ("release", 60),
                ("rules", 20000),
            ]
        }
        if not all(data[k] for k in ["title", "context", "solution", "acceptance", "area"]):
            raise ValueError("请补齐适用场景、处理方案与验收标准")
        if data["kind"] not in ["产品需求", "解决方案", "测试规则"]:
            raise ValueError("请选择知识类型")
        states = (
            ["待评估", "已排期", "研发中", "待验收", "已验收"] if data["kind"] == "产品需求" else ["已发布"]
        )
        if data["status"] not in states:
            raise ValueError("进度无效")
        if data["kind"] == "测试规则":
            from .analysis_tools import _table
            from .data_enhanced import validate_rules

            rules = _table(data["rules"], "共享测试规则", ("id", "field", "check", "arg", "message"), 48)
            validate_rules(rules)
        else:
            data["rules"] = ""
        text = " ".join(data.values())
        if re.search(
            r"\d{11,}|[\w.-]+@[\w.-]+\.\w+|(?:\d{1,3}\.){3}\d{1,3}|(?:口令|密码|secret|token)\s*[:=：]",
            text,
            re.I,
        ) or any(p["name"] in text for p in service.projects() if len(p["name"]) > 2):
            raise ValueError("检测到项目名、长串号码、网络地址或凭据特征，请脱敏后再发布")
        history = []
        if old:
            before = json.loads(old["content"])
            if data["kind"] != before["kind"]:
                raise ValueError("条目类别不可变更")
            history = before["history"]
            history.append(
                {k: before[k] for k in ["status", "title", "release"]} | {"time": old["updated"]}
            )
            db.execute(
                "UPDATE knowledge SET content=?,version=version+1,updated=? WHERE id=?",
                (json.dumps(data | dict(history=history), ensure_ascii=False), now, key),
            )
        else:
            ticket = checked(body.get("ticket", ""), 50)
            task = checked(body.get("task", ""), 50)
            for tab, ref in [("cases", ticket), ("tasks", task)]:
                if (
                    ref
                    and not db.execute(
                        f"SELECT 1 FROM {tab} WHERE id=? AND project=?", (ref, project)
                    ).fetchone()
                ):
                    raise ValueError("来源不在当前项目内")
            db.execute(
                "INSERT INTO knowledge VALUES(?,?,?,?,1,?,?,?)",
                (
                    uuid4().hex,
                    project,
                    ticket,
                    task,
                    now,
                    now,
                    json.dumps(data | dict(history=[]), ensure_ascii=False),
                ),
            )
        return _items(db, project)
