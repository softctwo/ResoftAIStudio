"""Project reporting scope: changes, grounded evidence, ownership, and acceptance."""

from __future__ import annotations
from . import operations, requirements, scope_actions as actions, scope_board, scope_evidence as proof
from . import scope_plan as plan, scope_store as store, scope_workbook as excel

WRITES = {"scopePublish", "scopeBind", "scopeAdopt", *actions.TRANSITIONS}
CHECKED = {"scopeSubmit", "scopeSign"}


def _preview(db, project, body, head):
    if "source" in body:
        rows = plan.parse(body["source"])
    elif "copy" in body:
        period = plan.day(body["copy"])
        if period == head["date"]:
            raise ValueError("请选不同的报告日")
        old = store.head(db, project, period)
        if not old["version"]:
            raise ValueError("本项目找不到要复用的报告期")
        rows = plan.shift(old["rows"], period, head["date"])
    else:
        rows = body.get("rows")
    return plan.compare(head, rows)


def _live(db, project, body, period):
    operations._require_project(db, project)
    head = store.head(db, project, period)
    if type(body.get("version")) is not int or head["version"] != body["version"]:
        raise ValueError("范围清单已有新版本，请刷新后重试")
    return head


def _write(service, db, project, period, body, person, verified):
    op = body["op"]
    head = _live(db, project, body, period)
    if body.get("confirmed") is not True:
        raise ValueError("请先确认操作范围")
    if op == "scopePublish":
        if "source" in body or "copy" in body:
            raise ValueError("请确认预览后的范围清单")
        return store.publish(db, project, person, body, head, plan.compare(head, body.get("rows")))
    who = store.actor(body, person)
    board = scope_board.Board(db, project, head)
    chosen = actions.selection(board, body)
    if op in ("scopeBind", "scopeAdopt"):
        return actions.bind(db, board, who, chosen, body)
    return actions.transition(db, board, who, chosen, body, verified)


def handle(service, body, person, project, op):
    with service.db() as db:
        db.execute("BEGIN")
        operations._require_project(db, project)
        if op == "scopeTemplate":
            return excel.template()
        if op == "scopeBoard":
            periods = store.plans(db, project)
            date = (
                plan.day(body["date"])
                if body.get("date")
                else periods[0]["period"]
                if periods
                else requirements.today()
            )
            return scope_board.Board(db, project, store.head(db, project, date)).view()
        date = plan.day(body.get("date"))
        if op == "scopeArchived":
            prior = store.head(db, project, date, body.get("number"))
            if type(body.get("number")) is not int:
                raise ValueError("请选择版本")
            previous = (
                store.head(db, project, date, body["number"] - 1)
                if body["number"] > 1
                else dict(rows=[], date=date, version=0)
            )
            return dict(
                number=prior["version"],
                note=prior["note"],
                actor=prior["actor"],
                created=prior["created"],
                rows=prior["rows"],
                digest=prior["digest"],
                changes=plan.compare(previous, prior["rows"])["changes"],
            )
        head = _live(db, project, body, date)
        if op == "scopePreview":
            return _preview(db, project, body, head)
        if op in WRITES:
            stamp = None
            if op in CHECKED:
                board = scope_board.Board(db, project, head)
                chosen = actions.selection(board, body)
                actions.validate_action(db, board, store.actor(body, person), chosen, body)
                stamp = actions.stamp(board, chosen)
                if body.get("stamp") != stamp:
                    raise ValueError("复核清单已变化，请重新展开核实")
                # Hash originals outside a write transaction, then re-evaluate the same rows under the lock.
                board.verify(service, chosen)
            db.commit()
            db.execute("BEGIN IMMEDIATE")
            return _write(service, db, project, date, body, person, stamp)
        board = scope_board.Board(db, project, head)
        if op == "scopeExcel":
            if not head["rows"]:
                raise ValueError("本期没有范围清单")
            if body.get("digest") != board.digest():
                raise ValueError("报表核验进度已变化，请刷新后导出")
            return excel.snapshot(board)
        if op == "scopeAudit":
            chosen = actions.selection(board, body)
            summaries = []
            for k, row in chosen.items():
                previous = board.previous(row)
                summaries.append(
                    dict(
                        row=board.data[k],
                        note=previous["note"],
                        links=scope_board.public_links(previous["links"]),
                    )
                )
            return dict(rows=summaries, stamp=actions.stamp(board, chosen))
        if op == "scopeAssist":
            selected = actions.selection(board, body)
            db.commit()
            return proof.recommend(
                list(board.data.values()), date, board.items, selected, body.get("model") is True
            )
        if op in ("scopeRow", "scopeOptions"):
            row = board.require(body.get("id"))
            if op == "scopeRow":
                return board.detail(row)
            stage = actions.stage_name(row, body)
            opts = proof.options(row, stage, date, board.items)
            for item in opts:
                item["warnings"] = scope_board.warnings(row, item)
            return dict(options=opts, revision=board.data[row["id"]]["revision"])
        raise ValueError("未知报表范围操作")
