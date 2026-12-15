"""Open a group behind a result without trusting client filters or sending rows to a model."""

from __future__ import annotations

import re

from . import dbx_connector as cx, mart_query as query, mart_store as store
from .workbench import checked


def _selection(view, plan, row):
    names = list(plan["groups"])
    if plan["operation"] == "duplicate":
        names.append(plan["field"])
    clauses = query.conditions(plan).copy()
    role = query.roles(view)
    for i, name in enumerate(names):
        if name in (role["day"], role["batch"]):
            continue  # fixed by original scope
        code = row[i]
        if (
            name == role.get("value")
            or not isinstance(code, str)
            or not re.fullmatch(r"[\w.-]{1,48}", code)
        ):
            raise ValueError("分组键不是可直接定位的代码，请在本视图另行核对")
        cond = dict(field=name, operator="=", operand=code)
        if cond not in clauses:
            clauses.append(cond)
    return clauses, int(row[len(names)])


def offer(db, project, who, profile, view, preview, answer):
    plan = preview["plan"]
    kind = plan["operation"]
    if kind in {"detail", "empty"} | query.RANK or not answer["rows"]:
        return {}
    rows = []
    for row in answer["rows"]:
        try:
            _, count = _selection(view, plan, row)
            if count > profile["limit"]:
                problem = "本组笔数超过单次读取上限，请缩小范围后再查"
            elif (
                not count
                or kind in ("nullCount", "nullRate")
                and row[len(plan["groups"]) + 1] == "0"
            ):
                problem = "本组无匹配明细"
            else:
                problem = ""
        except ValueError as exc:
            problem = str(exc)
        rows.append(problem)
    if all(rows):
        return dict(unavailable=rows)
    # Remember row hashes only. An index, actor and scope are checked again
    # before minting a fresh, single-use, explicitly confirmed read permit.
    proof = dict(
        parent=preview,
        rows=[
            cx.digest(r) if not rows[i] else "" for i, r in enumerate(answer["rows"])
        ],
    )
    return dict(
        detailKey=store.permit(db, project, who, "group", proof), unavailable=rows
    )


def preview(service, project, who, body):
    key = checked(body.get("detailKey"), 80)
    i = body.get("position")
    row = body.get("cells")
    if (
        type(i) is not int
        or i < 0
        or not isinstance(row, list)
        or len(row) > 12
        or not all(v is None or isinstance(v, str) and len(v) <= 2048 for v in row)
    ):
        raise ValueError("请从查询结果中选择一组")
    with service.db() as db:
        proof = store.group(db, project, who, key)
    parent = proof["parent"]
    if i >= len(proof["rows"]) or cx.digest(row) != proof["rows"][i]:
        raise ValueError("原分组已改变或不可展开，请重新预览")
    profile = cx.resolve(project, parent["profile"])
    if cx.digest(profile) != parent["stamp"]:
        raise ValueError("原查询的连接或授权已变更，请重新查询")
    view = query.with_binding(cx.find(profile, parent["view"]), parent["binding"])
    bounds = cx.scope(profile, parent["scope"])
    origin = parent["plan"]
    clauses, count = _selection(view, origin, row)
    empty = origin["operation"] in ("nullRate", "nullCount")
    intent = dict(
        operation="empty" if empty else "detail",
        field=origin["field"] if empty else "",
        filters=clauses,
        groups=[],
        limit=100,
    )
    plan = query.plan(profile, view, bounds, intent, derived=True)
    plan["control"] = dict(
        operation=origin["operation"],
        field=origin["field"],
        groups=origin["groups"],
        limit=1,
        count=count,
        summary=origin["summary"],
        rowDigest=proof["rows"][i],
    )
    if cx.digest(cx.inspect(profile, [view])) != parent["schemaDigest"]:
        raise ValueError("视图结构发生变化，请重新查询汇总")
    child = {**parent, "plan": plan, "engine": "原分组定位"}
    with service.db() as db:
        token = store.permit(db, project, who, "query", child)
    return dict(token=token, **child)
