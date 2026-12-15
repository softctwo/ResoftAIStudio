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


def _dimensions(view, plan, bounds):
    if not plan["aggregate"] or len(plan["groups"]) >= 4:
        return []
    fixed = set(plan["groups"]) | {plan["field"]}
    fixed.update(f["field"] for f in query.conditions(plan))
    roles = query.roles(view)
    if len(bounds["orgs"]) == 1:
        fixed.add(roles["org"])
    return [
        roles[r]
        for r in ("org", "product", "state", "currency")
        if r in roles and roles[r] not in fixed
    ]


def _can_partition(clauses):
    # Restrict to codes that can be re-read verbatim in the database.
    return all(
        c["operator"] == "=" and cx.SAFE.fullmatch(c["operand"]) for c in clauses
    )


def _exception(plan, clauses, row):
    kind = plan["operation"]
    if kind not in ("badAmount", "nullCount", "nullRate"):
        return None, None
    count = int(row[len(plan["groups"]) + 1])
    if plan["aggregate"] and _can_partition(clauses):
        return dict(
            field=plan["field"], check="format" if kind == "badAmount" else "blank"
        ), count
    if kind == "badAmount":
        raise ValueError("分组值不支持库内定位，请按代码重新查询")
    return None, count


def offer(db, project, who, profile, view, preview, answer):
    plan = preview["plan"]
    kind = plan["operation"]
    if kind in {"detail", "empty"} | query.RANK or not answer["rows"]:
        return {}
    fields = _dimensions(view, plan, preview["scope"])
    rows, can_split = [], []
    for row in answer["rows"]:
        split = False
        try:
            clauses, count = _selection(view, plan, row)
            split = bool(fields and count > 1 and _can_partition(clauses))
            exception, hits = _exception(plan, clauses, row)
            if not count or hits == 0:
                problem = "本组无匹配明细"
            elif (hits if exception else count) > profile["limit"]:
                problem = (
                    "超过明细上限，请先细分"
                    if split
                    else "本组笔数超过单次读取上限，请缩小范围后再查"
                )
            else:
                problem = ""
        except ValueError as exc:
            problem = str(exc)
        rows.append(problem)
        can_split.append(split)
    options = dict(splitFields=fields, canSplit=can_split) if any(can_split) else {}
    if all(rows) and not options:
        return dict(unavailable=rows)
    # Row hashes bind the cells to their position, scope and actor. A large
    # group may be partitioned but still cannot be opened as raw records.
    proof = dict(
        parent=preview,
        rows=[
            cx.digest(r) if not rows[i] or can_split[i] else ""
            for i, r in enumerate(answer["rows"])
        ],
    )
    return dict(
        detailKey=store.permit(db, project, who, "group", proof),
        unavailable=rows,
        **options,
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
    # Only server-issued hashes form the ancestry. Never return or accept
    # the chain as a client field, and support permits from previous builds.
    parents = [*parent.pop("_parents", []), cx.digest(key)]
    if i >= len(proof["rows"]) or cx.digest(row) != proof["rows"][i]:
        raise ValueError("原分组已改变或不可展开，请重新预览")
    profile = cx.resolve(project, parent["profile"])
    if cx.digest(profile) != parent["stamp"]:
        raise ValueError("原查询的连接或授权已变更，请重新查询")
    view = query.with_binding(cx.find(profile, parent["view"]), parent["binding"])
    bounds = cx.scope(profile, parent["scope"])
    origin = parent["plan"]
    clauses, count = _selection(view, origin, row)
    split = body.get("split", "")
    if not isinstance(split, str):
        raise ValueError("请核实细分列")
    exception = None
    if split:
        if (
            count <= 1
            or split not in _dimensions(view, origin, bounds)
            or not _can_partition(clauses)
        ):
            raise ValueError("该列不在本组可细分的范围内")
        intent = dict(
            operation=origin["operation"],
            field=origin["field"],
            filters=clauses,
            groups=[*origin["groups"], split],
            limit=200,
        )
    else:
        empty = origin["operation"] in ("nullRate", "nullCount")
        exception, hits = _exception(origin, clauses, row)
        if not count or hits == 0 or (hits if exception else count) > profile["limit"]:
            raise ValueError("本组无可核实的明细或超过单次读取上限，请先细分")
        intent = dict(
            operation="empty" if empty else "detail",
            field=origin["field"] if empty else "",
            filters=clauses,
            groups=[],
            limit=100,
        )
    plan = query.plan(profile, view, bounds, intent, derived=True)
    if exception:
        plan["exception"] = exception
        plan["sql"] = query.statement(profile, view, bounds, plan)
    if split and not plan["aggregate"]:
        raise ValueError("当前条件无法在数据库中细分，请重新核对")
    plan["control"] = dict(
        operation=origin["operation"],
        field=origin["field"],
        groups=origin["groups"],
        limit=1,
        count=count,
        summary=origin["summary"],
        rowDigest=proof["rows"][i],
        split=split,
    )
    if cx.digest(cx.inspect(profile, [view])) != parent["schemaDigest"]:
        raise ValueError("视图结构发生变化，请重新查询汇总")
    child = {**parent, "plan": plan, "engine": "分组细分" if split else "原分组定位"}
    with service.db() as db:
        token = store.permit(db, project, who, "query", child, parents=parents)
    return dict(token=token, **child)
