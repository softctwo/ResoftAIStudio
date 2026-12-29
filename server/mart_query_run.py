"""问数计划的只读取数、汇总和结果格式化。作者：张彦龙"""

from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal, localcontext
import re

from . import dbx_connector as cx
from .mart_query_base import (
    AMOUNT_CHECKS,
    DETAILS,
    MATH,
    OPS,
    PRESENCE,
    RANK,
    RATES,
    TOTALS,
    VALID_AMOUNT,
    CMP,
    amount,
    conditions,
    money,
    roles,
)


def _rate(empty, total):
    rate = Decimal(empty) * 100 / total
    rounded = rate.quantize(Decimal("0.01"))
    # Keep a real endpoint distinct from a small but nonzero population.
    if 0 < empty < total and rounded in (0, 100):
        finer = rate.quantize(Decimal("0.000001"))
        if finer == 0:
            return "<0.000001%"
        if finer == 100:
            return ">99.999999%"
        return money(finer).rstrip("0") + "%"
    return money(rounded) + "%"


def _presence_headers(target, kind, groups):
    count = "已填笔数" if kind.startswith("filled") else "空值笔数"
    head = [*groups, "总笔数", target + " " + count]
    if kind in RATES or kind == "distinct":
        head.append(target + " " + OPS[kind])
    return head


def _presence_row(kind, key, total, blanks):
    hits = total - blanks if kind.startswith("filled") else blanks
    result = [*key, str(total), str(hits)]
    if kind in RATES:
        result.append(_rate(hits, total))
    return result


def _rollup(rows, view, kind, target, groups):
    """Fold database groups across authorized organizations, retaining the original scale."""
    monetary = kind in TOTALS
    cells = defaultdict(lambda: [0, 0])
    head = [*groups, "笔数"]
    if monetary:
        head.append(f"{target} {OPS[kind]}（{view['unit']}）")
        fields = roles(view)
        protected = [fields["currency"]]
        if view["layer"] == "report":
            protected.append(fields["key"])
    elif kind == "badAmount":
        head = [*groups, "总笔数", target + " 格式异常笔数"]
    elif target:
        head = _presence_headers(target, kind, groups)
    for row in rows:
        key = tuple(row[c] for c in groups)
        if monetary and any(not (row[c] or "").strip() for c in protected):
            raise ValueError("币种或指标代码为空，无法合并计算，请先查空值")
        v = cells[key]
        v[0] += row["#rows"]
        v[1] += row["#amount"] if monetary else row.get("#empty", 0)
    if not groups and not rows and not target:
        cells[()] = [0, 0]
    out = []
    for key, (total, metric) in cells.items():
        record = [*key, str(total)]
        if monetary:
            if kind == "avg":
                metric = (metric / total).quantize(Decimal("0.000001"))
            record.append(money(metric))
        elif kind in PRESENCE:
            record = _presence_row(kind, key, total, metric)
        elif target:
            record.append(str(metric))
        out.append(record)
    out.sort(key=_sort)
    return head, out


def _summary(profile, view, bounds, plan):
    groups, target, kind = plan["groups"], plan["field"], plan["operation"]
    rows = cx.counts(
        profile,
        view,
        bounds,
        plan["columns"],
        exact=plan.get("exact", ()),
        blank=target if kind not in AMOUNT_CHECKS else "",
        money=target if kind in AMOUNT_CHECKS else "",
        audit=kind == "badAmount",
    )
    scanned = sum(row["#rows"] for row in rows)
    with localcontext() as ctx:
        # Up to 26 integer digits + 12 fractional digits and 16 count digits.
        ctx.prec = 62
        head, out = _rollup(rows, view, kind, target, groups)
        control = plan.get("control")
        if control:
            # Recompute from all partial sums, never just the displayed page
            # or the rounded subgroup averages.
            _, parent = _rollup(rows, view, kind, target, control["groups"])
            if len(parent) != 1 or cx.digest(parent[0]) != control["rowDigest"]:
                raise ValueError(
                    "细分数据与原分组的笔数或统计结果不符，已停止展示。请重新查询汇总"
                )
    return dict(
        scanned=scanned,
        filtered=scanned,
        ignored=0,
        total=len(out),
        headers=head,
        rows=out[: plan["limit"]],
        truncated=len(out) > plan["limit"],
        digest=cx.digest(out),
        average=kind == "avg",
        transferred=len(rows),
    )


