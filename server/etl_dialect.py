"""把已编译的 Mapping 计划渲染成可审阅的目标库表达式。作者：张彦龙

只接受编译器给出的字段、常量和码表，不把工作簿文本当作 SQL 片段。
"""

from __future__ import annotations

import re

from . import mapping_engine as engine

DIALECTS = {
    "sqlite": "SQLite 3.37+",
    "postgres": "PostgreSQL 16+",
    "oracle": "Oracle 19c",
    "mysql": "MySQL 8",
}
CENTS = re.compile(r"^-?[0-9]{1,18}$")
DAY8 = re.compile(r"^[0-9]{8}$")


def require_dialect(name):
    if name not in DIALECTS:
        raise ValueError("请选择 SQLite、PostgreSQL、Oracle 或 MySQL")
    return name


def ident(name):
    if not engine._IDENT.fullmatch(name or ""):
        raise ValueError("请先核实字段物理名称")
    return name


def quote_ident(dialect, name):
    text = ident(name)
    if dialect == "mysql":
        return "`" + text.replace("`", "``") + "`"
    return '"' + text.replace('"', '""') + '"'


def literal(dialect, value):
    if value is None:
        return "NULL"
    text = str(value)
    if "\x00" in text:
        raise ValueError("作业文本不能包含 NUL 字符")
    quoted = "'" + text.replace("'", "''") + "'"
    if dialect == "mysql":
        quoted = quoted.replace("\\", "\\\\")
    return quoted


def comment(text):
    cleaned = re.sub(r"[\r\n]+", " ", str(text)).replace("*/", "* /")
    return "/* " + cleaned[:240] + " */"


def column(dialect, alias, name):
    return alias + "." + quote_ident(dialect, name)


def blank(dialect, expr):
    if dialect == "oracle":
        return f"({expr} IS NULL OR TRIM({expr}) IS NULL)"
    if dialect == "mysql":
        return f"({expr} IS NULL OR TRIM({expr}) = '')"
    return f"({expr} IS NULL OR TRIM({expr}, ' ') = '')"


def cents(dialect, expr):
    if dialect == "sqlite":
        digits = f"(CASE WHEN {expr} LIKE '-%' THEN SUBSTR({expr}, 2) ELSE {expr} END)"
        valid = (
            f"({digits} <> '' AND {digits} NOT GLOB '*[^0-9]*' AND LENGTH({digits}) <= 18 "
            f"AND LENGTH({expr}) <= 19)"
        )
        amount = (
            f"PRINTF('%s%d.%02d', CASE WHEN CAST({expr} AS INTEGER) < 0 THEN '-' ELSE '' END, "
            f"ABS(CAST({expr} AS INTEGER) / 100), ABS(CAST({expr} AS INTEGER) % 100))"
        )
    elif dialect == "postgres":
        valid = f"{expr} ~ '^-?[0-9]{{1,18}}$'"
        amount = f"(({expr}::numeric * 0.01)::numeric(20,2))::text"
    elif dialect == "oracle":
        valid = f"REGEXP_LIKE({expr}, '^-?[0-9]{{1,18}}$')"
        amount = f"TO_CHAR(TO_NUMBER({expr}) / 100, 'FM999999999999999990.00')"
    else:
        valid = f"{expr} REGEXP '^-?[0-9]{{1,18}}$'"
        amount = f"CAST(CAST(CAST({expr} AS DECIMAL(20,0)) / 100 AS DECIMAL(20,2)) AS CHAR)"
    return f"CASE WHEN {expr} IS NULL THEN NULL WHEN {valid} THEN {amount} END"


