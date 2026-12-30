"""Versioned target definitions, with an independent sharing review for team installations."""

from __future__ import annotations

import io
import json
import time
import zlib
from uuid import uuid4
from . import knowledge, mapping_store, operations, standard_spec as spec, standard_plan
from .handover import Download
from .workbench import checked
from .reconciliation import required

SCHEMA = """
CREATE TABLE IF NOT EXISTS standard_editions(
 id TEXT PRIMARY KEY, series TEXT NOT NULL, project TEXT NOT NULL REFERENCES projects(id),
 space TEXT NOT NULL, code TEXT NOT NULL, title TEXT NOT NULL, version INTEGER NOT NULL,
 state TEXT NOT NULL, created INTEGER NOT NULL, member TEXT NOT NULL, author TEXT NOT NULL,
 reviewed INTEGER NOT NULL, reviewer TEXT NOT NULL, comment TEXT NOT NULL, origin TEXT NOT NULL,
 digest TEXT NOT NULL, tables INTEGER NOT NULL, fields INTEGER NOT NULL, definition BLOB NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS standards_number ON standard_editions(space,code,version)
 WHERE state IN ('已发布','待复核');
CREATE INDEX IF NOT EXISTS standards_scope ON standard_editions(project,state,created);
CREATE INDEX IF NOT EXISTS standards_series ON standard_editions(series,state,version);
CREATE TABLE IF NOT EXISTS standard_uses(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id),
 edition TEXT NOT NULL REFERENCES standard_editions(id), version INTEGER NOT NULL,
 created INTEGER NOT NULL, actor TEXT NOT NULL, note TEXT NOT NULL,
 signature TEXT NOT NULL, summary TEXT NOT NULL, plan BLOB NOT NULL,
 UNIQUE(project,edition,version,signature),
 FOREIGN KEY(project,version) REFERENCES mapping_books(project,version)
);
CREATE INDEX IF NOT EXISTS standard_history ON standard_uses(project,edition,created);
"""

PUBLIC = "*"
MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
META = "id,series,project,space,code,title,version,state,created,member,author,reviewed,reviewer,comment,origin,digest,tables,fields"


def pack(data):
    return zlib.compress(spec.dump(data).encode(), 4)


def unpack(data):
    return json.loads(zlib.decompress(data))


def download(data, name):
    return Download(io.BytesIO(data), len(data), name + ".xlsx", MIME)


def actor(body):
    return required(body.get("actor"), 40, "请填写操作人")


def confirm(body, token):
    if body.get("confirmed") is not True or body.get("token") != token:
        raise ValueError("当前依据已变化，请重新预检并确认操作")


def sample_flags(row):
    definition = unpack(row["definition"])
    sample = spec.is_sample(definition)
    return dict(sample=sample, readonly=sample, pending=spec.is_pending(definition))


def head(r, project, person):
    own = r["project"] == project
    result = {
        k: r[k]
        for k in (
            "id",
            "series",
            "code",
            "title",
            "version",
            "state",
            "reviewed",
            "digest",
            "tables",
            "fields",
        )
    }
    result.update(own=own, scope="shared" if r["space"] == PUBLIC else "project")
    if "definition" in r.keys():
        result.update(sample_flags(r))
    if own:
        result.update({k: r[k] for k in ("created", "author", "reviewer", "comment", "origin")})
        result["mine"] = not person or person.id == r["member"]
    return result


def get(db, project, key):
    row = db.execute(
        """SELECT * FROM standard_editions WHERE id=? AND
          (project=? OR (space='*' AND state='已发布'))""",
        (checked(key, 40), project),
    ).fetchone()
    if not row:
        raise ValueError("本项目无法访问该接口标准")
    return row


def latest(db, project, series):
    return db.execute(
        """SELECT * FROM standard_editions WHERE series=? AND state='已发布'
        AND (project=? OR space='*') ORDER BY version DESC LIMIT 1""",
        (series, project),
    ).fetchone()


def previous(db, row):
    last = db.execute(
        "SELECT definition FROM standard_editions WHERE series=? AND state='已发布' AND version=?",
        (row["series"], row["version"] - 1),
    ).fetchone()
    return unpack(last[0]) if last else []


def review_note(summary):
    if "reviewNote" in summary:
        return summary["reviewNote"] or ""
    return "未独立复核"


