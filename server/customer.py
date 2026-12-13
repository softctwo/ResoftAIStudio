"""Immutable customer definitions, per-system version checks and stable references to source materials."""

from __future__ import annotations

import hashlib
import json
import time
from uuid import uuid4
from collections import Counter

from . import materials, meta_snapshot as snapshot, operations
from .etl_runtime import dump
from .reconciliation import required
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS customer_versions(
 id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),
 system TEXT NOT NULL,system_key TEXT NOT NULL,version INTEGER NOT NULL,
 parent TEXT NOT NULL,created INTEGER NOT NULL,actor TEXT NOT NULL,note TEXT NOT NULL,
 digest TEXT NOT NULL,config TEXT NOT NULL,summary TEXT NOT NULL,
 UNIQUE(project,system_key,version)
);
CREATE TABLE IF NOT EXISTS customer_fields(
 asset TEXT NOT NULL REFERENCES customer_versions(id),
 address TEXT NOT NULL,table_name TEXT NOT NULL,field TEXT NOT NULL,datatype TEXT NOT NULL,
 name TEXT NOT NULL,table_label TEXT NOT NULL, nullable TEXT NOT NULL,is_key TEXT NOT NULL,
 domain TEXT NOT NULL,note TEXT NOT NULL,line INTEGER NOT NULL, status TEXT NOT NULL,level TEXT NOT NULL, reason TEXT NOT NULL,
 PRIMARY KEY(asset,address)
);
CREATE INDEX IF NOT EXISTS customer_field_table ON customer_fields(asset,table_name,field);
CREATE INDEX IF NOT EXISTS customer_field_diff ON customer_fields(asset,status,level);
CREATE TABLE IF NOT EXISTS customer_adoptions(
 asset TEXT NOT NULL REFERENCES customer_versions(id),project TEXT NOT NULL,book INTEGER NOT NULL,
 created INTEGER NOT NULL,actor TEXT NOT NULL,summary TEXT NOT NULL, PRIMARY KEY(project,book),
 FOREIGN KEY(project,book) REFERENCES mapping_books(project,version)
);
CREATE TABLE IF NOT EXISTS customer_cases(
 asset TEXT NOT NULL REFERENCES customer_versions(id),address TEXT NOT NULL,ticket TEXT NOT NULL REFERENCES cases(id),
 PRIMARY KEY(asset,address)
);
CREATE INDEX IF NOT EXISTS customer_by_case ON customer_cases(ticket);
"""


def latest(db, project, system):
    return db.execute(
        "SELECT * FROM customer_versions WHERE project=? AND system_key=? ORDER BY version DESC LIMIT 1",
        (project, system.casefold()),
    ).fetchone()


def version(db, project, key):
    row = db.execute(
        "SELECT * FROM customer_versions WHERE project=? AND id=?", (project, checked(key, 40))
    ).fetchone()
    if not row:
        raise ValueError("本项目没有此元数据版本")
    return row


def public(row, detail=False):
    item = {k: row[k] for k in ("id", "system", "version", "parent", "created", "actor", "note", "digest")}
    item["summary"] = json.loads(row["summary"])
    if detail:
        item["config"] = json.loads(row["config"])
    return item


def current(db, project, asset):
    latest_id = latest(db, project, asset["system"])["id"]
    return asset["id"] == latest_id


def versions(db, project):
    rows = db.execute(
        "SELECT * FROM customer_versions WHERE project=? ORDER BY created DESC,rowid DESC", (project,)
    )
    books = db.execute(
        "SELECT version,name,created FROM mapping_books WHERE project=? ORDER BY version DESC", (project,)
    )
    return dict(items=[public(r) for r in rows], books=[dict(r) for r in books])


def selected(db, asset):
    return {
        r["address"]: snapshot.from_row(r)
        for r in db.execute("SELECT * FROM customer_fields WHERE asset=? AND status!='移除'", (asset,))
    }


def changes(cols, before):
    for key, c in cols.items():
        old = before.get(key)
        yield c, old, snapshot.change(old, c)
    for key, old in before.items():
        if key not in cols:
            yield old, old, snapshot.change(old, None)


def inspect(service, project, body, save=False):
    system = required(body.get("system"), 64, "请填写源系统名称")
    note = checked(body.get("note", ""), 240)
    source = body.get("source")
    receipt = None
    receipt_id = checked(body.get("collect", ""), 40)
    if not isinstance(source, dict):
        raise ValueError("请选择本项目数据字典")
    with service.db() as db:
        if receipt_id:
            from . import collection, collection_return

            row = collection.get(db, project, receipt_id)
            spec = collection.pending(db, project, row)
            if system != row["system"]:
                raise ValueError("采集单所属源系统不一致")
            receipt = collection_return.Receipt(row, spec)
        doc = materials.get(db, project, source.get("id"))
        parent = latest(db, project, system)
        if parent:
            system = parent["system"]
        previous = parent["id"] if parent else ""
        if save and body.get("parent") != previous:
            raise ValueError("字典基线已变化，请重新预检")
        before = selected(db, previous) if previous else {}
    config = dict(
        system=system,
        columns=body.get("columns"),
        fixed=checked(body.get("fixed", ""), 192),
        source=materials.select(doc, source),
        sha=doc["sha"],
        name=doc["name"],
        fillDown=body.get("fillDown") is True,
    )
    with materials.table(service, project, doc, config["source"]) as (headers, records):
        if receipt:
            receipt.bind(config, headers)
            columns, info = snapshot.parse(
                list(collection_return.ROLES), receipt.rows(headers, records, before), config
            )
        else:
            columns, info = snapshot.parse(headers, records, config)
    coverage = receipt.coverage(columns) if receipt else None
    digest = info.pop("digest")
    errors = info.pop("errors")
    warnings = info.pop("warnings")
    stats = Counter()
    samples = []
    for c, old, (status, level, reason) in changes(columns, before):
        stats[status] += 1
        if level == "高":
            stats["高"] += 1
        if status != "未变" and (len(samples) < 12 or level == "高" and len(samples) < 30):
            samples.append(
                dict(
                    table=c.table,
                    field=c.field,
                    name=c.name,
                    status=status,
                    level=level,
                    reason=reason,
                    old=old.type if old else "",
                    type=c.type if status != "移除" else "",
                )
            )
    samples.sort(key=lambda r: r["level"] != "高")
    info.update(
        added=stats["新增"],
        removed=stats["移除"],
        modified=stats["变更"],
        unchanged=stats["未变"],
        high=stats["高"],
    )
    next_version = (parent["version"] if parent else 0) + 1
    unchanged = bool(parent and parent["digest"] == digest)
    token = hashlib.sha256(
        json.dumps([project, config, digest, previous], ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()
    if not save:
        return dict(
            system=system,
            parent=previous,
            version=next_version,
            coverage=coverage,
            duplicate=unchanged,
            token=token,
            summary=info,
            samples=samples[:12],
            errors=errors,
            warnings=warnings,
        )
    if body.get("confirmed") is not True or body.get("token") != token:
        raise ValueError("请重新核对字典预检并确认数据授权")
    if unchanged and not receipt:
        raise ValueError("与当前版本定义一致，无需重复归档")
    if coverage and coverage["missing"] and body.get("acceptMissing") is not True:
        raise ValueError("请确认缺少的工作簿引用列并登记后续核查")
    if errors:
        raise ValueError("请先修复冲突和不完整的定义")
    if info["removed"] and body.get("acceptRemoved") is not True:
        raise ValueError("本次为全量替换，请确认遗漏或移除的字段")
    actor = required(body.get("actor"), 40, "请填写登记人")
    ident = uuid4().hex
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        last = latest(db, project, system)
        if previous != (last["id"] if last else ""):
            raise ValueError("字典基线已变化，请重新预检")
        if materials.get(db, project, doc["id"])["sha"] != doc["sha"]:
            raise ValueError("材料已变化，请重新预检")
        if receipt:
            collection.pending(db, project, collection.get(db, project, receipt_id))
            if unchanged:
                collection.finish(
                    db,
                    project,
                    receipt_id,
                    previous,
                    parent["version"],
                    actor,
                    config,
                    info,
                    coverage,
                    note,
                    True,
                )
                return dict(id=previous, version=parent["version"], duplicate=True)
        db.execute(
            "INSERT INTO customer_versions VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                ident,
                project,
                system,
                system.casefold(),
                next_version,
                previous,
                int(time.time()),
                actor,
                note,
                digest,
                dump(config),
                dump(info),
            ),
        )
        db.execute(
            "INSERT INTO material_uses(material,run,role) VALUES(?,?,?)", (doc["id"], ident, "dictionary")
        )
        db.executemany(
            "INSERT INTO customer_fields VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                (
                    ident,
                    c.address,
                    c.table,
                    c.field,
                    c.type,
                    c.name,
                    c.tableName,
                    c.nullable,
                    c.key,
                    c.domain,
                    c.note,
                    c.line,
                    status,
                    level,
                    reason,
                )
                for c, _, (status, level, reason) in changes(columns, before)
            ),
        )
        if receipt:
            collection.finish(
                db, project, receipt_id, ident, next_version, actor, config, info, coverage, note, False
            )
    return dict(id=ident, version=next_version)


def filters(body, asset):
    where = ["f.asset=?"]
    args = [asset["id"]]
    q = checked(body.get("q", ""), 400).lower()
    table = checked(body.get("table", ""), 192)
    address = checked(body.get("address", ""), 400)
    view = checked(body.get("view", "current"), 20)
    if table:
        where.append("f.table_name=? COLLATE NOCASE")
        args.append(table)
    if address:
        where.append("f.address=?")
        args.append(address.casefold())
    if q:
        where.append(
            "instr(lower(f.address||' '||f.name||' '||f.table_label||' '||f.note||' '||f.datatype),?)>0"
        )
        args.append(q)
    if view == "current":
        where.append("f.status!='移除'")
    elif view == "changed":
        where.append("f.status!='未变'")
    elif view == "risk":
        where.append("f.level='高'")
    elif view in ("新增", "移除", "变更", "未变"):
        where.append("f.status=?")
        args.append(view)
    elif view != "all":
        raise ValueError("不支持的字段筛选")
    return " AND ".join(where), args


def page_args(body):
    n = body.get("page", 1)
    if type(n) is not int or not 1 <= n <= 100000:
        raise ValueError("页码无效")
    return n, 40


def lookup(db, asset, body):
    where, args = filters(body, asset)
    page, size = page_args(body)
    base = " FROM customer_fields f WHERE " + where
    total = db.execute("SELECT count(*)" + base, args).fetchone()[0]
    rows = db.execute(
        """SELECT f.*,t.ticket,json_extract(c.content,'$.status') ticketStatus
        FROM customer_fields f LEFT JOIN customer_cases t ON f.asset=t.asset AND f.address=t.address
        LEFT JOIN cases c ON c.id=t.ticket WHERE """
        + where
        + """ ORDER BY
        CASE f.level WHEN '高' THEN 0 WHEN '关注' THEN 1 WHEN '常规' THEN 2 ELSE 3 END,
        f.address LIMIT ? OFFSET ?""",
        [*args, size, (page - 1) * size],
    ).fetchall()
    before = {}
    if rows and asset["parent"]:
        keys = [r["address"] for r in rows]
        before = {
            r["address"]: snapshot.from_row(r).public()
            for r in db.execute(
                "SELECT * FROM customer_fields WHERE asset=? AND status!='移除' AND address IN ("
                + ",".join(["?"] * len(keys))
                + ")",
                [asset["parent"], *keys],
            )
        }
    fields = [
        snapshot.from_row(r).public()
        | {k: r[k] for k in ("address", "status", "level", "reason", "ticket", "ticketStatus")}
        | dict(previous=before.get(r["address"]))
        for r in rows
    ]
    return dict(page=page, size=size, items=fields, total=total)


def detail(db, asset):
    tables = db.execute(
        """SELECT table_name AS "table",max(table_label) name,count(*) fields,sum(level='高') high,
              sum(status='移除') removed FROM customer_fields WHERE asset=? GROUP BY lower(table_name) ORDER BY lower(table_name) LIMIT 3000""",
        (asset["id"],),
    )
    history = db.execute(
        """SELECT book,created,actor,summary FROM customer_adoptions WHERE asset=? ORDER BY book DESC""",
        (asset["id"],),
    )
    return dict(
        asset=public(asset, True),
        tables=[dict(t) for t in tables],
        latest=current(db, asset["project"], asset),
        history=[dict(row) | dict(summary=json.loads(row["summary"])) for row in history],
    )


def register_issue(db, project, asset, body):
    addr = checked(body.get("address"), 400).casefold()
    key = asset["id"]
    exists = db.execute(
        "SELECT ticket FROM customer_cases WHERE asset=? AND address=?", (key, addr)
    ).fetchone()
    if exists:
        return dict(id=exists[0], existing=True)
    row = db.execute("SELECT * FROM customer_fields WHERE asset=? AND address=?", (key, addr)).fetchone()
    if not row:
        raise ValueError("未找到此版本的字段")
    owner = required(body.get("owner"), 40, "请指定责任人")
    actor = required(body.get("actor"), 40, "请填写经办人")
    description = required(body.get("description"), 600, "请说明具体影响或需要核实的内容")
    ticket = uuid4().hex
    origin = "上版" if row["status"] == "移除" else "本版"
    issue = dict(
        title=(asset["system"] + " · " + row["field"] + " · " + description)[:140],
        actor=actor,
        task="",
        owner=owner,
        status="待处理",
        due="",
        note="",
        retest="",
        history=[],
        category="实施问题",
        priority="高" if row["level"] == "高" else "中",
        evidence=f"客户元数据 · {asset['system']} V{asset['version']} · {row['table_name']}.{row['field']}\n{origin}源行 {row['line']} · {row['status']} · {row['reason']}\n{description}",
    )
    operations.write_ticket(db, ticket, issue, int(time.time()), True, project)
    db.execute("INSERT INTO customer_cases VALUES(?,?,?)", (key, addr, ticket))
    return dict(id=ticket, existing=False)


def handle(service, body):
    project = checked(body.get("project"), 50)
    op = checked(body.get("op"), 20)
    with service.db() as db:
        if op in ("issue", "adopt", "collectCreate", "collectCancel", "collectIssue"):
            db.execute("BEGIN IMMEDIATE")
        else:
            db.execute("BEGIN")
        operations._require_project(db, project)
        if op.startswith("collect"):
            from . import collection

            return collection.handle(db, project, body, op)
        if op == "versions":
            return versions(db, project)
        if op in ("detail", "fields", "impact", "proposal", "adopt", "issue", "export"):
            item = version(db, project, body.get("id"))
            if op == "detail":
                return detail(db, item)
            if op == "fields":
                return lookup(db, item, body)
            if op == "issue":
                return register_issue(db, project, item, body)
            from . import meta_lineage

            return meta_lineage.handle(db, item, body, op)
    if op in ("preview", "save"):
        return inspect(service, project, body, op == "save")
    raise ValueError("未知元数据操作")


def report_rows(service, project):
    """Only system-level figures belong in routine project status documents."""
    with service.db() as db:
        return [
            dict(system=r["system"], created=r["created"], version=r["version"])
            | {
                k: v
                for k, v in json.loads(r["summary"]).items()
                if k in {"fields", "tables", "added", "modified", "removed", "high"}
            }
            for r in db.execute(
                "SELECT system,created,version,summary FROM customer_versions WHERE project=? ORDER BY created DESC,rowid DESC",
                (project,),
            )
        ]
