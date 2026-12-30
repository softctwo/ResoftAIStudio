"""Project-scoped test issue intake and controlled updates. Source evidence stays private."""

from __future__ import annotations

from collections import Counter
import hashlib
import json
import time
import unicodedata
from uuid import uuid4

from . import issue_closure, issue_source as schema, materials, operations
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS issue_imports(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id),
 tracker TEXT NOT NULL, label TEXT NOT NULL, material TEXT NOT NULL REFERENCES materials(id),
 spec TEXT NOT NULL, created INTEGER NOT NULL, actor TEXT NOT NULL, stats TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS imports_project ON issue_imports(project,tracker,created);
CREATE TABLE IF NOT EXISTS issue_keys(
 project TEXT NOT NULL REFERENCES projects(id), tracker TEXT NOT NULL, external TEXT NOT NULL,
 ticket TEXT UNIQUE NOT NULL REFERENCES cases(id), base TEXT NOT NULL, last_import TEXT NOT NULL REFERENCES issue_imports(id),
 PRIMARY KEY(project,tracker,external)
);
CREATE TABLE IF NOT EXISTS issue_snapshots(
 run TEXT NOT NULL REFERENCES issue_imports(id), line INTEGER NOT NULL,
 ticket TEXT NOT NULL REFERENCES cases(id), version INTEGER NOT NULL,
 payload TEXT NOT NULL, supplied TEXT NOT NULL, digest TEXT NOT NULL, action TEXT NOT NULL,
 PRIMARY KEY(run,line),UNIQUE(run,ticket)
);
CREATE INDEX IF NOT EXISTS snapshots_ticket ON issue_snapshots(ticket,digest);
"""


def dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def hashed(value):
    return hashlib.sha256(dump(value).encode()).hexdigest()


def actor(body):
    name = checked(body.get("actor", ""), 40)
    if body.get("confirmed") is not True or not name:
        raise ValueError("请填写经办人并确认本次变更")
    return name


def read(service, project, body, guess=False):
    source = body.get("source")
    if not isinstance(source, dict):
        raise ValueError("请指定台账文件和工作表")
    with service.db() as db:
        doc = materials.get(db, project, source.get("id"))
    spec = materials.select(doc, source)
    with materials.table(service, project, doc, spec) as (headers, records):
        if guess:
            return dict(fields=schema.fields(headers), options=schema.OPTIONS)
        bind = schema.bind(headers, body.get("bind"))
        codes = {}
        rules = schema.mappings(body.get("rules", []))
        rows = list(schema.rows(headers, records, bind, rules, codes))
    return spec, bind, doc, rows, list(codes.values())


def _classify(db, project, tracker, line, values, errors):
    external = values.get("external", "")
    row = dict(
        line=line,
        external=external,
        title=values.get("title", ""),
        category=values.get("category", ""),
        owner=values.get("owner", ""),
        status=values.get("status", ""),
        errors=errors,
        changes=[],
        risks=[],
    )
    if errors:
        return row | dict(action="错误"), None
    current = db.execute(
        """SELECT k.base,k.last_import,c.* FROM issue_keys k JOIN cases c
             ON k.project=c.project AND k.ticket=c.id WHERE k.project=? AND k.tracker=? AND k.external=?""",
        (project, tracker, external),
    ).fetchone()
    if not current:
        base = schema.DEFAULT | values
        return row | dict(action="新增", owner=base["owner"], status=base["status"]), (base, None)
    previous = json.loads(current["base"])
    incoming = previous | values
    local = json.loads(current["content"])
    row.update(ticket=current["id"], version=current["version"], source=current["last_import"])
    delta = {k: v for k, v in values.items() if v != previous.get(k, "")}
    # An unchanged external value cannot undo a local update. Unbound or blank cells express no opinion.
    if not delta:
        return row | dict(action="不变", status=local["status"], owner=local["owner"]), None
    if db.execute(
        "SELECT 1 FROM issue_snapshots WHERE ticket=? AND digest=?", (current["id"], hashed(incoming))
    ).fetchone():
        row["risks"].append("与历史版本相同，可能是旧文件")
    for k, value in delta.items():
        before = previous.get(k, "")
        here = local.get(k, before)
        if k == "evidence":
            row["risks"].append("外部证据变化，仅归档新版证据")
        elif k == "title" and value != here:
            row["risks"].append("标题变化，请核对编号是否复用")
        elif k in schema.MUTABLE and here not in (before, value):
            row["risks"].append(schema.FIELDS[k][0] + "双方均已修改")
        row["changes"].append(dict(field=schema.FIELDS[k][0], before=before, local=here, after=value))
    updates = {k: v for k, v in delta.items() if k in schema.MUTABLE}
    if "status" in updates and updates["status"] != local["status"]:
        if "已关闭" in (local["status"], updates["status"]):
            row["risks"].append("将关闭或重开问题")
        if local["retest"]:
            row["risks"].append("进度变化，原复测链接将保留在历史中")
            updates["retest"] = ""
        if updates["status"] == "已关闭":
            # Closure evidence must come from this file and be shown even if unchanged from the last import.
            updates["note"] = values["note"]
            row["risks"].append("关闭须绑定复测轮次或例外理由，否则保持待复核")
            if "note" not in delta:
                row["changes"].append(
                    dict(
                        field="关闭说明",
                        before=previous.get("note", ""),
                        local=local["note"],
                        after=values["note"],
                    )
                )
    elif "note" in updates and local["status"] == "已关闭":
        row["risks"].append("将更新已关闭问题的说明")
    merged = local | updates
    return row | dict(
        action="待核对" if row["risks"] else "更新", owner=merged["owner"], status=merged["status"]
    ), (incoming, merged)


def _ticket_content(db, ticket):
    row = db.execute("SELECT content FROM cases WHERE id=?", (ticket,)).fetchone()
    return json.loads(row[0]) if row else None


def _has_close_evidence(body):
    return bool(str(body.get("retestRound", "")).strip() or str(body.get("exception", "")).strip())


def _retry_close(db, row, provided, body):
    if row.get("action") != "不变" or not row.get("ticket") or not _has_close_evidence(body):
        return False
    before = _ticket_content(db, row["ticket"])
    return bool(before and before.get("status") == issue_closure.REVIEW and provided.get("status") == "已关闭")


def _close_imported(db, project, merged, first, ticket, provided, person, name, body):
    source_closed = provided.get("status") == "已关闭" or merged.get("status") == "已关闭"
    if not source_closed:
        return merged
    before = None if first or not ticket else _ticket_content(db, ticket)
    if before and issue_closure.settled(before) and provided.get("status") == "已关闭":
        kept = dict(merged)
        kept["status"] = "已关闭"
        kept["closure"] = before["closure"]
        return kept
    attempt = dict(merged)
    attempt["status"] = "已关闭"
    return issue_closure.import_close(
        db,
        project,
        attempt,
        person,
        name,
        body.get("retestRound", ""),
        body.get("exception", ""),
    )


def synchronize(service, project, body, submit, person=None):
    label = checked(body.get("tracker", ""), 64)
    if not label or any(c in label for c in "\t\r\n"):
        raise ValueError("请填写稳定的来源台账名称")
    tracker = unicodedata.normalize("NFKC", label).casefold().strip()
    spec, bind, doc, rows, codes = read(service, project, body)
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE" if submit else "BEGIN")
        # Recheck material ownership inside the same transaction as ticket versions.
        if materials.get(db, project, spec["id"])["sha"] != doc["sha"]:
            raise ValueError("台账文件已变化")
        actions = [_classify(db, project, tracker, *r) for r in rows]
        review = [r for r, _ in actions]
        counts = Counter(r["action"] for r in review)
        config = dict(source=spec, bind=bind, codes=codes)
        digest = hashed(
            [
                project,
                tracker,
                config,
                doc["sha"],
                [
                    (r["line"], r["action"], r.get("ticket"), r.get("version"), r.get("source"))
                    for r in review
                ],
            ]
        )
        if not submit:
            return dict(digest=digest, rows=review, stats=counts, codes=codes)
        name = actor(body)
        if body.get("digest") != digest:
            raise ValueError("文件、列对应或项目问题已变化，请返回上一步重新预检")
        if counts["错误"]:
            raise ValueError("存在错误行，请先修订后整表导入")
        allow = body.get("accept", [])
        if (
            not isinstance(allow, list)
            or not all(type(v) is int for v in allow)
            or len(allow) != len(set(allow))
        ):
            raise ValueError("逐条确认列表无效")
        selected = set(allow)
        if selected - {r["line"] for r in review if r["action"] == "待核对"}:
            raise ValueError("请仅确认存在冲突的原始行")
        retries = [
            r["line"]
            for (r, result), (_, provided, _) in zip(actions, rows, strict=True)
            if result is None and _retry_close(db, r, provided, body)
        ]
        stats = dict(
            added=counts["新增"],
            updated=counts["更新"] + len(selected) + len(retries),
            skipped=counts["待核对"] - len(selected),
            accepted=len(selected),
            unchanged=counts["不变"] - len(retries),
        )
        if not stats["added"] + stats["updated"]:
            raise ValueError("没有待写入的变更，不会重复建单")
        run = uuid4().hex
        now = int(time.time())
        db.execute(
            "INSERT INTO issue_imports VALUES(?,?,?,?,?,?,?,?,?)",
            (run, project, tracker, label, doc["id"], dump(config), now, name, dump(stats)),
        )
        db.execute("INSERT INTO material_uses VALUES(?,?,?)", (doc["id"], run, "问题台账"))
        closed_retries = 0
        for (r, result), (_, provided, _) in zip(actions, rows, strict=True):
            retry = r["line"] in retries
            if (result is None and not retry) or (r["risks"] and r["line"] not in selected):
                continue
            if retry:
                before = _ticket_content(db, r["ticket"])
                base = json.loads(
                    db.execute(
                        "SELECT base FROM issue_keys WHERE project=? AND tracker=? AND external=?",
                        (project, tracker, r["external"]),
                    ).fetchone()[0]
                )
                merged = dict(before)
                first = False
                ticket = r["ticket"]
            else:
                base, merged = result
                first = merged is None
                ticket = uuid4().hex if first else r["ticket"]
                if first:
                    merged = {k: base[k] for k in (*schema.MUTABLE, "evidence")}
                    merged.update(task="", retest="", history=[])
            merged["actor"] = name
            merged = _close_imported(db, project, merged, first, ticket, provided, person, name, body)
            if retry and not issue_closure.settled(merged):
                continue
            if retry:
                closed_retries += 1
            operations.write_ticket(db, ticket, merged, now, first, project)
            db.execute(
                """INSERT INTO issue_keys VALUES(?,?,?,?,?,?) ON CONFLICT(project,tracker,external)
                     DO UPDATE SET base=excluded.base,last_import=excluded.last_import""",
                (project, tracker, r["external"], ticket, dump(base), run),
            )
            db.execute(
                "INSERT INTO issue_snapshots VALUES(?,?,?,?,?,?,?,?)",
                (
                    run,
                    r["line"],
                    ticket,
                    r.get("version", 0) + 1,
                    dump(base),
                    dump(provided),
                    hashed(base),
                    "确认更新" if r["risks"] else ("更新" if retry else r["action"]),
                ),
            )
        if (
            retries
            and closed_retries != len(retries)
            and not counts["新增"]
            and not (counts["更新"] + len(selected))
        ):
            raise ValueError("待复核记录未能按本次复测轮次或例外理由关闭")
        if closed_retries != len(retries):
            stats["updated"] -= len(retries) - closed_retries
            stats["unchanged"] += len(retries) - closed_retries
            db.execute("UPDATE issue_imports SET stats=? WHERE id=?", (dump(stats), run))
        return dict(id=run, **stats)


def bulk(db, project, body):
    name = actor(body)
    refs = body.get("items")
    if not isinstance(refs, list) or not 1 <= len(refs) <= 25:
        raise ValueError("请先选择 1 至 25 条问题")
    change = body.get("change")
    if (
        not isinstance(change, dict)
        or not change
        or set(change) - {"owner", "priority", "category", "due", "note"}
    ):
        raise ValueError("仅可批量分派、调整优先级、分类、期限或补充进展")
    updates = {}
    for k, value in change.items():
        v = schema.normalize(k, checked(value, schema.FIELDS[k][1]))
        if not v:
            raise ValueError("批量设置值不能为空")
        updates[k] = v
    note = updates.pop("note", None)
    now = int(time.time())
    changed = []
    for ref in refs:
        if not isinstance(ref, dict) or type(ref.get("version")) is not int:
            raise ValueError("问题版本无效")
        key = checked(ref.get("id"), 50)
        current = db.execute("SELECT * FROM cases WHERE id=? AND project=?", (key, project)).fetchone()
        if not current or current["version"] != ref["version"]:
            raise ValueError("所选问题已变化，整批未修改。请刷新台账后重新选择")
        data = json.loads(current["content"])
        if data["status"] == "已关闭":
            raise ValueError("已关闭问题需单独处理，整批未修改")
        if note is None and all(data[k] == v for k, v in updates.items()):
            continue
        data.update(updates, actor=name)
        if note:
            data["note"] = note
        operations.write_ticket(db, key, data, now)
        changed.append(key)
    if not changed:
        raise ValueError("已与本次设置一致")
    return dict(ids=changed, count=len(changed))


def history(db, project, body):
    key = checked(body.get("id"), 50)
    rows = db.execute(
        """SELECT i.label,i.spec,i.actor,i.created,m.name,m.sha,s.* FROM issue_snapshots s
          JOIN issue_imports i ON i.id=s.run JOIN materials m ON m.id=i.material AND m.project=i.project
          WHERE i.project=? AND s.ticket=? ORDER BY s.version DESC""",
        (project, key),
    )
    snapshots = [
        dict(
            version=r["version"],
            label=r["label"],
            actor=r["actor"],
            time=r["created"],
            name=r["name"],
            sha=r["sha"],
            line=r["line"],
            action=r["action"],
            values=json.loads(r["payload"]),
            supplied=json.loads(r["supplied"]),
            **json.loads(r["spec"]),
        )
        for r in rows
    ]
    if not snapshots:
        raise ValueError("本项目未找到该外部来源")
    return dict(fields=schema.fields(), snapshots=snapshots)


def handle(service, body, person=None):
    project = checked(body.get("project"), 50)
    op = checked(body.get("op"), 20)
    if op == "match":
        return read(service, project, body, True)
    if op in ("preview", "submit"):
        return synchronize(service, project, body, op == "submit", person)
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE" if op == "bulk" else "BEGIN")
        operations._require_project(db, project)
        if op == "index":
            rows = db.execute(
                """SELECT i.id,i.label,i.created,i.actor,i.stats,i.spec,m.name FROM issue_imports i
                             JOIN materials m ON m.id=i.material AND m.project=i.project
                             WHERE i.project=? ORDER BY i.created DESC,i.rowid DESC LIMIT 80""",
                (project,),
            )
            return dict(
                imports=[
                    dict(r) | dict(stats=json.loads(r["stats"]), spec=json.loads(r["spec"])) for r in rows
                ],
                trackers=[
                    r[0]
                    for r in db.execute(
                        "SELECT label FROM issue_imports WHERE project=? GROUP BY tracker ORDER BY max(created) DESC",
                        (project,),
                    )
                ],
            )
        if op == "history":
            return history(db, project, body)
        if op == "bulk":
            return bulk(db, project, body)
        if op in ("template", "export", "exportInfo"):
            from . import issue_export

            if op == "template":
                return issue_export.template()
            if op == "exportInfo":
                return issue_export.preview(db, project, body)
            return issue_export.export(db, project, body)
    raise ValueError("未知台账操作")
