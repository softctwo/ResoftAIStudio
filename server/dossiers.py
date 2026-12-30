"""Evidence-pinned, independently reviewed project handovers. Customer text is always opt-in."""

from __future__ import annotations

from collections import Counter
import json
import time
from uuid import uuid4
import zlib

from . import dossier_sources as sources, g01_entry, knowledge, operations, dossier_receipt, folio_plan
from .etl_runtime import dump
from .reconciliation import required
from . import scope_store
from .workbench import checked

SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS dossier_records (
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id), number INTEGER NOT NULL,
 created INTEGER NOT NULL, actor TEXT NOT NULL, requester TEXT NOT NULL, stage TEXT NOT NULL,
 scope TEXT NOT NULL, title TEXT NOT NULL, amount INTEGER NOT NULL, sample INTEGER NOT NULL,
 digest TEXT NOT NULL, snapshot BLOB NOT NULL, parent TEXT NOT NULL, UNIQUE(project,number)
);
CREATE INDEX IF NOT EXISTS dossier_project ON dossier_records(project,created);
CREATE TABLE IF NOT EXISTS dossier_events (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, record TEXT NOT NULL REFERENCES dossier_records(id),
 created INTEGER NOT NULL, member TEXT NOT NULL, actor TEXT NOT NULL, state TEXT NOT NULL, note TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS dossier_history ON dossier_events(record,seq);
"""
    + dossier_receipt.SCHEMA
    + folio_plan.SCHEMA
    + scope_store.SCHEMA
)
PROFILES = {
    "联调移交": [["mapping"], ["extract"]],
    "测试交付": [["test", "compliance", "cross", "batch"]],
    "项目验收": [["policy"], ["dictionary"], ["mapping"], ["extract"], ["test", "compliance"], ["batch"]],
    "部署移交": [["release"]],
    "专项交接": [],
}
COLUMNS = "id,project,number,created,actor,stage,scope,title,amount,sample,parent"
SNAPSHOT_VERSION = 1


def _profile(value):
    if not isinstance(value, str) or value not in PROFILES:
        raise ValueError("请选择交接阶段")
    return value


def _person(person):
    return person.id if person else ""


def _actor(body):
    return required(body.get("actor"), 40, "请填写经办人")


def _event(db, ident, person, actor, state, note):
    db.execute(
        "INSERT INTO dossier_events(record,created,member,actor,state,note) VALUES(?,?,?,?,?,?)",
        (ident, int(time.time()), _person(person), actor, state, note),
    )


def _row(db, project, key):
    r = db.execute(
        "SELECT * FROM dossier_records WHERE project=? AND id=?", (project, checked(key, 40))
    ).fetchone()
    if not r:
        raise ValueError("项目中没有该交接记录")
    return r


def _history(db, key):
    return [
        dict(r)
        for r in db.execute(
            "SELECT created,actor,state,note FROM dossier_events WHERE record=? ORDER BY seq", (key,)
        )
    ]


def _state(db, key):
    return db.execute(
        "SELECT state FROM dossier_events WHERE record=? AND state NOT IN ('导出底稿','导出摘要','登记回执') ORDER BY seq DESC LIMIT 1",
        (key,),
    ).fetchone()[0]


def _decode(r):
    obj = json.loads(zlib.decompress(r["snapshot"]))
    if sources.signature(obj) != r["digest"] or obj["project"] != r["project"]:
        raise ValueError("交接清单摘要不符，请恢复备份")
    return obj


def _choose(body):
    selected = body.get("selected")
    if (
        not isinstance(selected, list)
        or not 1 <= len(selected) <= 200
        or any(not isinstance(k, str) or not 1 < len(k) <= 130 for k in selected)
        or len(set(selected)) != len(selected)
    ):
        raise ValueError("请选择 1 至 200 份不重复的成果")
    return sorted(selected)


def _outline(stage, items, counts):
    blocks = []
    warnings = []
    coverage = Counter(i["kind"] for i in items)
    for group in PROFILES[stage]:
        if not any(coverage[k] for k in group):
            blocks.append(
                "尚缺" + "或".join(sources.TYPES[k] for k in group) + "。请回到交接清单勾选对应成果。"
            )
    if stage == "专项交接" and not any(k != "report" for k in coverage):
        blocks.append("专项交接须至少包含一项业务成果。请回到交接清单勾选业务成果。")
    if counts["high"]:
        blocks.append(
            f"项目仍有 {counts['high']} 项高优先级问题。请到「问题台账」复测关闭；"
            "没有合格复测时，由有复核权限的成员填写例外关闭理由。"
        )
    if counts["open"]:
        warnings.append(
            f"项目共有 {counts['open']} 项未关闭，含 {counts['unassigned']} 项待分派。请到「问题台账」分派或关闭。"
        )
    for x in items:
        blocks.extend(x["title"] + " · " + v for v in x["blocks"])
        warnings.extend(x["title"] + " · " + v for v in x["warnings"])
    return dict(blocks=blocks, warnings=warnings)


def _public(data):
    """Allow-list of fields. Never pass through source record names, identifiers, operators or ledger text."""
    counts = Counter(sources.TYPES[x["kind"]] for x in data["items"])
    docs = data.get("folio", {}).get("client", [])
    return dict(
        **({"documents": docs} if docs else {}),
        ref=sources.signature(
            [
                data["project"],
                data["title"],
                data["parent"],
                data["stage"],
                data["outward"],
                data["counts"]["digest"],
                [i["digest"] for i in data["items"]],
                *([docs] if docs else []),
            ]
        )[:20],
        stage=data["stage"],
        sample=data["sample"],
        note=data["outward"],
        coverage=[
            dict(label=label, amount=counts[label]) for label in sources.TYPES.values() if counts.get(label)
        ],
        total=data["counts"]["total"],
        open=data["counts"]["open"],
        high=data["counts"]["high"],
        warnings=bool(data["warnings"]),
        amount=len(data["items"]),
    )


def _prepare(db, project, body):
    stage = _profile(body.get("stage"))
    selected = _choose(body)
    available = sources.inventory(db, project, set(selected))
    if set(selected) != set(available):
        raise ValueError("有成果不在当前项目或已失效，请刷新")
    selected_items = [available[k] for k in selected]
    items = selected_items
    scope = body.get("scope")
    if scope not in ("client", "internal"):
        raise ValueError("请选择内部移交或客户摘要")
    title = required(body.get("title"), 100, "请填写交接主题")
    note = checked(body.get("note", ""), 1200)
    outward = checked(body.get("outward", ""), 500) if scope == "client" else ""
    if outward:
        knowledge.screen(db, outward, project)
    excluded = []
    if scope == "client" and project != "huadong":
        excluded = [x for x in selected_items if x.get("drill")]
        items = [x for x in selected_items if not x.get("drill")]
        if not items:
            raise ValueError("客户交付范围须至少保留一份演练以外的成果")
    counts, opened = sources.ledger(db, project)
    checks = _outline(stage, items, counts)
    if excluded:
        checks["warnings"].append("演练记录已从客户交付范围排除，交接清单仍保留非正式回执标记。")
    sample = project == "huadong" or any(x["sample"] for x in items)
    if sample and scope == "client" and project != "huadong":
        checks["blocks"].append("客户项目不能使用合成演练作为客户交付依据")
    if scope == "client" and body.get("projectConfirmed") is not True:
        raise ValueError("请确认本次客户分册所属项目")
    parent = checked(body.get("parent", ""), 40)
    if parent:
        _row(db, project, parent)
    info = dict(
        schema=SNAPSHOT_VERSION,
        project=project,
        parent=parent,
        stage=stage,
        title=title,
        scope=scope,
        note=note,
        outward=outward,
        sample=sample,
        counts=counts,
        items=items,
        **checks,
    )
    if body.get("folio") is not None:
        from . import folio

        info["folio"] = folio.compile_set(db, info, opened, body["folio"])
    errors = []
    if scope == "client":
        if checks["blocks"]:
            errors.append("请按阻断项补齐后再提交客户摘要，或改用内部移交")
        if checks["warnings"] and not outward:
            errors.append("请单独填写客户可见的遗留风险和处置安排")
    if (checks["blocks"] or checks["warnings"]) and not note:
        errors.append("请记录遗留事项的负责人、下一步及计划日期")
    return info, opened, errors


def _same_item(current, old):
    if current is None:
        return False
    if "drill" not in old:
        left, right = dict(current), dict(old)
        left.pop("drill", None)
        return left == right
    return (current | dict(drill=bool(current.get("drill")))) == (
        old | dict(drill=bool(old.get("drill")))
    )


def _differences(info, items, counts):
    diff = []
    if info["counts"] != counts:
        diff.append("项目问题台账")
    for old in info["items"]:
        if not _same_item(items.get(old["key"]), old):
            diff.append(old["title"])
    return diff


def _inspect(db, project, r, person):
    info = _decode(r)
    chosen = {x["key"] for x in info["items"]}
    current = sources.inventory(db, project, chosen)
    counts, _ = sources.ledger(db, project)
    diff = _differences(info, current, counts)
    events = _history(db, r["id"])
    return dict(
        id=r["id"],
        number=r["number"],
        created=r["created"],
        actor=r["actor"],
        state=_state(db, r["id"]),
        info=info,
        public=_public(info) if info["scope"] == "client" else None,
        differences=diff,
        digest=r["digest"],
        events=events,
        mine=bool(person and person.id == r["requester"]),
        count=len(events),
        receipt=dossier_receipt.find(db, r),
    )


def _index(service, db, project):
    items = sources.inventory(db, project)
    counts, opened = sources.ledger(db, project)
    archive = []
    for r in db.execute(
        f"SELECT {COLUMNS} FROM dossier_records WHERE project=? ORDER BY number DESC", (project,)
    ):
        receipt = dossier_receipt.find(db, r)
        archive.append(
            dict(r) | dict(state=_state(db, r["id"]), receipt=receipt["decision"] if receipt else "")
        )
    return dict(
        items=list(items.values()),
        counts=counts,
        open=opened[:100],
        records=archive,
        labels=sources.TYPES,
        writing=dict(
            day=folio_plan.requirements.today(),
            styles=folio_plan.FORMATS,
            documents=folio_plan.options(list(items.values()), counts),
        ),
        profiles=PROFILES,
        g01=g01_entry.status(service, db, project),
    )


def _save(db, project, person, body, info, opened):
    now = int(time.time())
    actor = _actor(body)
    if body.get("confirmed") is not True:
        raise ValueError("请核实交接范围及授权")
    if info["scope"] == "client" and body.get("projectConfirmed") is not True:
        raise ValueError("请确认本次客户分册所属项目")
    if info["scope"] == "client" and body.get("publicConfirmed") is not True:
        raise ValueError("请复核客户可见内容")
    if len(opened) > 20000:
        raise ValueError("未关闭问题超过 20,000 条，请先分批处置")
    ident = uuid4().hex
    number = db.execute(
        "SELECT coalesce(max(number),0)+1 FROM dossier_records WHERE project=?", (project,)
    ).fetchone()[0]
    snapshot = info | dict(open=opened)
    digest = sources.signature(snapshot)
    if db.execute(
        """SELECT 1 FROM dossier_records r WHERE project=? AND digest=? AND
            (SELECT state FROM dossier_events WHERE record=r.id AND state NOT IN ('导出底稿','导出摘要','登记回执') ORDER BY seq DESC LIMIT 1)='待复核'""",
        (project, digest),
    ).fetchone():
        raise ValueError("同一份清单已经在待复核队列中")
    db.execute(
        "INSERT INTO dossier_records VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            ident,
            project,
            number,
            now,
            actor,
            _person(person),
            info["stage"],
            info["scope"],
            info["title"],
            len(info["items"]),
            int(info["sample"]),
            digest,
            zlib.compress(dump(snapshot).encode(), 5),
            info["parent"],
        ),
    )
    _event(db, ident, person, actor, "待复核", "提交交接清单")
    return dict(id=ident, number=number)


def _check_revision(db, body, r, person, op):
    if (
        body.get("digest") != r["digest"]
        or type(body.get("count")) is not int
        or body["count"] != len(_history(db, r["id"]))
    ):
        raise ValueError("交接记录已有变化，请刷新后重新确认")
    state = _state(db, r["id"])
    if op in ("sign", "return", "withdraw"):
        if state != "待复核":
            raise ValueError("只能处理待复核的清单")
        if op == "withdraw":
            if person and r["requester"] != person.id:
                raise ValueError("仅提交人可以撤回")
        elif person and r["requester"] == person.id:
            raise ValueError("请由另一位签收人独立复核")
        elif op == "sign" and r["scope"] == "client" and not person:
            raise ValueError("客户范围分册须启用团队模式，并由另一人复核")
    elif state != "已复核":
        raise ValueError("请先完成交接复核")
    if op == "client" and r["scope"] != "client":
        raise ValueError("该清单未授权客户摘要")
    if op in ("client", "internal", "sign") and body.get("confirmed") is not True:
        raise ValueError("请先核实范围并确认")
    return _actor(body)


def _assert_current(db, project, info):
    current = sources.inventory(db, project, {i["key"] for i in info["items"]})
    counts, _ = sources.ledger(db, project)
    diff = _differences(info, current, counts)
    if diff:
        raise ValueError("证据已更新，请重新编制。变化范围为 " + "、".join(diff[:4]))


def handle(service, body, person=None):
    project = checked(body.get("project"), 50)
    op = checked(body.get("op"), 20)
    from . import folio_drafts

    if op.startswith("scope"):
        from . import report_scope

        return report_scope.handle(service, body | dict(op=op), person, project, op)
    if op in folio_drafts.OPS:
        return folio_drafts.handle(service, body, person, project, op)
    # Do not keep a write lock while hashing large customer files or compressing the deliverable.
    with service.db() as db:
        db.execute("BEGIN")
        operations._require_project(db, project)
        if op == "advise":
            from . import dossier_advisor

            stage = _profile(body.get("stage"))
            catalog = list(sources.inventory(db, project).values())
            counts, _ = sources.ledger(db, project)
            db.commit()
            return dossier_advisor.draft(stage, catalog, counts, body.get("model") is True)
        if op == "index":
            return _index(service, db, project)
        if op in ("prepare", "submit"):
            info, opened, errors = _prepare(db, project, body)
            stamp = sources.signature(info)
            if op == "prepare":
                return dict(
                    info=info,
                    public=_public(info) if info["scope"] == "client" else None,
                    errors=errors,
                    token=stamp,
                    open=opened[:100],
                )
            if body.get("token") != stamp:
                raise ValueError("清单、问题或成果已变化，请重新预检")
            if errors:
                raise ValueError("、".join(errors))
            sources.check_files(service, db, project, info["items"])
        elif op in ("detail", "sign", "return", "withdraw", "client", "internal", "revoke", "receipt"):
            key = body.get("id")
            row = _row(db, project, key)
            if op == "detail":
                return _inspect(db, project, row, person)
            actor = _check_revision(db, body, row, person, op)
            info = _decode(row)
            if op in ("sign", "client", "internal"):
                _assert_current(db, project, info)
                sources.check_files(service, db, project, info["items"])
            if op in ("client", "internal"):
                from . import dossier_packet

                doc = dossier_packet.build(service, db, row, info, _history(db, key), op)
        else:
            raise ValueError("未知交接操作")
    try:
        with service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if op == "submit":
                if sources.signature(_prepare(db, project, body)[0]) != stamp:
                    raise ValueError("清单已变化，请重新预检")
                return _save(db, project, person, body, info, opened)
            r = _row(db, project, key)
            _check_revision(db, body, r, person, op)
            if op == "receipt":
                result = dossier_receipt.record(db, r, person, actor, body)
                _event(db, key, person, actor, "登记回执", result["decision"])
                return result
            if op in ("sign", "client", "internal"):
                _assert_current(db, project, info)
            if op in ("client", "internal"):
                _event(db, key, person, actor, "导出底稿" if op == "internal" else "导出摘要", "归档下载")
            else:
                action = {"sign": "已复核", "return": "已退回", "withdraw": "已撤回", "revoke": "作废"}[op]
                note = required(body.get("comment"), 500, "请填写复核意见或原因")
                _event(db, key, person, actor, action, note)
                if op == "revoke":
                    from . import prior_store

                    prior_store.stop_receipt(db, project, key, _person(person), actor)
                return dict(id=key, state=action)
        return doc
    except BaseException:
        if op in ("client", "internal"):
            doc.stream.close()
        raise