def _sort(row):
    return tuple((v is None, str(v)) for v in row)


def _problem(value):
    if value is None or not value.strip():
        return "缺少金额"
    if value != value.strip():
        return "首尾含空白"
    if "," in value or "，" in value:
        return "含分隔符"
    if not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", value):
        return "非十进制文本"
    if len(value.lstrip("-").partition(".")[0]) > 26:
        return "整数超过 26 位"
    return "小数超过 12 位"


def _exceptions(profile, view, bounds, plan):
    """Verify the original denominator and all flagged rows in a single snapshot."""
    control, check = plan["control"], plan["exception"]
    groups, field = control["groups"], check["field"]
    rows = cx.exceptions(
        profile, view, bounds, plan["columns"], check, exact=plan["exact"]
    )
    if not rows:
        if check["check"] == "present":
            raise ValueError("本次未查到已填明细，请重新查询汇总")
        raise ValueError("本次未检出原异常，请重新查询汇总")
    baseline = [rows[0][c] for c in groups]
    total = control["count"]
    fmt = check["check"] == "format"
    filled = check["check"] == "present"
    if filled != control["operation"].startswith("filled"):
        raise ValueError("原条件已失效，请重新查询")
    label = "已填明细" if filled else "异常明细"
    for row in rows:
        value = row[field]
        ok = (
            VALID_AMOUNT.fullmatch(value or "")
            if fmt
            else (value or "").strip(" \t\r\n")
        )
        if (
            bool(ok) != filled
            or row["#population"] != str(total)
            or baseline != [row[c] for c in groups]
        ):
            raise ValueError(f"{label}与原分组的范围或笔数不符，请重新查询汇总")
    observed = [*baseline, str(total), str(len(rows))]
    if control["operation"] in RATES:
        observed.append(_rate(len(rows), total))
    if cx.digest(observed) != control["rowDigest"]:
        raise ValueError(f"{label}与原分组的统计结果不符，请重新查询汇总")
    answer = _format(
        view,
        plan,
        rows,
        dict(scanned=total, filtered=len(rows), ignored=0, transferred=len(rows)),
    )
    if fmt:
        # The reason explains the original value and never changes it.
        idx = answer["headers"].index(field)
        answer["headers"].append("格式问题")
        for item in answer["rows"]:
            item.append(_problem(item[idx]))
    return answer


def execute(profile, view, bounds, plan):
    if plan.get("exception"):
        return _exceptions(profile, view, bounds, plan)
    if plan["aggregate"]:
        return _summary(profile, view, bounds, plan)
    records = cx.read(
        profile, view, bounds, plan["columns"], exact=plan.get("exact", ())
    )
    filters = conditions(plan)
    role = roles(view)
    stats = dict(scanned=len(records), filtered=0, ignored=0)
    with localcontext() as ctx:
        ctx.prec = 55
        if filters:
            predicates = []
            for item in filters:
                column = item["field"]
                numeric = column == role.get("value")
                val = amount(item["operand"]) if numeric else item["operand"]
                predicates.append((column, CMP[item["operator"]], numeric, val))
            # Apply code restrictions before numeric comparisons so irrelevant
            # rows with bad amounts cannot change the answer or selection order.
            predicates.sort(key=lambda item: item[2])
            selected = []
            for row in records:
                for column, cmp, numeric, val in predicates:
                    if row[column] is None:
                        stats["ignored"] += 1
                        break
                    if not cmp(amount(row[column]) if numeric else row[column], val):
                        break
                else:
                    selected.append(row)
            records = selected
        stats["filtered"] = len(records)
        # Recompute the same group before returning any rows. A match
        # certifies the measured controls only, never a frozen DB snapshot.
        control = plan.get("control")
        if control:
            check = _format(view, control, records, dict(ignored=0))
            if (
                check["total"] != 1
                or cx.digest(check["rows"][0]) != control["rowDigest"]
            ):
                raise ValueError(
                    "当前明细与原分组的笔数或统计结果不符，已停止展示。请重新查询汇总"
                )
        return _format(view, plan, records, stats)


