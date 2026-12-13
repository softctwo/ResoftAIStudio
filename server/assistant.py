"""Read-only project assistant and optional, immutable internal briefing archives."""

from __future__ import annotations

import base64
import hmac
import io
import json
import secrets
import time
from uuid import uuid4

from . import (
    assistant_evidence as evidence,
    assistant_route as routes,
    local_model,
    operations,
    handover,
    report,
)
from .dossier_sources import signature
from .etl_runtime import dump
from .reconciliation import required
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS assistant_briefs(
 id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),actor TEXT NOT NULL,member TEXT NOT NULL,
 created INTEGER NOT NULL,title TEXT NOT NULL,scope TEXT NOT NULL,digest TEXT NOT NULL,snapshot TEXT NOT NULL,
 checksum TEXT NOT NULL, UNIQUE(project,member,actor,digest)
);
CREATE INDEX IF NOT EXISTS brief_project ON assistant_briefs(project,created);
"""
# A selection may only be archived from a result returned by this server process.
_SEAL = secrets.token_bytes(32)
ARCHIVE = ("overview", "issues", "delivery", "tests", "governance", "register")


def _token(digest, who, member, choice):
    return hmac.digest(_SEAL, signature([digest, who, member, choice]).encode(), "sha256").hex()


def advise(result, use_model):
    choices = result["actions"]
    choice = dict(mode="项目数据与内置规则", index=0, created=int(time.time()))
    if result["scope"] not in ARCHIVE or not use_model or len(choices) < 2:
        return choice
    allowed = [x for x in choices if x["rank"] == 0] or [x for x in choices if x["rank"] <= 2] or choices
    if len(allowed) < 2:
        return choice
    # Only codes from the fixed catalogue and counts. No names, custom prompts or evidence text.
    board = [dict(类别=a["label"], 数量=a["n"], 优先级=a["rank"]) for a in allowed]
    try:
        top = local_model._generate(
            "从候选事项选一项优先跟进，先考虑关键路径、逾期和受阻问题，再结合数量。优先级数字越小越紧急。只能返回候选中的类别。",
            {"工作": routes.SCOPES[result["scope"]], "候选": board},
            {"priority": {"type": "string", "enum": [x["类别"] for x in board]}},
            64,
        )["priority"]
        item = next(x for x in allowed if x["label"] == top)
        choice.update(index=choices.index(item), mode=local_model.status()["model"] + " · 本地排序")
    except (ValueError, StopIteration, KeyError):
        choice["mode"] = "本地模型未给出有效排序 · 采用内置规则"
    return choice


def _answer(result, choice, who):
    actions = result["actions"][:]
    if actions:
        actions.insert(0, actions.pop(choice["index"]))
    return result | dict(actor=who, created=choice["created"], mode=choice["mode"], actions=actions)


def ask(service, project, body, actor, member):
    plan = routes.plan(
        checked(body.get("prompt", ""), 2000),
        checked(body.get("scope", ""), 30),
        checked(body.get("filter", ""), 24),
        checked(body.get("term", ""), 80),
    )
    if plan is None:
        return dict(handled=False)
    with service.db() as db:
        db.execute("BEGIN")
        result = evidence.collect(db, project, plan, actor)
    choice = advise(result, body.get("model") is True)
    answer = _answer(result, choice, actor)
    if plan["scope"] == "knowledge":
        answer["term"] = plan["term"]
    if plan["scope"] in ARCHIVE:
        answer.update(seal=_token(result["digest"], actor, member, choice), choice=choice)
    return dict(handled=True, answer=answer)


def _row(db, project, key):
    r = db.execute(
        "SELECT * FROM assistant_briefs WHERE project=? AND id=?", (project, checked(key, 40))
    ).fetchone()
    if not r:
        raise ValueError("当前项目中未找到此简报")
    payload = json.loads(r["snapshot"])
    if signature(payload) != r["checksum"]:
        raise ValueError("简报归档校验未通过，请核对备份")
    return payload | dict(id=r["id"], saved=r["created"], checksum=r["checksum"])


def _plan(body):
    scope = checked(body.get("scope", ""), 22)
    f = body.get("filters", [])
    if (
        scope not in ARCHIVE
        or not isinstance(f, list)
        or len(f) > len(routes.FILTERS)
        or any(not isinstance(k, str) or k not in routes.FILTERS for k in f)
        or (scope != "issues" and f)
    ):
        raise ValueError("请选择可归档的项目研判结果")
    return dict(scope=scope, filters=f)


def save(db, project, body, who, member):
    required(who, 40, "请先完善当前用户姓名")
    choice = body.get("choice")
    seal = checked(body.get("seal", ""), 64)
    digest = checked(body.get("digest", ""), 64)
    if (
        not isinstance(choice, dict)
        or not seal.isascii()
        or not hmac.compare_digest(seal, _token(digest, who, member, choice))
    ):
        raise ValueError("研判结果已失效，请重新生成后再归档")
    plan = _plan(body)
    facts = evidence.collect(db, project, plan, who)
    if digest != facts["digest"]:
        raise ValueError("项目进展已有变化，请刷新研判后再归档")
    result = _answer(facts, choice, who)
    key = uuid4().hex
    db.execute(
        """INSERT INTO assistant_briefs VALUES(?,?,?,?,?,?,?,?,?,?)
       ON CONFLICT(project,member,actor,digest) DO NOTHING""",
        (
            key,
            project,
            who,
            member,
            int(time.time()),
            result["title"],
            plan["scope"],
            digest,
            dump(result),
            signature(result),
        ),
    )
    stored = db.execute(
        "SELECT id FROM assistant_briefs WHERE project=? AND member=? AND actor=? AND digest=?",
        (project, member, who, digest),
    ).fetchone()[0]
    return _row(db, project, stored) | dict(repeated=stored != key, changed=False)


def word(brief):
    blocks = [
        ("title", brief["title"]),
        ("meta", f"{brief['projectName']}    /    内部简报    /    {handover._when(brief['created'])}"),
        ("meta", f"经办人　{brief['actor']}    /    {brief['mode']}"),
        ("section", "当前情况"),
        ("p", brief["summary"]),
    ]
    m = brief["metrics"]
    if m:
        blocks.append(("table", ([x["label"] for x in m], [[str(x["value"]) for x in m]], [2300] * len(m))))
    if brief["actions"]:
        blocks.append(("section", "建议安排"))
        for x in brief["actions"]:
            blocks.extend([("item", x["title"] + "　" + x["fact"]), ("p", x["action"])])
    if brief["distribution"]:
        blocks.append(("section", "主要责任人"))
        blocks.append(("p", "　　".join(f"{r['label']}　{r['value']} 项" for r in brief["distribution"])))
    for s in brief["sections"]:
        if not s["items"]:
            continue
        blocks.append(("section", f"{s['label']}　列出 {len(s['items'])} / {s['total']}"))
        rows = [
            [
                f"{x['category']}　{x['title']}",
                x["summary"],
                x["note"],
                x["id"].partition(":")[2][:8].upper()
                if x["kind"] == "register"
                else (x["id"][:8].upper() + x["id"][32:] or "—"),
            ]
            for x in s["items"]
        ]
        blocks.append(
            ("table", (["项目记录", "情况", "需核实事项", "记录短号"], rows, [2800, 2800, 2400, 1200]))
        )
    blocks.extend(
        [
            ("section", "统计说明"),
            ("p", brief["note"]),
            ("meta", "此为研判当时的项目内部摘要，后续进展请查看原始记录。"),
            ("meta", "简报编号　" + brief["id"]),
            ("meta", "内容 SHA-256　" + brief["checksum"]),
        ]
    )
    data = base64.b64decode(report._docx(blocks, "RegPilot    /    项目研判    /    内部资料"))
    return handover.Download(
        io.BytesIO(data),
        len(data),
        "RegPilot-Brief-" + brief["id"][:10] + ".docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


def handle(service, body, person=None):
    op = checked(body.get("op", ""), 22)
    project = checked(body.get("project"), 50)
    actor = person.name if person else checked(body.get("actor", ""), 40)
    member = person.id if person else ""
    if op == "ask":
        return ask(service, project, body, actor, member)
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE" if op == "save" else "BEGIN")
        operations._require_project(db, project)
        if op == "save":
            return save(db, project, body, actor, member)
        if op == "history":
            return [
                dict(r)
                for r in db.execute(
                    """SELECT id,actor,created,scope,title FROM assistant_briefs
               WHERE project=? ORDER BY rowid DESC""",
                    (project,),
                )
            ]
        if op in ("detail", "export"):
            archived = _row(db, project, body.get("id", ""))
            if op == "export":
                return word(archived)
            facts = evidence.collect(db, project, _plan(archived), archived["actor"])
            return archived | dict(changed=archived["digest"] != facts["digest"])
    raise ValueError("不支持的研判请求")
