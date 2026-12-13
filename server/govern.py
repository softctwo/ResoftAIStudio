"""Project-local dispatch, corrective evidence and independent retest review."""

from __future__ import annotations

import json
import time
from . import govern_cohort, govern_assist, govern_evidence as proof, govern_store as store, quality
from .workbench import checked


def valid(version):
    return type(version) is int and version > 0


def detail(service, db, r, body, op):
    board = store.require_active(db, r)
    item = store.read_task(db, r, body.get("code"))
    anchor = quality._get(db, r["project"], item["anchor"])
    field = board["dimension"]
    if op == "govRows":
        selected = anchor if body.get("original") is True else r
        return proof.rows(service, selected, field, item, body) | dict(
            run=selected["id"], revision=selected["revision"]
        )
    check = govern_cohort.reconcile(service, db, r, field, [item])[item["code"]]
    if op == "govReview":
        return dict(proof=check)
    cfg = json.loads(r["config"])
    rule = next(v for v in cfg["plan"]["rules"] if v["id"] == item["rule"])
    if op == "govAdvise" and (not valid(body.get("version")) or body["version"] != item["version"]):
        raise ValueError("整改项已变化，请重新查看")
    advice = govern_assist.suggest(
        db, r, cfg, rule, item, check, op == "govAdvise" and body.get("model") is True
    )
    if op == "govAdvise":
        return advice
    book = cfg.get("book")
    clause = next((e for e in book["clauses"] if e["id"] == item["rule"]), None) if book else None
    return dict(
        advice=advice,
        clause=clause,
        scope=cfg["plan"].get("scope", ""),
        item=store.public(item),
        proof=check,
        history=store.history(db, r, item["code"]),
        rule=rule,
        dimension=field,
    )


def resolve(db, r, body):
    store.require_active(db, r)
    item = store.read_task(db, r, body.get("code"))
    if not valid(body.get("version")) or body.get("version") != item["version"]:
        raise ValueError("整改记录已变化，请重新查看")
    return item


def assign(db, r, body, who):
    store.require_active(db, r)
    owner = store.text(body.get("owner"), 40, "责任人")
    if owner == "待分派":
        raise ValueError("请填写实际责任人")
    due = store.date_value(body.get("due"))
    note = checked(body.get("note", ""), 500)
    versions = body.get("versions")
    if (
        not isinstance(versions, dict)
        or not 1 <= len(versions) <= proof.LIMIT
        or body.get("confirmed") is not True
    ):
        raise ValueError("请选择并确认要分派的整改项")
    rows = store.items(db, r)
    at = int(time.time())
    for key, v in versions.items():
        item = rows.get(key)
        if not valid(v) or not item or v != item["version"]:
            raise ValueError("所选整改项已变化，请刷新后重试")
        if item["status"] not in ("待分派", "整改中"):
            raise ValueError("已提交或核验的项目不可直接改派")
        if item["owner"] and (not note or (owner == item["owner"] and due == item["due"])):
            raise ValueError("变更责任人或时限时请填写原因，勿重复分派")
        event = "改派" if item["owner"] else "分派"
        item.update(owner=owner, due=due, status="整改中")
        store.write(db, r, item, who, event, note or f"{owner} · {due}", at)
    return dict(updated=len(versions))


def response(body):
    if body.get("cause") not in store.CAUSES:
        raise ValueError("请选择问题分类")
    return dict(
        cause=body["cause"],
        analysis=store.text(body.get("analysis"), 700, "原因及核实结论"),
        measure=store.text(body.get("measure"), 700, "处置措施"),
        reference=store.text(body.get("reference"), 180, "依据编号"),
    )


def reply(db, r, item, body, who):
    if item["status"] != "整改中" or body.get("confirmed") is not True:
        raise ValueError("仅可对整改中的项目确认反馈")
    update = response(body)
    item.update(**update, packet="", sender="", fileSha="", status="待复测", submitted=who[0], author=who[1])
    store.write(db, r, item, who, "提交整改", update["reference"], int(time.time()))


def review(db, r, item, body, who, verification):
    if item["status"] != "待复测" or body.get("confirmed") is not True:
        raise ValueError("请选择待复测项，核对业务依据并确认")
    note = store.text(body.get("note"), 500, "复核意见")
    if who[1] and who[1] == item["author"]:
        raise ValueError("请由整改反馈提交人以外的成员复核")
    if body.get("decision") == "退回":
        item.update(status="整改中", author="", submitted="")
        action = "退回整改"
    elif body.get("decision") == "核验":
        if not verification or not verification["eligible"]:
            raise ValueError("原始键未全部通过、缺乏覆盖或本轮仍有异常，请先完成复测")
        if verification["digest"] != body.get("digest") or verification["run"] != r["id"]:
            raise ValueError("复测依据已变化，请刷新明细并重新核实")
        if (
            who[1]
            and db.execute(
                "SELECT 1 FROM team_submission WHERE task=? AND member=?", (r["id"], who[1])
            ).fetchone()
        ):
            raise ValueError("请由复测执行人以外的成员核验")
        item.update(status="已核验", verified=r["id"], signed=verification["digest"], reviewer=who[0])
        action = "核验通过"
    else:
        raise ValueError("请选择核验或者退回")
    store.write(db, r, item, who, action, note, int(time.time()))


def handle(service, project, body, person):
    from . import govern_returns, govern_review

    op = body["op"]
    with service.db() as db:
        db.execute("BEGIN")
        r = proof.latest(db, project, body.get("id"), current=op != "govList")
        if op in ("govAudit", "govSign"):
            return govern_review.handle(service, db, r, body, person)
        if op in govern_returns.OPS:
            return govern_returns.handle(service, db, r, body, person)
        if op == "govList":
            return store.overview(db, r)
        if op in ("govPreview", "govSync"):
            proposal = store.preview(service, db, r, body)
            if op == "govPreview":
                return proposal
        if op in ("govRows", "govDetail", "govAdvise"):
            return detail(service, db, r, body, op)
        verified = None
        if op == "govReview" and body.get("decision") == "核验":
            resolve(db, r, body)
            verified = detail(service, db, r, body, op)["proof"]
        who = store.actor(body, person)
        # Provenance scans run without a write lock. Pin edition and task versions again before any change.
        db.rollback()
        db.execute("BEGIN IMMEDIATE")
        latest = proof.latest(db, project, r["id"], current=True)
        if latest["sha"] != r["sha"]:
            raise ValueError("复测底稿已变化")
        if op == "govSync":
            store.validate_proposal(db, latest, proposal)
            return store.sync(db, latest, proposal, body, person)
        if op == "govAssign":
            return assign(db, r, body, who)
        item = resolve(db, r, body)
        if op == "govReply":
            reply(db, r, item, body, who)
        elif op == "govReview":
            review(db, r, item, body, who, verified)
        else:
            raise ValueError("未知整改操作")
        return store.public(item)