def _format(view, plan, records, stats):
    groups = plan["groups"]
    target = plan["field"]
    kind = plan["operation"]
    role = roles(view)
    out = []
    if kind in DETAILS:
        head = [*plan["columns"]]
        out = [
            [r[k] for k in head]
            for r in records
            if kind == "detail"
            or bool((r[target] or "").strip(" \t\r\n")) == (kind == "filled")
        ]
    elif kind in PRESENCE | {"distinct"}:
        head = _presence_headers(target, kind, groups)
        cells = defaultdict(list)
        for row in records:
            cells[tuple(row[c] for c in groups)].append(row[target])
        for key, values in cells.items():
            nonempty = [x for x in values if x and x.strip(" \t\r\n")]
            empty = len(values) - len(nonempty)
            row = _presence_row(kind, key, len(values), empty)
            if kind == "distinct":
                row.append(str(len(set(nonempty))))
            out.append(row)
    elif kind == "duplicate":
        head = [*groups, target, "重复笔数"]
        counts = Counter()
        for r in records:
            if not (r[target] or "").strip():
                stats["ignored"] += 1
                continue
            counts[tuple(r[c] for c in head[:-1])] += 1
        out = [[*key, str(n)] for key, n in counts.items() if n > 1]
    else:
        head = [*groups, "笔数"]
        if kind in MATH:
            head.append(f"{target} {OPS[kind]}（{view['unit']}）")
        by = defaultdict(list)
        for row in records:
            key = tuple(row[c] for c in groups)
            if kind in MATH and any(
                not (row[role[c]] or "").strip()
                for c in (
                    ("currency", "key") if view["layer"] == "report" else ("currency",)
                )
            ):
                raise ValueError("币种或指标代码为空，无法合并计算，请先查空值")
            if kind in RANK:
                by[key].append((amount(row[target]), [row[c] for c in plan["columns"]]))
            else:
                by[key].append(1 if kind == "count" else amount(row[target]))
        if not by and not groups and kind == "count":
            by[()] = []
        if kind in RANK:
            head = [
                *groups,
                "组内序号",
                *(c for c in plan["columns"] if c not in groups),
            ]
        for key, values in sorted(by.items(), key=lambda item: _sort(item[0])):
            if kind in RANK:
                values.sort(
                    key=lambda item: (
                        -item[0] if kind == "top" else item[0],
                        _sort(item[1]),
                    )
                )
                for i, (_, row) in enumerate(values[: plan["perGroup"]], 1):
                    out.append(
                        [
                            *key,
                            str(i),
                            *(
                                v
                                for c, v in zip(plan["columns"], row, strict=True)
                                if c not in groups
                            ),
                        ]
                    )
                continue
            result = [*key, str(len(values))]
            if kind in MATH:
                number = {"sum": sum, "max": max, "min": min, "avg": sum}[kind](values)
                if kind == "avg":
                    number = (number / len(values)).quantize(Decimal("0.000001"))
                result.append(money(number))
            out.append(result)
    if kind not in RANK:
        out.sort(key=_sort)
    return dict(
        **stats,
        total=len(out),
        headers=head,
        rows=out[: plan["limit"]],
        truncated=len(out) > plan["limit"],
        digest=cx.digest(out),
        average=kind == "avg",
    )