def history(db, project, person=None):
    items = []
    for u in db.execute(
        """SELECT u.id,u.created,u.actor,u.version,u.edition,u.summary,e.series,e.code,e.title,
         e.version revision FROM standard_uses u JOIN standard_editions e ON u.edition=e.id
         WHERE u.project=? ORDER BY u.created DESC,u.rowid DESC LIMIT 500""",
        (project,),
    ):
        summary = json.loads(u["summary"])
        items.append(
            {k: u[k] for k in u.keys() if k != "summary"}
            | summary
            | dict(reviewNote=review_note(summary))
        )
    return items


def index(db, project, person):
    items = []
    requests = []
    users = {}
    for row in db.execute(
        """SELECT s.series,count(distinct u.project) AS n,
         max(CASE WHEN u.project=? THEN s.version ELSE 0 END) adopted
         FROM standard_editions s JOIN standard_uses u ON s.id=u.edition
         WHERE s.state='已发布' AND (s.space='*' OR s.project=?) GROUP BY s.series""",
        (project, project),
    ):
        users[row["series"]] = dict(uses=row["n"], adopted=row["adopted"])
    q = f"""SELECT {META}, definition FROM (SELECT *, row_number() OVER (PARTITION BY series ORDER BY version DESC) AS position
           FROM standard_editions WHERE state='已发布' AND (space='*' OR project=?)) WHERE position=1
           ORDER BY reviewed DESC,code"""
    for row in db.execute(q, (project,)):
        items.append(head(row, project, person) | users.get(row["series"], dict(uses=0, adopted=0)))
    q = f"""SELECT {META}, definition FROM standard_editions WHERE project=? AND space='*'
           ORDER BY (state='待复核') DESC,created DESC,rowid DESC LIMIT 500"""
    for r in db.execute(q, (project,)):
        requests.append(head(r, project, person))
    return dict(items=items, requests=requests, uses=history(db, project, person), book=spec.book_info(db, project))


def describe(db, project, person, row):
    tables = unpack(row["definition"])
    versions = [
        head(r, project, person)
        for r in db.execute(
            f"""SELECT {META}, definition FROM standard_editions
        WHERE series=? AND state='已发布' AND (project=? OR space='*') ORDER BY version DESC""",
            (row["series"], project),
        )
    ]
    advice = None
    warning = ""
    if versions and versions[0]["id"] == row["id"]:
        try:
            advice = standard_plan.suggestions(db, project, tables)
        except ValueError as e:
            warning = str(e)
    return dict(
        item=head(row, project, person),
        versions=versions,
        definitions=tables,
        difference=spec.diff(previous(db, row), tables),
        advice=advice,
        warning=warning,
    )


