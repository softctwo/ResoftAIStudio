"""Exact scaled-integer arithmetic for independent streams. SQLite receives only text amounts."""

from __future__ import annotations
import re

from . import mapping_engine as engine

# Up to 12 fractional input digits plus a unit shift of up to ten.
PLACES = 22
NUMBER = re.compile(r"(-?)([0-9]{1,38})(?:\.([0-9]{1,12}))?")


def invalid(term, value):
    if value is None or not (m := NUMBER.fullmatch(value)):
        return "组成金额缺失或格式无效"
    frac = m[3] or ""
    if term["family"] == "int" and frac:
        return "整型组成金额含小数"
    if term["family"] == "decimal" and term["size"]:
        if len(m[2].lstrip("0")) > term["size"] - term["scale"] or len(frac) > term["scale"]:
            return "组成金额超过源字段精度"
    return ""


def amount(raw, shift, sign):
    if raw is None:
        return None
    m = NUMBER.fullmatch(raw)
    if not m:
        raise ValueError("无效金额")
    frac = m[3] or ""
    v = int(m[1] + m[2] + frac) * sign * 10 ** (PLACES + shift - len(frac))
    return str(v)


def display(value, scale=0):
    """Pad to requested scale without rounding or discarding nonzero fractional digits."""
    if value is None:
        return None
    v = int(value)
    whole, frac = divmod(abs(v), 10**PLACES)
    digits = str(frac).zfill(PLACES).rstrip("0").ljust(scale, "0")
    return ("-" if v < 0 else "") + str(whole) + ("." + digits if digits else "")


class Total:
    def __init__(self):
        self.total = 0

    def step(self, v):
        self.total += int(v)

    def finalize(self):
        return str(self.total)


def combine(scale, *values):
    return None if any(v is None for v in values) else display(sum(int(v) for v in values), scale)


def register(db):
    db.create_aggregate("RP_TOTAL", 1, Total)
    db.create_function("RP_VALUE", 3, amount, deterministic=True)
    db.create_function("RP_COMBINE", -1, combine, deterministic=True)


def expr(t, ref="s"):
    name = "'1'" if t["op"] == "计数" else f'{ref}."{t["column"]}"'
    return f"RP_VALUE({name}, {t['shift']}, {t['sign']})"


def value_expr(field):
    pieces = []
    for t in field.parts:
        alias = f"j{t['lane']}" if t["lane"] else "s"
        part = f'{alias}."__rp_part_{t["index"]}"'
        if t["zero"]:
            part = f"COALESCE({part}, '0')"
        pieces.append(part)
    return f"RP_COMBINE({field.target_type.scale or 0}, {', '.join(pieces)})"


def token(i):
    return f'"__rp_keep_{i}"'


def filters(i, s):
    clause = (" WHERE " + s["where"]) if s["where"] else ""
    return f'CREATE TEMP TABLE {token(i)} AS SELECT * FROM "{s["table"]}" AS s{clause}'


def grouping(i, s, terms):
    detail = s["role"] == "明细"
    group = ", ".join(f's."{key}"' for key in s["right"])
    if detail:
        fields = ['MIN(s."__rp_line") AS "__rp_line"', group]
    else:
        fields = ["s.*"]
    for t in terms:
        if t["lane"] != i:
            continue
        value = expr(t)
        if detail:
            value = "RP_TOTAL(" + value + ")"
        fields.append(value + f' AS "__rp_part_{t["index"]}"')
    cols = ",\n  ".join(fields)
    return f'CREATE TEMP TABLE "__rp_grain_{i}" AS\nSELECT {cols}\nFROM {token(i)} AS s' + (
        "\nGROUP BY " + group if detail else ""
    )


def render(plan, spec):
    names = (
        {s["key"] for s in spec["lanes"]}
        | {f"__rp_grain_{i}" for i in range(len(spec["lanes"]))}
        | {f"__rp_keep_{i}" for i in range(len(spec["lanes"]))}
    )
    name = plan.fields[0].table
    while name.casefold() in names:
        name = "_" + name
    prefix = [
        "-- 组合取数 · SQLite 与离线工程内置十进制函数，先逐路过滤、防重及核对覆盖。",
        "-- RP_VALUE 换算为 22 位定标整数文本，RP_TOTAL 精确求和，RP_COMBINE 按目标精度还原。",
    ]
    statements = []
    for i, s in enumerate(spec["lanes"]):
        prefix.append(f"-- {s['table']} · {s['role']} · {s['system']} / {s['physical']}")
        statements.extend([filters(i, s), grouping(i, s, spec["terms"])])
    statements.append(f'CREATE TEMP TABLE "{name}" AS\n' + engine.select_sql(plan))
    return "\n".join(prefix) + "\n" + ";\n\n".join(statements) + ";"