def date8(dialect, expr):
    dashed = (
        f"SUBSTR({expr},1,4) || '-' || SUBSTR({expr},5,2) || '-' || SUBSTR({expr},7,2)"
        if dialect != "mysql"
        else f"CONCAT(SUBSTR({expr},1,4), '-', SUBSTR({expr},5,2), '-', SUBSTR({expr},7,2))"
    )
    if dialect == "sqlite":
        valid = (
            f"(LENGTH({expr}) = 8 AND {expr} NOT GLOB '*[^0-9]*' "
            f"AND DATE({dashed}) = {dashed})"
        )
    elif dialect == "postgres":
        valid = f"({expr} ~ '^[0-9]{{8}}$' AND pg_input_is_valid({dashed}, 'date'))"
    elif dialect == "oracle":
        valid = (
            f"(REGEXP_LIKE({expr}, '^[0-9]{{8}}$') AND "
            f"{dashed} = TO_CHAR(TO_DATE({expr} DEFAULT NULL ON CONVERSION ERROR, 'YYYYMMDD'), 'YYYY-MM-DD'))"
        )
    else:
        valid = f"({expr} REGEXP '^[0-9]{{8}}$' AND STR_TO_DATE({expr}, '%Y%m%d') IS NOT NULL)"
        dashed = f"DATE_FORMAT(STR_TO_DATE({expr}, '%Y%m%d'), '%Y-%m-%d')"
    return f"CASE WHEN {expr} IS NULL THEN NULL WHEN {valid} THEN {dashed} END"


def as_integer(dialect, text):
    quoted = literal(dialect, text)
    if dialect == "oracle":
        return f"TO_NUMBER({quoted})"
    if dialect == "mysql":
        return f"CAST({quoted} AS SIGNED)"
    if dialect == "postgres":
        return f"CAST({quoted} AS integer)"
    return f"CAST({quoted} AS INTEGER)"


def period(dialect, field, dynamic, report_day):
    family = field.target_type.family
    date = family == "date"
    integer = family in ("int", "decimal")
    if dynamic:
        raw = report_day if date else report_day.replace("-", "")
        if integer:
            return as_integer(dialect, raw)
        if dialect == "sqlite":
            return literal(dialect, raw)
        if dialect == "postgres":
            return "TO_CHAR(CAST(" + literal(dialect, report_day) + " AS date), " + (
                "'YYYY-MM-DD'" if date else "'YYYYMMDD'"
            ) + ")"
        if dialect == "oracle":
            return "TO_CHAR(TO_DATE(" + literal(dialect, report_day) + ", 'YYYY-MM-DD'), " + (
                "'YYYY-MM-DD'" if date else "'YYYYMMDD'"
            ) + ")"
        return "DATE_FORMAT(STR_TO_DATE(" + literal(dialect, report_day) + ", '%Y-%m-%d'), " + (
            "'%Y-%m-%d'" if date else "'%Y%m%d'"
        ) + ")"
    text = field.constant or ""
    if date and len(text) == 8 and text.isdigit():
        text = f"{text[:4]}-{text[4:6]}-{text[6:]}"
    if integer:
        return as_integer(dialect, text)
    return literal(dialect, text)


def project(dialect, field, source, related, dynamic, report_day):
    op = field.op
    if op == "NULL":
        value = "NULL"
    elif op == "CONST":
        value = literal(dialect, field.constant)
    elif op == "PERIOD":
        value = period(dialect, field, dynamic, report_day)
    elif op == "COPY":
        value = source
    elif op == "COALESCE":
        value = f"COALESCE({source}, {related})"
    elif op == "DICT":
        cases = " ".join(
            f"WHEN {literal(dialect, key)} THEN {literal(dialect, item)}" for key, item in field.codes.items()
        )
        default = "NULL" if field.constant is None else literal(dialect, field.constant)
        value = f"CASE {source} {cases} ELSE {default} END"
    elif op == "TRIM":
        value = f"TRIM({source})" if dialect in ("oracle", "mysql") else f"TRIM({source}, ' ')"
    elif op == "UPPER":
        value = f"UPPER({source})"
    elif op == "LOWER":
        value = f"LOWER({source})"
    elif op == "CENTS":
        value = cents(dialect, source)
    elif op == "DATE8":
        value = date8(dialect, source)
    else:
        raise ValueError(f"字段映射 第 {field.row} 行的规则尚未纳入目标库作业")
    if engine.uses_default(field) and op != "DICT":
        value = f"CASE WHEN {source} IS NULL THEN {literal(dialect, field.constant)} ELSE {value} END"
    return value
