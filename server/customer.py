"""Immutable customer definitions, per-system version checks and stable references to source materials."""

from __future__ import annotations

import hashlib
import json
import time
from uuid import uuid4
from collections import Counter
from contextlib import nullcontext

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


def prepare(service, project, body, cache=None, partition=None):
    system = required(body.get("system"), 64, "请填写源系统名称")
    note = checked(body.get("note", ""), 240)
    source = body.get("source")
    receipt = None
    receipt_id = checked(body.get("collect", ""), 40)
    spec = None
    merge_files = None
    remaining = 0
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
            if spec.get("parts", 1) > 1:
                merge_files = collection.merge_sources(db, project, spec, receipt_id, source)
                if merge_files is None:
                    remaining = sum(
                        1
                        for item in collection.batch_rows(db, project, spec)
                        if item["id"] != receipt_id and item["state"] != "已回收"
                    )
        doc = materials.get(db, project, source.get("id"))
        parent = latest(db, project, system)
        if parent:
            system = parent["system"]
        previous = parent["id"] if parent else ""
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
    if partition is not None:
        config["split"] = True
    pending_merge = bool(receipt and spec and spec.get("parts", 1) > 1 and merge_files is None)
    if pending_merge:
        with materials.table(service, project, doc, config["source"], cache=cache) as (headers, records):
            receipt.bind(config, headers)
            parsed = list(receipt.rows(headers, records, before))
        columns, info = snapshot.parse(list(collection_return.ROLES), parsed, config)
        coverage = None
    elif merge_files:
        from . import collection_return

        merged = []
        expected = []
        line = 1
        inherited = 0
        notes = 0
        parts_meta = []
        with service.db() as db:
            loaded = [
                (part, selection, materials.get(db, project, selection.get("id")))
                for part, selection in merge_files
            ]
        for part, selection, part_doc in loaded:
            part_spec = json.loads(part["spec"])
            part_receipt = collection_return.Receipt(part, part_spec)
            part_config = dict(
                config, source=materials.select(part_doc, selection), sha=part_doc["sha"], name=part_doc["name"]
            )
            with materials.table(service, project, part_doc, part_config["source"], cache=cache) as (
                headers,
                records,
            ):
                part_receipt.bind(part_config, headers)
                for _, values in part_receipt.rows(headers, records, before):
                    merged.append((line, values))
                    line += 1
            expected.extend(json.loads(part["scope"]))
            inherited += part_receipt.inherited
            notes += part_receipt.notes
            parts_meta.append((part, part_receipt, part_config))
        config.update(
            collect=receipt.key,
            querySha=spec["sha"],
            fixed="",
            fillDown=False,
            columns={k: k for k in collection_return.ROLES},
        )
        columns, info = snapshot.parse(list(collection_return.ROLES), merged, config)
        receipt.expected = expected
        receipt.inherited = inherited
        receipt.notes = notes
        coverage = receipt.coverage(columns)
        config["collectParts"] = [part["id"] for part, _, _ in parts_meta]
        config["collectMeta"] = {
            part["id"]: dict(
                source=part_config["source"],
                sha=part_config["sha"],
                name=part_config["name"],
                coverage=part_receipt.coverage(columns),
            )
            for part, part_receipt, part_config in parts_meta
        }
    else:
        stream = (
            nullcontext(partition)
            if partition is not None
            else materials.table(service, project, doc, config["source"], cache=cache)
        )
        with stream as (headers, records):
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
    compared = before
    if pending_merge and spec:
        allowed = {name.casefold() for name in spec["tables"]}
        compared = {key: value for key, value in before.items() if value.table.casefold() in allowed}
    stats = Counter()
    samples = []
    for c, old, (status, level, reason) in changes(columns, compared):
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
    preview = dict(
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
        pendingMerge=pending_merge,
        remaining=remaining,
    )

    def persist(db):
        actor = required(body.get("actor"), 40, "请填写登记人")
        ident = uuid4().hex
        last = latest(db, project, system)
        if previous != (last["id"] if last else ""):
            raise ValueError("字典基线已变化，请重新预检")
        if materials.get(db, project, doc["id"])["sha"] != doc["sha"]:
            raise ValueError("材料已变化，请重新预检")
        if unchanged and not receipt:
            return dict(id=previous, version=parent["version"], duplicate=True)
        if receipt:
            collection.pending(db, project, collection.get(db, project, receipt_id))
            if pending_merge:
                if collection.merge_sources(db, project, spec, receipt_id, config["source"]) is not None:
                    raise ValueError("同批采集单已齐，请重新预检后合并验收")
                return collection.stage(db, project, receipt_id, actor, config, note)
            if config.get("collectParts"):
                for ticket in config["collectParts"]:
                    row = collection.get(db, project, ticket)
                    if ticket == receipt_id:
                        continue
                    if row["state"] != "已回收":
                        raise ValueError("同批采集单状态已变化，请重新预检")
            if unchanged:
                targets = config.get("collectParts") or [receipt_id]
                for ticket in targets:
                    meta = (config.get("collectMeta") or {}).get(ticket)
                    ticket_config = (
                        dict(config, **{k: meta[k] for k in ("source", "sha", "name")}) if meta else config
                    )
                    collection.finish(
                        db,
                        project,
                        ticket,
                        previous,
                        parent["version"],
                        actor,
                        ticket_config,
                        info,
                        meta["coverage"] if meta else coverage,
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
            targets = config.get("collectParts") or [receipt_id]
            for ticket in targets:
                meta = (config.get("collectMeta") or {}).get(ticket)
                ticket_config = (
                    dict(config, **{k: meta[k] for k in ("source", "sha", "name")}) if meta else config
                )
                collection.finish(
                    db,
                    project,
                    ticket,
                    ident,
                    next_version,
                    actor,
                    ticket_config,
                    info,
                    meta["coverage"] if meta else coverage,
                    note,
                    False,
                )
        return dict(id=ident, version=next_version)

    return preview, persist


def verify(preview, body, *, many=False):
    if not many:
        if body.get("parent") != preview["parent"]:
            raise ValueError("字典基线已变化，请重新预检")
        if body.get("confirmed") is not True or body.get("token") != preview["token"]:
            raise ValueError("请重新核对字典预检并确认数据授权")
        if preview["duplicate"] and not body.get("collect"):
            raise ValueError("与当前版本定义一致，无需重复归档")
    if preview["coverage"] and preview["coverage"]["missing"] and body.get("acceptMissing") is not True:
        raise ValueError("请确认缺少的工作簿引用列并登记后续核查")
    if preview["errors"]:
        raise ValueError("请先修复冲突和不完整的定义")
    if preview.get("pendingMerge"):
        return
    if preview["summary"]["removed"] and body.get("acceptRemoved") is not True:
        raise ValueError("本次为全量替换，请确认遗漏或移除的字段")


def inspect(service, project, body, save=False):
    preview, persist = prepare(service, project, body)
    if not save:
        return preview
    verify(preview, body)
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        return persist(db)


def systems(service, project, params, cache):
    if params.get("split") is not True:
        yield required(params.get("system"), 64, "请填写各份字典对应的源系统名称"), None
        return
    with service.db() as db:
        doc = materials.get(db, project, params["source"].get("id"))
    by_system = {}
    used = 0
    if params.get("fillDown"):
        raise ValueError("拆分系统时每行需提供表名，请关闭沿用表名")
    with materials.table(service, project, doc, params["source"], cache=cache) as (head, lines):
        pos = snapshot.resolve(head, params.get("columns"))
        if "system" not in pos:
            raise ValueError("拆分时需选择源系统列")
        columns = [head[i] for i in pos.values()]
        for n, (line, record) in enumerate(lines, 1):
            system = required(record[pos["system"]], 64, f"第 {line} 行缺少源系统，请逐行填全")
            block = by_system.setdefault(system.casefold(), (system, []))
            row = [record[i] for i in pos.values()]
            used += sum(map(len, row))
            if len(by_system) > 24 or n > 200_000 or used > 24_000_000:
                raise ValueError("单表拆分上限为 24 个系统、20 万行、2400 万个有效字符")
            block[1].append((line, row))
        if not by_system:
            raise ValueError("源系统列没有有效定义")
    for system, rows in by_system.values():
        yield system, (columns, rows)


def batch(service, project, body, save):
    """Verify all definitions before locking. Recheck every parent and commit a single transaction."""
    requests = body.get("items")
    if (
        not isinstance(requests, list)
        or not 1 <= len(requests) <= 24
        or not all(isinstance(i, dict) for i in requests)
    ):
        raise ValueError("每次可预检 1 至 24 份独立系统字典")
    seen = set()
    sources = set()
    cache = {}
    writes = []
    views = []
    rowcount = 0
    for i, item in enumerate(requests, 1):
        if item.get("collect"):
            raise ValueError("采集单回收应逐单核实，不能混入批量登记")
        selection = item.get("source")
        if not isinstance(selection, dict):
            raise ValueError("请选择字典材料")
        key = checked(selection.get("id", ""), 40), checked(selection.get("sheet", ""), 64)
        if key in sources:
            raise ValueError("同一来源工作表不能绑定多个系统")
        sources.add(key)
        for system, partition in systems(service, project, item, cache):
            if system.casefold() in seen:
                raise ValueError("同一系统仅能提交一份全量字典，请先合并 " + system)
            seen.add(system.casefold())
            if len(seen) > 24:
                raise ValueError("单次最多处理 24 个系统的字典")
            params = item | dict(
                system=system, actor=body.get("actor"), note=body.get("note", ""), collect=""
            )
            try:
                if partition is not None:
                    view, write = prepare(service, project, params, cache, partition)
                    view["split"] = True
                    params["acceptRemoved"] = False
                else:
                    view, write = prepare(service, project, params, cache)
                view["item"] = i
                accepted = body.get("acceptRemovedFor", [])
                if isinstance(accepted, list) and view["system"] in accepted:
                    params["acceptRemoved"] = True
                if save:
                    verify(view, params, many=True)
            except ValueError as e:
                raise ValueError(f"第 {i} 份 · {system}　{e}") from None
            rowcount += view["summary"]["fields"] + view["summary"]["removed"]
            if rowcount > 200_000:
                raise ValueError("单批含本次移除项最多 20 万个字段，请按系统拆分")
            views.append(view)
            if save:
                writes.append(write)
    token = hashlib.sha256(
        dump(["multi-dictionary-v1", project, [v["token"] for v in views]]).encode()
    ).hexdigest()
    summary = {
        k: sum(v["summary"][k] for v in views)
        for k in ("tables", "fields", "added", "modified", "removed", "high", "invalid", "warnCount")
    }
    summary["changed"] = sum(not v["duplicate"] for v in views)
    if not save:
        return dict(items=views, summary=summary, token=token)
    if body.get("confirmed") is not True or token != body.get("token"):
        raise ValueError("字典、顺序或基线已变化，请重新预检并确认授权")
    if not summary["changed"]:
        raise ValueError("所有字典均未变化，无需重复归档")
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        operations._require_project(db, project)
        results = [dict(system=v["system"], **write(db)) for write, v in zip(writes, views, strict=True)]
    return dict(items=results, summary=summary, token=token)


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
    if op in ("batchPreview", "batchSave"):
        return batch(service, project, body, op == "batchSave")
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