def propose(db, project, person, body, save):
    scope = body.get("scope")
    if scope not in ("project", "shared"):
        raise ValueError("请选择接口适用范围")
    space = PUBLIC if scope == "shared" else project
    code = spec.code(body.get("code"))
    title = spec.title(body.get("title"))
    old = db.execute(
        """SELECT * FROM standard_editions WHERE space=? AND code=? AND state IN ('已发布','待复核')
                    ORDER BY version DESC LIMIT 1""",
        (space, code),
    ).fetchone()
    if old and old["project"] != project:
        raise ValueError("该标准编号已被占用，请联系标准维护方")
    if old and old["state"] == "待复核":
        raise ValueError("当前编号已有待复核版本，请先完成复核或撤回")
    if old and spec.is_sample(unpack(old["definition"])):
        raise ValueError("样例标准只读，请新建标准并改成项目接口编号")
    base = old["version"] if old else 0
    if body.get("parent", "") != (old["id"] if old else ""):
        raise ValueError("请从已有标准发起修订，或重新选择最新版本")
    source = body.get("source")
    if not isinstance(source, dict):
        raise ValueError("请选择标准来源")
    ignored = []
    if source.get("mode") == "book":
        tables = spec.from_book(db, project, source)
        origin = "项目工作簿 V" + str(source["version"])
    elif source.get("mode") == "file":
        tables, ignored = spec.read_file(db, source)
        origin = "接口文件"
    else:
        raise ValueError("缺少接口定义来源")
    if space == PUBLIC:
        screen(db, code, title, tables, project)
    digest = spec.digest([code, title, tables])
    if old and old["digest"] == digest:
        raise ValueError("本次接口与当前版本一致，无需重复登记")
    summary = dict(
        code=code,
        title=title,
        scope=scope,
        version=base + 1,
        origin=origin,
        digest=digest,
        tables=len(tables),
        fields=sum(len(t["fields"]) for t in tables),
        sample=spec.is_sample(tables),
        readonly=spec.is_sample(tables),
        pending=spec.is_pending(tables),
    )
    token = spec.digest([project, summary, old["id"] if old else "", ignored])
    changes = spec.diff(unpack(old["definition"]) if old else [], tables)
    if not save:
        return dict(
            token=token, item=summary, definitions=tables, difference=changes, ignoredColumns=ignored
        )
    confirm(body, token)
    if ignored and body.get("acceptIgnored") is not True:
        raise ValueError("请确认额外列仅作忽略，不会写入标准")
    if changes["counts"]["移除"] and body.get("acceptRemoved") is not True:
        raise ValueError("请先核对本版不再包含的字段")
    if space == PUBLIC and body.get("authorized") is not True:
        raise ValueError("提交公司范围的标准前，请确认授权与脱敏")
    key = uuid4().hex
    series = old["series"] if old else uuid4().hex
    stamp = int(time.time())
    review = space == PUBLIC and person is not None
    state = "待复核" if review else "已发布"
    db.execute(
        """INSERT INTO standard_editions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            key,
            series,
            project,
            space,
            code,
            title,
            base + 1,
            state,
            stamp,
            person.id if person else "",
            actor(body),
            0 if review else stamp,
            "",
            "",
            origin,
            digest,
            summary["tables"],
            summary["fields"],
            pack(tables),
        ),
    )
    return dict(id=key, state=state, version=base + 1)


def screen(db, code, title, tables, project=None):
    knowledge.screen(db, "\n".join([code, title, *(" ".join(f) for f in spec.flat(tables))]), project)


def resolve(db, project, person, row, body, withdraw):
    if not person or row["project"] != project or row["state"] != "待复核":
        raise ValueError("本项目没有这项待复核申请")
    confirm(body, row["digest"])
    if withdraw:
        if person.id != row["member"]:
            raise ValueError("只有提交人可以撤回")
        decision = "已撤回"
    else:
        if person.id == row["member"]:
            raise ValueError("请由另一位有复核权限的成员处理")
        decision = body.get("decision")
        if decision not in ("已发布", "已退回"):
            raise ValueError("请选择通过或退回")
        if decision == "已发布":
            if body.get("authorized") is not True:
                raise ValueError("请复核授权范围与脱敏结果")
            screen(db, row["code"], row["title"], unpack(row["definition"]), project)
    note = required(body.get("comment"), 300, "请填写复核或撤回意见，不含敏感信息")
    db.execute(
        "UPDATE standard_editions SET state=?,reviewed=?,reviewer=?,comment=? WHERE id=?",
        (decision, int(time.time()), person.name, note, row["id"]),
    )
    return dict(id=row["id"], state=decision)


def apply(db, project, row, body, save, person=None):
    cur = latest(db, project, row["series"])
    if row["state"] != "已发布" or not cur or cur["id"] != row["id"]:
        raise ValueError("请使用已发布的最新标准预检")
    tables = unpack(row["definition"])
    if spec.is_pending(tables):
        raise ValueError("物理名待定的标准不能采纳到项目，请先补齐英文物理标识")
    chosen = spec.selection(body.get("tables"), {t["table"] for t in tables})
    if any(name.upper() in spec.SAMPLE_TABLES for name in chosen):
        raise ValueError("采纳到项目前须把样例表编号改成项目接口编号")
    raw, plan = standard_plan.plan(db, project, row["series"], tables, body)
    token = spec.digest([project, row["id"], row["digest"], plan])
    if not save:
        return dict(plan=plan, token=token)
    confirm(body, token)
    if plan["impact"]["regressions"] and body.get("acceptBlocked") is not True:
        raise ValueError("请确认受影响的可联调场景")
    if plan["sync"] and body.get("acceptChanges") is not True:
        raise ValueError("请单独确认使用标准修订项目定义")
    note = required(body.get("note"), 400, "请记录采纳依据")
    who = actor(body)
    version = plan["base"]
    if plan["modified"]:
        info = f"采纳 {row['code']} V{row['version']} · {len(plan['pairs'])} 表 · {who}"
        mapping_store.save_in(db, project, raw, version, info, author=who)
        version += 1
    if not version:
        raise ValueError("项目尚未生成工作簿")
    key = uuid4().hex
    fingerprint = spec.digest(plan["pairs"])
    prior = db.execute(
        """SELECT id FROM standard_uses WHERE project=? AND edition=? AND version=? AND signature=?""",
        (project, row["id"], version, fingerprint),
    ).fetchone()
    if prior:
        return dict(id=prior["id"], version=version, existing=True, modified=False)
    db.execute(
        """INSERT INTO standard_uses VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (
            key,
            project,
            row["id"],
            version,
            int(time.time()),
            who,
            note,
            fingerprint,
            spec.dump(
                dict(
                    amount=len(plan["pairs"]),
                    counts=plan["counts"],
                    modified=plan["modified"],
                    reviewNote="" if person else "未独立复核",
                )
            ),
            pack(plan),
        ),
    )
    return dict(id=key, version=version, existing=False, modified=plan["modified"])


