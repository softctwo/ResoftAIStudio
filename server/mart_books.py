"""Bind published rules to physical views without rewriting the signed rule text or arguments."""

from __future__ import annotations

from . import dbx_connector as cx, mart_agent, rule_examples, rulebooks
from .workbench import checked


def dependencies(plan):
    names = list(plan.get("keys", []))
    for rule in plan["rules"]:
        names.extend([rule["field"], *rule_examples.dependencies(rule)])
    return list(dict.fromkeys(names))


def resolve(db, profile, day, pin):
    if not isinstance(pin, dict):
        raise ValueError("请选择已发布的检查依据")
    proof, plan = rulebooks.execution(
        db,
        profile["project"],
        dict(id=pin.get("id"), digest=pin.get("digest"), day=day),
    )
    if proof["demo"] != profile["demo"]:
        raise ValueError("正式与演练依据不能混用")
    if plan.get("population"):
        raise ValueError("带独立范围的规则请在单表测试中运行")
    return proof, plan


def propose(db, profile, body):
    day = checked(body.get("day"), 10)
    view = cx.find(profile, body.get("view"))
    proof, plan = resolve(db, profile, day, body.get("book"))
    row = rulebooks.get(db, profile["project"], proof["id"])
    published = rulebooks.packet(row)["analysis"]["target"]["fields"]
    master = {f["field"]: f for f in published}
    known = view["columns"]
    required = dependencies(plan)
    if len(required) > len(known):
        raise ValueError("规则涉及的字段多于授权视图列，请先核实适用对象和视图")
    hints = {}
    notes = {}
    by_role = view["scope"] | mart_agent.hints(view)["fields"]
    for field in required:
        item = master.get(field, {})
        name = item.get("name", "")
        notes[field] = " · ".join(v for v in (name, item.get("type", "")) if v)
        if field in known:
            hints[field] = field
            continue
        candidates = {
            c
            for c in known
            if field.casefold() == c.casefold()
            or name
            and name == view["titles"].get(c)
        }
        if not candidates:
            words = {field.casefold(), name.casefold()}
            candidates = {
                c
                for role, c in by_role.items()
                if words.intersection(
                    label.casefold()
                    for label in mart_agent.aliases(view["layer"], role)
                )
            }
        hints[field] = next(iter(candidates)) if len(candidates) == 1 else ""
    # Competing non-identical suggestions require an explicit choice.
    for field, col in list(hints.items()):
        if field != col and list(hints.values()).count(col) > 1:
            for k in hints:
                if k != col and hints[k] == col:
                    hints[k] = ""
    return dict(
        id=proof["id"],
        digest=proof["digest"],
        columnMap=hints,
        notes=notes,
        confirmed=False,
        manual=len(proof["manual"]),
    )


def projection(view, pin, plan):
    required = dependencies(plan)
    mapping = pin.get("columnMap", {k: k for k in required})
    if (
        not isinstance(mapping, dict)
        or set(mapping) != set(required)
        or not all(c in view["columns"] for c in mapping.values())
        or len(set(mapping.values())) != len(required)
    ):
        raise ValueError(
            f"{view['label']} · 请逐列绑定规则的业务键、检查列和条件列，物理列不得缺失、重复或超出授权范围"
        )
    if any(k != v for k, v in mapping.items()) and pin.get("confirmed") is not True:
        raise ValueError(
            f"{view['label']} · 请确认制度列与物理列的含义、单位、码值和日期格式一致"
        )
    return {k: mapping[k] for k in required}


def trace(book, rid):
    if not book:
        return ""
    item = next((i for i in book["clauses"] if i["id"] == rid), {})
    return " · ".join(
        str(v)
        for v in (
            book["reference"],
            "R" + str(book["revision"]),
            item.get("article"),
            item.get("item"),
            item.get("ref"),
            "第" + str(item["page"]) + "页" if item.get("page") else "",
            "第" + str(item["line"]) + "行" if item.get("line") else "",
        )
        if v
    )
