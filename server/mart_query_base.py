"""问数共用的操作词汇、角色绑定和金额文本。作者：张彦龙"""

from __future__ import annotations

from decimal import Decimal
import operator
import re

from . import dbx_connector as cx, mart_agent
from .workbench import checked

OPS = {
    "count": "笔数",
    "sum": "合计",
    "avg": "平均值",
    "max": "最大值",
    "min": "最小值",
    "detail": "明细",
    "empty": "空值",
    "filled": "非空明细",
    "filledCount": "已填笔数",
    "filledRate": "已填率",
    "duplicate": "重复值",
    "nullRate": "空值率",
    "badAmount": "格式异常笔数（含空值）",
    "nullCount": "空值笔数",
    "top": "最高",
    "bottom": "最低",
    "distinct": "不重复值数",
}
RANK = {"top", "bottom"}
PRESENCE = {"nullRate", "nullCount", "filledRate", "filledCount"}
RATES = {"nullRate", "filledRate"}
DETAILS = {"detail", "empty", "filled"}
TOTALS = {"sum", "avg"}
AMOUNT_CHECKS = TOTALS | {"badAmount"}
MATH = TOTALS | {"max", "min"} | RANK
CMP = {
    ">": operator.gt,
    "<": operator.lt,
    ">=": operator.ge,
    "<=": operator.le,
    "=": operator.eq,
    "!=": operator.ne,
}

VALID_AMOUNT = re.compile(r"-?[0-9]{1,26}(?:\.[0-9]{1,12})?")


def with_binding(view, raw):
    """Use the same semantics as the in-progress contract, without expanding the physical projection."""
    if raw is None:
        return view
    if (
        not isinstance(raw, dict)
        or raw.keys() != {"fields", "unit"}
        or not isinstance(raw.get("fields"), dict)
        or checked(raw.get("unit"), 8) not in cx.UNITS
    ):
        raise ValueError("请检查联测中的字段和金额单位")
    fields = raw["fields"]
    if (
        set(fields) - set(mart_agent.ROLES)
        or any(
            c not in view["columns"] or c in view["scope"].values()
            for c in fields.values()
        )
        or len(set(fields.values())) != len(fields)
    ):
        raise ValueError("问数角色必须对应不同的已授权业务列")
    return view | {"fields": fields, "unit": raw["unit"].strip(), "bound": True}


def roles(view):
    return view["scope"] | (
        view["fields"] if view.get("bound") else mart_agent.hints(view)["fields"]
    )


def amount(value):
    if not isinstance(value, str) or not VALID_AMOUNT.fullmatch(value):
        raise ValueError("金额须为十进制文本，整数最多 26 位、小数最多 12 位")
    return Decimal(value)


def money(value):
    return format(value, "f")


def conditions(data):
    # Existing in-flight permits may still carry the first-generation format.
    if "filters" in data:
        return data["filters"]
    if not data.get("filterField"):
        return []
    return [
        dict(
            field=data["filterField"],
            operator=data["operator"],
            operand=data["operand"],
        )
    ]