def usage(db, project, person, key):
    row = db.execute(
        "SELECT * FROM standard_uses WHERE project=? AND id=?", (project, checked(key, 40))
    ).fetchone()
    if not row:
        raise ValueError("未找到本项目采纳记录")
    item = head(get(db, project, row["edition"]), project, person)
    summary = json.loads(row["summary"])
    return {k: row[k] for k in ("id", "actor", "created", "note", "version")} | dict(
        item=item, plan=unpack(row["plan"]), reviewNote=review_note(summary)
    )


def report(data):
    from .mapping_excel import write_workbook
    from .trace_export import clean, stamp

    item, plan = data["item"], data["plan"]
    impact = plan["impact"]
    general = [
        ["取数标准采纳", "项目内复核依据"],
        ["标准编号", item["code"]],
        ["名称", item["title"]],
        ["接口版本", item["version"]],
        ["定义 SHA-256", item["digest"]],
        ["采纳人", data["actor"]],
        ["采纳时间", stamp(data["created"])],
        ["依据", data["note"]],
        ["复核状态", data.get("reviewNote") or "团队模式采纳"],
        ["工作簿基线", plan["base"]],
        ["工作簿版本", data["version"]],
        ["策略", "同步定义" if plan["sync"] else "保留项目差异"],
        ["涉及场景", impact["affected"]],
        ["原可联调", impact["before"]],
        ["现可联调", impact["after"]],
        ["回退至待完善", len(impact["regressions"])],
        ["工作簿 SHA-256", plan["bookDigest"]],
        ["使用说明", "新增映射只保留目标引用。按业务访谈与客户元数据补齐来源，再执行联调。"],
    ]
    pages = [
        ("采纳记录", general, [24, 90]),
        (
            "表对应关系",
            [["标准目标表", "项目表 ID"]] + [[v["table"], v["id"]] for v in plan["pairs"]],
            [38, 30],
        ),
        (
            "字段与表变化",
            [["目标表", "目标字段", "处理", "属性", "原项目定义", "标准定义"]]
            + [
                [d["table"], d["field"], d["action"], "、".join(d["tags"]), d["before"], d["after"]]
                for d in plan["details"]
            ],
            [28, 26, 17, 30, 45, 45],
        ),
        ("需重新联调", [["场景 ID"]] + [[s] for s in impact["regressions"]], [35]),
    ]
    files = []
    for label, rows, widths in pages:
        for i in range(1, max(len(rows), 2), 20000):
            files.append(
                dict(
                    name=label + (" " + str(1 + i // 20000) if i > 1 else ""),
                    headerRow=1,
                    freeze="A2",
                    rows=[[clean(v) for v in r] for r in [rows[0], *rows[i : i + 20000]]],
                    widths=widths,
                )
            )
    return download(write_workbook(files), "RegPilot-Alignment-" + data["id"][:10])


def handle(service, body, person=None):
    project = checked(body.get("project"), 50)
    op = checked(body.get("op"), 20)
    if service.team_enabled and person is None:
        raise ValueError("团队操作需要登录")
    if person:
        from .access import STANDARDS

        person.require(project, STANDARDS.get(op, ("", ""))[0])
        body = body | dict(actor=person.name)
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE" if op in ("apply", "propose", "resolve", "withdraw") else "BEGIN")
        operations._require_project(db, project)
        if op == "index":
            return index(db, project, person)
        if op == "example":
            return download(spec.workbook(spec.SAMPLE), "RegPilot-Interface-Example")
        if op in ("prepare", "propose"):
            return propose(db, project, person, body, op == "propose")
        key = body.get("id")
        if op in ("usage", "report"):
            result = usage(db, project, person, key)
            return result if op == "usage" else report(result)
        row = get(db, project, key)
        if op == "detail":
            return describe(db, project, person, row)
        if op in ("resolve", "withdraw"):
            return resolve(db, project, person, row, body, op == "withdraw")
        if op == "download":
            if row["state"] != "已发布":
                raise ValueError("只可下载已发布的接口")
            return download(
                spec.workbook(unpack(row["definition"])), f"RegPilot-{row['code']}-v{row['version']}"
            )
        if op in ("preview", "apply"):
            return apply(db, project, row, body, op == "apply", person)
    raise ValueError("标准操作无效")
