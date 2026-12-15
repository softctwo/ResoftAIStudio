"""Batch-to-batch retest of a complete, already confirmed summary.

Only the batch code changes. Distinguish missing groups from numeric zero,
and compute rate differences from counts even when both displayed rates round
to the same value.
"""

from decimal import Decimal, localcontext

from . import dbx_connector as cx, mart_follow, mart_query as query


def eligible(view, plan, answer):
    batch = view["scope"]["batch"]
    return (
        plan["operation"] in mart_follow.SUPPORTED | {"distinct", "max", "min"}
        and not any(plan.get(k) for k in ("control", "recheck", "exception"))
        and not answer["truncated"]
        and batch not in [*plan["groups"], plan["field"]]
        and all(f["field"] != batch for f in plan["filters"])
    )


def _index(rows, width):
    result = {tuple(row[:width]): row[width:] for row in rows}
    if len(result) != len(rows):
        raise ValueError("复查分组不唯一，请先核对原查询口径")
    return result


def _delta(old, new, kind, i):
    if old is None or new is None:
        return None
    if kind in query.RATES and i == 2:
        # The denominator and hits precede the displayed percentage.
        a, b = (int(x) for x in old[:2])
        c, d = (int(x) for x in new[:2])
        change = Decimal((d * a - b * c) * 100) / (a * c)
        rounded = change.quantize(Decimal("0.000001"))
        if change and not rounded:
            return ("增加" if change > 0 else "减少") + "不足 0.000001 个百分点"
        value = format(rounded, "f").rstrip("0").rstrip(".")
        return value + " 个百分点"
    diff = Decimal(new[i]) - Decimal(old[i])
    return format(diff, "f")


def compare(before, after):
    old, new = before["receipt"]["facts"], after["receipt"]["facts"]
    old_scope, new_scope = old["scope"], new["scope"]
    if (
        not old["eligible"]
        or old["id"] != new["previous"]
        or new["step"] != "换批复查"
        or old["contract"] != new["contract"]
        or old_scope["batch"] == new_scope["batch"]
        or before["headers"] != after["headers"]
    ):
        raise ValueError("复查须沿用同一报告日、机构、视图和查询口径，仅更换批次")
    if new["truncated"]:
        raise ValueError(
            "复查结果超过展示上限，不能按部分分组比对。请缩小查询范围后重试"
        )
    width = len(old["groups"])
    metrics = before["headers"][width:]
    first, second = (_index(p["rows"], width) for p in (before, after))
    totals = {"仅原批次": 0, "仅复查批次": 0, "有变化": 0, "无变化": 0}
    items = []
    with localcontext() as ctx:
        ctx.prec = 72
        # Preserve NULL, empty strings, whitespace and literal codes as distinct keys.
        for group in dict.fromkeys([*first, *second]):
            a, b = first.get(group), second.get(group)
            changes = [_delta(a, b, old["kind"], i) for i in range(len(metrics))]
            if a is None:
                state = "仅复查批次"
            elif b is None:
                state = "仅原批次"
            # Counts determine the ratio, so never parse formatted percent cells.
            elif any(
                Decimal(x) != Decimal(y) for x, y in zip(a, b) if not x.endswith("%")
            ):
                state = "有变化"
            else:
                state = "无变化"
            totals[state] += 1
            items.append(
                dict(group=list(group), state=state, before=a, after=b, changes=changes)
            )
    items.sort(key=lambda x: x["state"] == "无变化")
    return dict(
        original=old_scope["batch"],
        batch=new_scope["batch"],
        groups=old["groups"],
        metrics=metrics,
        totals=totals,
        rows=items,
        digest=cx.digest(items),
        empty=not old["filtered"] or not new["filtered"] or not items,
    )
