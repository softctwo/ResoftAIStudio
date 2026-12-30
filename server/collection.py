"""Project-local hand-offs to a DBA. Publish a pinned scope and close it with a verified snapshot."""

from __future__ import annotations

import hashlib
import json
import time
from uuid import uuid4

from . import collection_sql as sql, etl_design, meta_lineage, operations
from .etl_runtime import dump
from .reconciliation import required
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS customer_collections(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id), system TEXT NOT NULL,
 created INTEGER NOT NULL,actor TEXT NOT NULL,state TEXT NOT NULL,
 spec TEXT NOT NULL,query TEXT NOT NULL,scope TEXT NOT NULL,reply TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS customer_collection_lookup ON customer_collections(project,created DESC);
CREATE TABLE IF NOT EXISTS collection_cases(
 source TEXT PRIMARY KEY REFERENCES customer_collections(id),ticket TEXT NOT NULL REFERENCES cases(id)
);
"""


def get(db, project, key):
    row = db.execute(
        "SELECT * FROM customer_collections WHERE project=? AND id=?", (project, checked(key, 40))
    ).fetchone()
    if not row:
        raise ValueError("本项目没有该采集任务")
    return row


def sources(db, project, system, version):
    from . import customer

    last = customer.latest(db, project, system)
    old = []
    if last:
        system = last["system"]
        old = [
            r[0]
            for r in db.execute(
                "SELECT min(table_name) FROM customer_fields WHERE asset=? AND status!='移除' GROUP BY lower(table_name) ORDER BY 1",
                (last["id"],),
            )
        ]
    book_id, data = meta_lineage.load(db, project, version)
    book = etl_design.Workbook(data, book_id, "2000-01-01")
    required_fields = {}
    uncertain = set()
    for ref in meta_lineage.references(book, system):
        if ref["uncertain"] or not sql.IDENTIFIER.fullmatch(ref["field"]):
            uncertain.add(ref["address"])
        else:
            required_fields.setdefault(ref["address"], [ref["table"], ref["field"]])
    return (
        dict(
            system=system,
            base=last["id"] if last else "",
            version=last["version"] if last else 0,
            book=book_id,
            baseline=old,
            uncertain=len(uncertain),
            suggested=sorted(
                {r[0].casefold(): r[0] for r in required_fields.values()}.values(), key=str.casefold
            ),
        ),
        list(required_fields.values()),
    )


def suggest(db, project, body):
    system = required(body.get("system"), 64, "请先填写源系统")
    info, fields = sources(db, project, system, body.get("book"))
    eligible = {n.casefold(): n for n in info["suggested"] + info["baseline"]}
    return dict(**info, fields=len(fields), tables=list(eligible.values()))


def sha(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


def part_id(batch, part):
    if part == 1:
        return batch
    return "RP" + hashlib.sha256(f"{batch}:{part}".encode()).hexdigest()[:32]


def chunks(tables):
    return [tables[i : i + sql.PART] for i in range(0, len(tables), sql.PART)]


def insert_ticket(db, project, actor, item, spec, query, expected):
    if db.execute("SELECT 1 FROM customer_collections WHERE id=?", (item["id"],)).fetchone():
        raise ValueError("采集单已登记，请刷新列表")
    db.execute(
        "INSERT INTO customer_collections VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            item["id"],
            project,
            spec["system"],
            item["created"],
            actor,
            item["state"],
            dump(spec),
            query,
            dump(expected),
            "{}",
        ),
    )


def plan(db, project, body, create):
    key = checked(body.get("id"), 40) if create else "RP" + uuid4().hex
    system = required(body.get("system"), 64, "请填写源系统名称")
    schema = required(body.get("schema"), 128, "请填写模式或库名")
    dialect = checked(body.get("dialect"), 16)
    tables = body.get("tables")
    comments = body.get("comments") is True
    sql.names(dialect, schema, tables, limit=sql.MAX_SCOPE)
    info, refs = sources(db, project, system, body.get("book"))
    chosen = {v.casefold() for v in tables}
    lost = [t for t in info["baseline"] if t.casefold() not in chosen]
    if lost:
        raise ValueError(
            "必须覆盖上版全部表。仍缺 "
            + str(len(lost))
            + " 张，例如 "
            + "、".join(lost[:3])
            + "。局部采集请另用独立业务域。"
        )
    expected = [r for r in refs if r[0].casefold() in chosen]
    excluded = [t for t in info["suggested"] if t.casefold() not in chosen]
    actor = required(body.get("actor"), 40, "请填写经办人")
    created = int(time.time())
    groups = chunks(tables)
    parts = []
    for index, group in enumerate(groups, 1):
        ticket = part_id(key, index)
        query = sql.generate(ticket, dialect, schema, group, comments)
        chosen_group = {v.casefold() for v in group}
        scoped = [r for r in expected if r[0].casefold() in chosen_group]
        spec = {k: info[k] for k in ("system", "base", "version", "book", "uncertain")}
        spec.update(
            schema=schema,
            dialect=dialect,
            comments=comments,
            tables=group,
            expected=len(scoped),
            outside=len(refs) - len(expected),
            excluded=excluded[:12],
            sha=sha(query),
            batch=key,
            part=index,
            parts=len(groups),
            scope=tables,
        )
        parts.append(
            dict(
                id=ticket,
                **spec,
                query=query,
                actor=actor,
                state="待回收",
                reply=None,
                created=created,
                expected_rows=scoped,
            )
        )
    digest = sha(
        dump(
            [
                project,
                [{k: p[k] for k in p if k not in ("expected_rows", "created")} for p in parts],
                expected,
            ]
        )
    )
    item = dict(parts[0])
    item.pop("expected_rows")
    item["token"] = digest
    item["tickets"] = [
        dict(id=p["id"], part=p["part"], tables=p["tables"], query=p["query"], sha=p["sha"]) for p in parts
    ]
    if create:
        if body.get("token") != digest or body.get("confirmed") is not True:
            raise ValueError("范围或版本已变化，请重新预览并确认授权")
        for part in parts:
            spec = {
                k: part[k]
                for k in part
                if k not in ("id", "query", "actor", "state", "reply", "created", "expected_rows")
            }
            insert_ticket(db, project, actor, part, spec, part["query"], part["expected_rows"])
    return item


def batch_rows(db, project, spec):
    if spec.get("parts", 1) <= 1:
        return []
    rows = []
    for row in db.execute(
        "SELECT * FROM customer_collections WHERE project=? ORDER BY created, rowid", (project,)
    ):
        item = json.loads(row["spec"])
        if item.get("batch") == spec.get("batch"):
            rows.append(row)
    rows.sort(key=lambda row: json.loads(row["spec"]).get("part", 1))
    return rows


def pending(db, project, row):
    if row["state"] != "待回收":
        raise ValueError("该任务已关闭，不能重复验收")
    from . import customer

    spec = json.loads(row["spec"])
    last = customer.latest(db, project, row["system"])
    if spec["base"] != (last["id"] if last else ""):
        raise ValueError("采集基线已变化，请按最新字典重新开单")
    return spec


def describe(db, row):
    spec = json.loads(row["spec"])
    reply = json.loads(row["reply"])
    case = db.execute(
        "SELECT c.id,c.content FROM collection_cases k JOIN cases c ON c.id=k.ticket WHERE k.source=? AND c.project=?",
        (row["id"], row["project"]),
    ).fetchone()
    return (
        {k: row[k] for k in ("id", "actor", "state", "created", "query")}
        | spec
        | dict(
            reply=reply or None,
            issue=dict(id=case["id"], status=json.loads(case["content"])["status"]) if case else None,
        )
    )


def listing(db, project):
    from . import customer

    catalog = customer.versions(db, project)
    systems = {item["system"] for item in catalog["items"]}
    book_id, data = meta_lineage.load(db, project)
    if book_id:
        book = etl_design.Workbook(data, book_id, "2000-01-01")
        systems.update(v[2] for rows in book.links.values() for _, v in rows if v[2])
        systems.update(v[0] for v in book.sources.values() if v[0])
    results = []
    for row in db.execute(
        "SELECT id,created,actor,system,state,spec FROM customer_collections WHERE project=? ORDER BY created DESC,rowid DESC",
        (project,),
    ):
        spec = json.loads(row["spec"])
        results.append(
            {k: row[k] for k in ("id", "created", "actor", "system", "state")}
            | dict(
                dialect=spec["dialect"],
                schema=spec["schema"],
                count=len(spec["tables"]),
                batch=spec.get("batch", row["id"]),
                part=spec.get("part", 1),
                parts=spec.get("parts", 1),
            )
        )
    return dict(items=results, systems=sorted(systems), books=catalog["books"])


def finish(db, project, key, asset, version, actor, config, summary, coverage, note, duplicate):
    row = get(db, project, key)
    if row["state"] not in ("待回收", "已回收"):
        raise ValueError("该采集任务已关闭，请刷新列表")
    reply = dict(
        asset=asset,
        version=version,
        actor=actor,
        at=int(time.time()),
        name=config["name"],
        sha=config["sha"],
        source=config["source"],
        note=note,
        duplicate=duplicate,
        summary=summary,
        **coverage,
    )
    db.execute("UPDATE customer_collections SET state='已验收',reply=? WHERE id=?", (dump(reply), key))
    if duplicate:
        db.execute(
            "INSERT OR IGNORE INTO material_uses VALUES(?,?,?)", (config["source"]["id"], key, "collection")
        )


def stage(db, project, key, actor, config, note):
    row = get(db, project, key)
    pending(db, project, row)
    reply = dict(
        staged=True,
        actor=actor,
        at=int(time.time()),
        name=config["name"],
        sha=config["sha"],
        source=config["source"],
        note=note,
    )
    db.execute("UPDATE customer_collections SET state='已回收',reply=? WHERE id=?", (dump(reply), key))
    db.execute("INSERT INTO material_uses VALUES(?,?,?)", (config["source"]["id"], key, "collection"))
    spec = json.loads(row["spec"])
    waiting = [
        item["id"]
        for item in batch_rows(db, project, spec)
        if item["id"] != key and item["state"] != "已回收"
    ]
    return dict(id=key, staged=True, remaining=len(waiting), batch=spec.get("batch", key))


def merge_sources(db, project, spec, current_id, current_source):
    files = []
    for row in batch_rows(db, project, spec):
        if row["id"] == current_id:
            files.append((row, current_source))
            continue
        if row["state"] != "已回收":
            return None
        reply = json.loads(row["reply"])
        files.append((row, reply["source"]))
    return files


def issue(db, project, row, body):
    reply = json.loads(row["reply"])
    if not reply.get("missing"):
        raise ValueError("没有待核实的工作簿缺口")
    existing = db.execute("SELECT ticket FROM collection_cases WHERE source=?", (row["id"],)).fetchone()
    if existing:
        return dict(id=existing[0], existing=True)
    owner = required(body.get("owner"), 40, "请指定责任人")
    actor = required(body.get("actor"), 40, "请填写经办人")
    ticket = uuid4().hex
    spec = json.loads(row["spec"])
    columns = "、".join(".".join(x) for x in reply["examples"])[:650]
    evidence = f"采集单 {row['id']} · {row['system']} V{reply['version']} · 工作簿 V{spec['book']}\n本次范围内缺少 {reply['missing']} 个已引用字段。样例 {columns}\n核实对象权限、别名、字典和取数场景后，再决定是否调整映射。"
    operations.write_ticket(
        db,
        ticket,
        dict(
            title=(row["system"] + " · 回传字典未覆盖取数字段")[:140],
            actor=actor,
            task="",
            owner=owner,
            status="待处理",
            due="",
            note="",
            retest="",
            history=[],
            category="实施问题",
            priority="高",
            evidence=evidence,
        ),
        int(time.time()),
        True,
        project,
    )
    db.execute("INSERT INTO collection_cases VALUES(?,?)", (row["id"], ticket))
    return dict(id=ticket, existing=False)


def handle(db, project, body, op):
    if op == "collectList":
        return listing(db, project)
    if op == "collectSuggest":
        return suggest(db, project, body)
    if op in ("collectPlan", "collectCreate"):
        return plan(db, project, body, op == "collectCreate")
    row = get(db, project, body.get("id"))
    if op == "collectDetail":
        return describe(db, row)
    if op in ("collectPackage", "collectReport"):
        if body.get("confirmed") is not True:
            raise ValueError("请确认本项目授权范围")
        if op == "collectReport":
            from .collection_review import report

            return report(db, row)
        if row["state"] == "已取消":
            raise ValueError("已取消的任务不可再次导出采集包")
        from .collection_package import package

        return package(row)
    if op == "collectCancel":
        spec = json.loads(row["spec"])
        group = batch_rows(db, project, spec) or [row]
        if any(item["state"] not in ("待回收", "已回收") for item in group):
            raise ValueError("该任务已关闭")
        log = dict(
            at=int(time.time()),
            actor=required(body.get("actor"), 40),
            note=required(body.get("reason"), 240, "请说明取消原因"),
        )
        for item in group:
            db.execute(
                "UPDATE customer_collections SET state='已取消',reply=? WHERE id=?", (dump(log), item["id"])
            )
        return describe(db, get(db, project, row["id"]))
    if op == "collectIssue":
        return issue(db, project, row, body)
    raise ValueError("未知采集操作")
