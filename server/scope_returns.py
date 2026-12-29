"""Explicit returns for blocked single-material preflights.

The failed evidence is an immutable project-local snapshot. A return only concerns
input coverage. A later successful run can still have rule or business-key defects.
"""

from __future__ import annotations

import datetime as dt
import json
import time
from uuid import uuid4

from . import issue_closure, issue_scope, materials, operations, standard_spec as spec, standards, team
from .reconciliation import required
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS scope_returns (
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id),ticket TEXT NOT NULL REFERENCES cases(id),
 revision INTEGER NOT NULL,material TEXT NOT NULL REFERENCES materials(id),identity TEXT NOT NULL,
 created INTEGER NOT NULL,member TEXT NOT NULL,record TEXT NOT NULL,digest TEXT NOT NULL,
 UNIQUE(ticket,revision),UNIQUE(project,identity)
);
CREATE INDEX IF NOT EXISTS scope_returns_project ON scope_returns(project,ticket);
CREATE TABLE IF NOT EXISTS scope_rechecks (
 run TEXT PRIMARY KEY REFERENCES quality_runs(id),ticket TEXT NOT NULL REFERENCES cases(id),
 original TEXT NOT NULL REFERENCES scope_returns(id),member TEXT NOT NULL,token TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS scope_rechecks_ticket ON scope_rechecks(ticket);
CREATE TABLE IF NOT EXISTS scope_signoffs (
 id TEXT PRIMARY KEY, ticket TEXT NOT NULL REFERENCES cases(id),version INTEGER NOT NULL,
 member TEXT NOT NULL, created INTEGER NOT NULL,record TEXT NOT NULL,digest TEXT NOT NULL,UNIQUE(ticket,version)
);
"""
PASS = "重送范围已核实"
WITHDRAW = "撤回原送测约定"
ISSUES = {"产品问题", "数据问题", "实施问题", "口径问题"}
PENDING = ("queued", "running", "stopping")


def token(project, body, cfg, stats):
    return spec.digest([project, body.get("parent") or "", cfg, stats, body.get("scopeRetry")])


def identity(cfg, parent):
    # Uploading identical bytes twice or renaming the file cannot create a second issue.
    selection = {k: v for k, v in cfg["source"].items() if k != "id"}
    values = [cfg["sha"], selection, parent, cfg.get("book"), cfg["plan"]]
    if cfg.get("mirror"):
        values.append(cfg["mirror"]["token"])
    return spec.digest(values)


def link(db, ticket):
    entry = db.execute(
        """SELECT r.id,r.revision,json_extract(r.record,'$.config.plan.kind') kind FROM scope_returns r
        JOIN cases c ON c.id=r.ticket AND c.project=r.project WHERE r.ticket=? ORDER BY revision DESC LIMIT 1""",
        (ticket,),
    ).fetchone()
    return dict(entry) if entry else None


def guard(db, ticket, review=None):
    if not db.execute(
        """SELECT 1 FROM scope_returns r JOIN cases c ON r.ticket=c.id AND c.project=r.project
               WHERE r.ticket=? AND json_extract(c.content,'$.status')<>'已关闭'""",
        (ticket,),
    ).fetchone():
        return
    if (
        review
        and db.execute(
            """SELECT 1 FROM scope_signoffs s JOIN cases c ON c.id=s.ticket AND c.version=s.version
         WHERE s.id=? AND s.ticket=?""",
            (review, ticket),
        ).fetchone()
    ):
        return
    raise ValueError("请从送测退回记录核验原范围、重送底稿或撤回依据后关单")


def _case(db, project, ticket):
    row = db.execute(
        """SELECT c.* FROM cases c WHERE c.id=? AND c.project=? AND EXISTS(
       SELECT 1 FROM scope_returns r WHERE r.project=c.project AND r.ticket=c.id)""",
        (checked(ticket, 40), project),
    ).fetchone()
    if not row:
        raise ValueError("当前项目没有此送测退回记录")
    return operations._ticket(row)


def _proof(row):
    packet = json.loads(row["record"])
    if spec.digest(packet) != row["digest"] or any(
        row[k] != packet[k] for k in ("id", "ticket", "member", "created")
    ):
        raise ValueError("退回或核验记录与原摘要不符")
    return packet


def _reviewed(db, ticket):
    result = []
    for row in db.execute("SELECT * FROM scope_signoffs WHERE ticket=? ORDER BY version", (ticket,)):
        review = _proof(row)
        if review["version"] != row["version"]:
            raise ValueError("核验记录版本与原摘要不符")
        result.append(review)
    return result


def _snapshot(db, project, ticket, revision):
    row = db.execute(
        "SELECT * FROM scope_returns WHERE project=? AND ticket=? AND revision=?", (project, ticket, revision)
    ).fetchone()
    if not row:
        raise ValueError("未找到该轮退回依据")
    packet = _proof(row)
    cfg = packet["config"]
    if (
        packet["project"] != project
        or packet["revision"] != revision
        or row["material"] != cfg["source"]["id"]
        or identity(cfg, packet["parent"]) != row["identity"]
        or materials.get(db, project, row["material"])["sha"] != cfg["sha"]
    ):
        raise ValueError("退回材料或口径已变化，请恢复原始证据")
    return packet


def detail(db, project, ticket, person, revision=None):
    case = _case(db, project, ticket)
    cards = [
        dict(r)
        for r in db.execute(
            """SELECT id,revision,created,digest,member,
      json_extract(record,'$.actor') actor,json_extract(record,'$.config.name') name,
      json_extract(record,'$.config.sha') sha,json_extract(record,'$.config.source.sheet') sheet,
      json_extract(record,'$.stats.total') total,json_extract(record,'$.stats.included') included,
      json_array_length(record,'$.stats.blocks') problems
      FROM scope_returns WHERE project=? AND ticket=? ORDER BY revision""",
            (project, ticket),
        )
    ]
    if revision is None:
        revision = cards[-1]["revision"]
    if type(revision) is not int or not 1 <= revision <= len(cards):
        raise ValueError("请选择原始退回或补交轮次")
    selected = _snapshot(db, project, ticket, revision)
    if revision != 1:
        first = _snapshot(db, project, ticket, 1)
        if first["config"]["plan"] != selected["config"]["plan"]:
            raise ValueError("重送口径与原始记录不一致")
    runs = [
        dict(r)
        for r in db.execute(
            """SELECT q.id,q.state,q.revision,q.actor,q.created,q.completed,q.sha,
      json_extract(q.config,'$.name') name,json_extract(q.config,'$.source.sheet') sheet,
      json_extract(q.config,'$.sha') input,json_extract(q.summary,'$.issues') issues,
      json_extract(q.summary,'$.population.total') total,json_extract(q.summary,'$.population.included') included,
      json_extract(q.summary,'$.population.outside') outside,q.step,h.member
      FROM scope_rechecks h JOIN quality_runs q ON h.run=q.id WHERE h.ticket=? AND q.project=? ORDER BY q.rowid""",
            (ticket, project),
        )
    ]
    history = _reviewed(db, ticket)
    stamp = spec.digest([project, case, cards, runs, history])
    current = next((r for r in reversed(runs) if r["state"] == "ready"), None)
    pending = any(r["state"] in PENDING for r in runs)
    independent = not person or all(v["member"] != person.id for v in cards + runs)
    for v in cards + runs:
        v.pop("member")
    return dict(
        ticket=case,
        cards=cards,
        runs=runs,
        history=history,
        selected=selected,
        active=pending,
        independent=independent,
        token=stamp,
        decision="" if pending or case["status"] == "已关闭" else PASS if current else WITHDRAW,
        verified=current["id"] if current else "",
    )


def _same(cfg, first, parent):
    from . import quality_wire

    return (
        quality_wire.compatible(first["config"], cfg)
        and not cfg["demo"]
        and first["parent"] == parent
        and first["config"]["plan"] == cfg["plan"]
        and first["config"].get("book") == cfg.get("book")
        and first["config"].get("mirror") == cfg.get("mirror")
        and set(first["config"]["headers"]) == set(cfg["headers"])
    )


def validate(db, project, body, cfg):
    ref = body.get("scopeRetry")
    if not isinstance(ref, dict):
        raise ValueError("请选择送测退回记录")
    ticket = required(ref.get("ticket"), 40)
    info = detail(db, project, ticket, None, 1)
    original = info["selected"]
    if ref.get("token") != info["token"] or info["active"] or info["decision"] != WITHDRAW:
        raise ValueError("该退回记录已变化、正在执行或已有正式重送结果，请刷新")
    if not _same(cfg, original, body.get("parent") or ""):
        raise ValueError("重送须锁定原计划、报告日、材料列、发文规则及复测来源")
    if any(r["sha"] == cfg["sha"] and r["sheet"] == cfg["source"]["sheet"] for r in info["cards"]):
        raise ValueError("请提交修正后的新材料或新工作表，不能重复使用已退回的数据")
    return info


def _content(db, project, key):
    return json.loads(
        db.execute("SELECT content FROM cases WHERE project=? AND id=?", (project, key)).fetchone()[0]
    )


def _text(body, k, limit, minimum, message):
    value = required(body.get(k), limit, message)
    if len(value) < minimum or not value.isprintable():
        raise ValueError(message)
    return value


def register(service, project, body, person):
    """Recompute the preflight instead of trusting counts or classifications from the browser."""
    from . import quality

    if person:
        person.require(project, "batch")
        person.require(project, "issue")
    cfg = quality._material(service, project, body)
    if cfg["demo"]:
        raise ValueError("演练材料不登记项目送测退回单")
    pre = quality.preflight(service, project, body, cfg)
    stats = pre.get("population")
    if not stats or not stats["blocks"]:
        raise ValueError("只可登记送测范围预检未通过的项目材料")
    standards.confirm(body, pre["returnToken"])
    actor = person.name if person else standards.actor(body)
    note = _text(body, "note", 600, 4, "请记录至少 4 字的待核事项")
    parent = checked(body.get("parent", ""), 40)
    ident = identity(cfg, parent)
    now = int(time.time())
    key = uuid4().hex
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        if materials.get(db, project, cfg["source"]["id"])["sha"] != cfg["sha"]:
            raise ValueError("送测材料版本已变化，请重新核实")
        quality._review(db, project, body, cfg)
        if token(project, body, cfg, stats) != body.get("token"):
            raise ValueError("送测依据已变化，请重新核对")
        prev = db.execute(
            "SELECT ticket FROM scope_returns WHERE project=? AND identity=?", (project, ident)
        ).fetchone()
        if prev:
            if "scopeRetry" in body and prev["ticket"] != body["scopeRetry"]["ticket"]:
                raise ValueError("该份材料已登记在另一张退回单，请先核实既有记录")
            return dict(id=prev["ticket"], existing=True)
        retry = "scopeRetry" in body
        if retry:
            previous = validate(db, project, body, cfg)
            ticket = previous["ticket"]["id"]
            revision = len(previous["cards"]) + 1
            case = _content(db, project, ticket)
        else:
            owner = _text(body, "owner", 40, 1, "请填写责任人")
            due = required(body.get("due"), 10, "请指定重送期限")
            try:
                if dt.date.fromisoformat(due).isoformat() != due:
                    raise ValueError
            except ValueError:
                raise ValueError("请指定有效的重送期限") from None
            if owner == "待分派":
                raise ValueError("请指定实际责任人")
            ticket = uuid4().hex
            revision = 1
            findings = "。".join(stats["blocks"])
            evidence = (
                f"送测预检未通过 · 材料 {stats['total']:,} 行，范围内 {stats['included']:,} 行，"
                f"范围外 {stats['outside']:,} 行，无法判定 {stats['invalid']:,} 行。\n"
                f"{findings[:1150]}。\n范围依据见退回记录 {key}\n材料摘要 {cfg['sha']}\n"
                f"预检摘要 {pre['populationProof']}\n尚未进入规则检查。"
            )
            case = dict(
                title=("送测退回 · " + cfg["plan"]["name"])[:140],
                category="数据问题",
                owner=owner,
                priority="高",
                due=due,
                status="待处理",
                task="",
                retest="",
                evidence=evidence,
                history=[],
            )
        packet = dict(
            id=key,
            ticket=ticket,
            revision=revision,
            project=project,
            member=person.id if person else "",
            created=now,
            actor=actor,
            note=note,
            parent=parent,
            config=cfg,
            stats=stats,
            proof=pre["populationProof"],
            owner=case["owner"],
            due=case["due"],
        )
        case.update(
            actor=actor,
            note=f"第 {revision} 次退回 · {note}",
            status="修复中" if retry else "待处理",
            retest="",
        )
        operations.write_ticket(db, ticket, case, now, not retry, project)
        db.execute(
            "INSERT INTO scope_returns VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                key,
                project,
                ticket,
                revision,
                cfg["source"]["id"],
                ident,
                now,
                packet["member"],
                spec.dump(packet),
                spec.digest(packet),
            ),
        )
        db.execute("INSERT INTO material_uses VALUES(?,?,?)", (cfg["source"]["id"], key, "送测退回"))
        return dict(id=ticket, existing=False)


def attach(db, project, body, cfg, run, person):
    info = validate(db, project, body, cfg)
    key = info["ticket"]["id"]
    db.execute(
        "INSERT INTO scope_rechecks VALUES(?,?,?,?,?)",
        (run, key, info["selected"]["id"], person.id if person else "", info["token"]),
    )


def capture(db, run, cfg, result, now):
    link = db.execute("SELECT * FROM scope_rechecks WHERE run=?", (run["id"],)).fetchone()
    if not link:
        return
    project = run["project"]
    ticket = link["ticket"]
    first = _snapshot(db, project, ticket, 1)
    if (
        not _same(cfg, first, run["parent"])
        or link["original"] != first["id"]
        or not result.get("population")
        or result["population"]["blocks"]
    ):
        raise ValueError("重送依据与退回原件不一致")
    case = _content(db, project, ticket)
    if case["status"] == "已关闭":
        raise ValueError("退回记录状态有变化，请核对")
    bounds = result["population"]
    case.update(
        status="待复测",
        actor="送测核对智能体",
        retest=run["id"],
        note=f"按原范围重送，实际参检 {bounds['included']:,} / {bounds['total']:,} 行。"
        f"业务规则另有 {result['issues']:,} 项异常。请核验重送依据。",
    )
    operations.write_ticket(db, ticket, case, now)


def resolve(service, project, body, person):
    ticket = required(body.get("id"), 40)
    actor = person.name if person else standards.actor(body)
    if person:
        person.require(project, "accept")
    reason = _text(body, "note", 800, 8, "请记录至少 8 字的复核说明")
    basis = _text(body, "basis", 160, 2, "请填写核验依据或撤回审批编号")
    category = required(body.get("category"), 15)
    if category not in ISSUES:
        raise ValueError("请核实问题归因")
    with service.db() as db:
        info = detail(db, project, ticket, person)
        if not info["independent"]:
            raise team.Denied("请由未参与本单登记和重送的成员独立核验")
        decision = required(body.get("decision"), 20)
        standards.confirm(body, info["token"])
        if not info["decision"] or decision != info["decision"]:
            raise ValueError("送测处理结论与当前进展不符")
        # Verify all historical inputs, without holding the project write lock during file I/O.
        verified = set()
        for card in info["cards"]:
            frozen = _snapshot(db, project, ticket, card["revision"])
            original = materials.get(db, project, frozen["config"]["source"]["id"])
            if original["sha"] not in verified:
                materials.verify(service, project, original)
                verified.add(original["sha"])
        evidence = ""
        if decision == PASS:
            from . import quality, quality_evidence

            run = quality._get(db, project, info["verified"])
            config = json.loads(run["config"])
            new = materials.get(db, project, config["source"]["id"])
            if new["sha"] != config["sha"]:
                raise ValueError("重送材料摘要已变化")
            materials.verify(service, project, new)
            quality_evidence.path_for(service, run)
            evidence = run["sha"]
        elif body.get("withdraw") is not True:
            raise ValueError("撤回不代表送测通过，请明确确认原送测约定作废")
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        info = detail(db, project, ticket, person)
        standards.confirm(body, info["token"])
        issue_closure.require_team(db, project)
        case = _content(db, project, ticket)
        if case["owner"] == "待分派":
            raise ValueError("请先记录实际处理人")
        now = int(time.time())
        key = uuid4().hex
        version = info["ticket"]["version"]
        record = dict(
            id=key,
            ticket=ticket,
            version=version,
            member=person.id if person else "",
            created=now,
            actor=actor,
            category=category,
            decision=decision,
            note=reason,
            basis=basis,
            original=info["cards"][0]["digest"],
            revision=len(info["cards"]),
            run=info["verified"],
            proof=evidence,
            token=info["token"],
        )
        db.execute(
            "INSERT INTO scope_signoffs VALUES(?,?,?,?,?,?,?)",
            (key, ticket, version, record["member"], now, spec.dump(record), spec.digest(record)),
        )
        origin = case.get("task") or (info["cards"][0].get("run") if info.get("cards") else "")
        compared = issue_scope.require(
            db, project, origin, record["run"], body.get("scopeReason", "") or reason
        )
        case.update(
            actor=actor,
            status="已关闭",
            category=category,
            retest=record["run"],
            note=f"{decision} · 依据 {basis} · {reason}",
            closure=dict(
                kind="关联任务复测",
                reason=compared["reason"] if compared["shrink"] else "",
                approver=actor,
                scope=compared,
            ),
        )
        operations.write_ticket(db, ticket, case, now, scope_review=key)
        return detail(db, project, ticket, person)
