"""核对两场主表过滤条件能否命中同一行。

过滤条件沿用联调已支持的精确文本比较。重叠样例只使用条件里已写出的字面量、
报告日、空值，或标明取值不在这些字面量中。不编造业务代码。
"""

from __future__ import annotations

from contextlib import closing
import sqlite3

from .predicate_audit import Filter, _domain, accepted, dates


def _shown(value, other):
    if value is None:
        return "空"
    if other:
        return "其他取值"
    return value


def pair(left_raw, right_raw, table, day):
    try:
        left = Filter(left_raw, table)
        right = Filter(right_raw, table)
    except ValueError:
        return dict(exclusive=False, reason="过滤条件无法按精确文本比较核对，互斥未证明", sample=[])
    if not left_raw and not right_raw:
        return dict(exclusive=False, reason="两场均未设过滤，任意主表行都可能同时落入", sample=[])
    names = left.names | right.names
    keys = list(names)
    with closing(sqlite3.connect(":memory:")) as db:
        for date in dates(left, right, day):
            chosen = {}
            blocked = False
            for key in keys:
                left_terms = left.express(key, date)
                right_terms = right.express(key, date)
                domain, other = _domain(left_terms, right_terms)
                hits = [
                    value
                    for value in domain
                    if accepted(left_terms, value) and accepted(right_terms, value)
                ]
                if not hits:
                    blocked = True
                    break
                chosen[key] = (hits[0], hits[0] == other)
            if blocked:
                continue
            values = {key: value for key, (value, _) in chosen.items()}
            if left.execute(db, values, date) and right.execute(db, values, date):
                sample = [
                    dict(field=names[key], value=_shown(value, other))
                    for key, (value, other) in chosen.items()
                ]
                return dict(
                    exclusive=False,
                    reason="存在可同时命中两场的主表行",
                    sample=sample,
                    day=date,
                )
            return dict(exclusive=False, reason="范围样例与实际筛选结果无法相互印证，互斥未证明", sample=[])
    return dict(exclusive=True, reason="", sample=[])


def review(scenes, day):
    groups = {}
    overlaps = []
    for scene in scenes:
        system = (scene.get("system") or "").strip()
        table = (scene.get("table") or "").strip()
        if not system or not table:
            overlaps.append(
                dict(
                    left=scene["id"],
                    right=scene["id"],
                    system=system,
                    table=table,
                    reason="主表系统或表名未明确，互斥未证明",
                    sample=[],
                )
            )
            continue
        groups.setdefault((system.casefold(), table.casefold()), []).append(scene)
    for siblings in groups.values():
        for index, left in enumerate(siblings):
            for right in siblings[index + 1 :]:
                found = pair(left["where"], right["where"], left["table"], day)
                if found["exclusive"]:
                    continue
                overlaps.append(
                    dict(
                        left=left["id"],
                        right=right["id"],
                        system=left["system"],
                        table=left["table"],
                        reason=found["reason"],
                        sample=found["sample"],
                    )
                )
    return dict(exclusive=not overlaps, overlaps=overlaps)


def describe(item):
    sample = "，".join(f"{part['field']}={part['value']}" for part in item["sample"])
    text = f"{item['left']} 与 {item['right']} 共用 {item['system']}/{item['table']}，{item['reason']}"
    if sample:
        text += "。重叠样例：" + sample
    return text
