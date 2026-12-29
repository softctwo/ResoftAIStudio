"""把已编译的 Mapping 计划渲染成可审阅的目标库表达式。作者：张彦龙

只接受编译器给出的字段、常量和码表，不把工作簿文本当作 SQL 片段。
方言差异统一走 sql_dialect。
"""

from __future__ import annotations

import re

from . import mapping_engine as engine
from . import sql_dialect as sql

DIALECTS = sql.DIALECTS
CENTS = re.compile(r"^-?[0-9]{1,18}$")
DAY8 = re.compile(r"^[0-9]{8}$")


def require_dialect(name):
    return sql.require(name)


def ident(name):
    if not engine._IDENT.fullmatch(name or ""):
        raise ValueError("请先核实字段物理名称")
    return name


def quote_ident(dialect, name):
    sql.require(dialect)
    text = ident(name)
    if dialect in sql.BACKTICK:
        return "`" + text.replace("`", "``") + "`"
    return '"' + text.replace('"', '""') + '"'


def literal(dialect, value):
    return sql.literal(dialect, value)


def comment(text):
    cleaned = re.sub(r"[\r\n]+", " ", str(text)).replace("*/", "* /")
    return "/* " + cleaned[:240] + " */"


def column(dialect, alias, name):
    return alias + "." + quote_ident(dialect, name)


def blank(dialect, expr):
    sql.require(dialect)
    if dialect in ("oracle", "dameng"):
        return f"({expr} IS NULL OR TRIM({expr}) IS NULL)"
    if dialect in ("mysql", "hive"):
        return f"({expr} IS NULL OR TRIM({expr}) = '')"
    return f"({expr} IS NULL OR TRIM({expr}, ' ') = '')"


def _digits(dialect, expr):
    return (
        f"(CASE WHEN {sql.substr(dialect, expr, 1, 1)} = '-' THEN "
        f"{sql.substr(dialect, expr, 2)} ELSE {expr} END)"
    )


def cents(dialect, expr):
    sql.require(dialect)
    kind = sql.family(dialect)
    if dialect == "sqlite":
        digits = _digits(dialect, expr)
        valid = (
            f"({digits} <> '' AND {digits} NOT GLOB '*[^0-9]*' AND LENGTH({digits}) <= 18 "
            f"AND LENGTH({expr}) <= 19)"
        )
        amount = (
            f"PRINTF('%s%d.%02d', CASE WHEN CAST({expr} AS INTEGER) < 0 THEN '-' ELSE '' END, "
            f"ABS(CAST({expr} AS INTEGER) / 100), ABS(CAST({expr} AS INTEGER) % 100))"
        )
    elif kind == "postgres":
        valid = f"{expr} ~ '^-?[0-9]{{1,18}}$'"
        amount = f"(({expr}::numeric * 0.01)::numeric(20,2))::text"
    elif kind == "oracle":
        valid = f"REGEXP_LIKE({expr}, '^-?[0-9]{{1,18}}$')"
        amount = f"TO_CHAR(TO_NUMBER({expr}) / 100, 'FM99999999999999999' || '0.00')"
    elif dialect == "db2":
        valid = f"REGEXP_LIKE({expr}, '^-?[0-9]{{1,18}}$')"
        amount = f"CAST(CAST(CAST({expr} AS DECIMAL(20,0)) / 100 AS DECIMAL(20,2)) AS VARCHAR(32))"
    elif dialect == "hive":
        valid = f"{expr} RLIKE '^-?[0-9]{{1,18}}$'"
        amount = f"CAST(CAST(CAST({expr} AS DECIMAL(20,0)) / 100 AS DECIMAL(20,2)) AS STRING)"
    else:
        valid = f"{expr} REGEXP '^-?[0-9]{{1,18}}$'"
        amount = f"CAST(CAST(CAST({expr} AS DECIMAL(20,0)) / 100 AS DECIMAL(20,2)) AS CHAR)"
    return f"CASE WHEN {expr} IS NULL THEN NULL WHEN {valid} THEN {amount} END"


def date8(dialect, expr):
    sql.require(dialect)
    dashed = sql.concat(
        dialect,
        sql.substr(dialect, expr, 1, 4),
        sql.literal(dialect, "-"),
        sql.substr(dialect, expr, 5, 2),
        sql.literal(dialect, "-"),
        sql.substr(dialect, expr, 7, 2),
    )
    if dialect == "sqlite":
        valid = (
            f"(LENGTH({expr}) = 8 AND {expr} NOT GLOB '*[^0-9]*' "
            f"AND DATE({dashed}) = {dashed})"
        )
    elif dialect == "postgres":
        valid = f"({expr} ~ '^[0-9]{{8}}$' AND pg_input_is_valid({dashed}, 'date'))"
    elif dialect == "gauss":
        valid = (
            f"({expr} ~ '^[0-9]{{8}}$' AND {dashed} = "
            f"TO_CHAR(TO_DATE({expr}, 'YYYYMMDD'), 'YYYY-MM-DD'))"
        )
    elif dialect in ("oracle", "dameng"):
        valid = (
            f"(REGEXP_LIKE({expr}, '^[0-9]{{8}}$') AND "
            f"{dashed} = TO_CHAR(TO_DATE({expr} DEFAULT NULL ON CONVERSION ERROR, 'YYYYMMDD'), 'YYYY-MM-DD'))"
        )
        if dialect == "dameng":
            valid = (
                f"(REGEXP_LIKE({expr}, '^[0-9]{{8}}$') AND "
                f"{dashed} = TO_CHAR(TO_DATE({expr}, 'YYYYMMDD'), 'YYYY-MM-DD'))"
            )
    elif dialect == "db2":
        valid = (
            f"(REGEXP_LIKE({expr}, '^[0-9]{{8}}$') AND "
            f"{dashed} = VARCHAR_FORMAT(TO_DATE({expr}, 'YYYYMMDD'), 'YYYY-MM-DD'))"
        )
    elif dialect == "hive":
        valid = f"({expr} RLIKE '^[0-9]{{8}}$' AND FROM_UNIXTIME(UNIX_TIMESTAMP({expr}, 'yyyyMMdd'), 'yyyy-MM-dd') IS NOT NULL)"
        dashed = f"FROM_UNIXTIME(UNIX_TIMESTAMP({expr}, 'yyyyMMdd'), 'yyyy-MM-dd')"
    else:
        valid = f"({expr} REGEXP '^[0-9]{{8}}$' AND STR_TO_DATE({expr}, '%Y%m%d') IS NOT NULL)"
        dashed = f"DATE_FORMAT(STR_TO_DATE({expr}, '%Y%m%d'), '%Y-%m-%d')"
    return f"CASE WHEN {expr} IS NULL THEN NULL WHEN {valid} THEN {dashed} END"


def as_integer(dialect, text):
    quoted = literal(dialect, text)
    if dialect in ("oracle", "dameng"):
        return f"TO_NUMBER({quoted})"
    if dialect == "mysql":
        return f"CAST({quoted} AS SIGNED)"
    if dialect == "hive":
        return f"CAST({quoted} AS BIGINT)"
    if dialect in ("postgres", "gauss"):
        return f"CAST({quoted} AS integer)"
    if dialect == "db2":
        return f"CAST({quoted} AS INTEGER)"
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
        if dialect in ("postgres", "gauss"):
            return "TO_CHAR(CAST(" + literal(dialect, report_day) + " AS date), " + (
                "'YYYY-MM-DD'" if date else "'YYYYMMDD'"
            ) + ")"
        if dialect in ("oracle", "dameng"):
            return "TO_CHAR(TO_DATE(" + literal(dialect, report_day) + ", 'YYYY-MM-DD'), " + (
                "'YYYY-MM-DD'" if date else "'YYYYMMDD'"
            ) + ")"
        if dialect == "db2":
            return "VARCHAR_FORMAT(TO_DATE(" + literal(dialect, report_day) + ", 'YYYY-MM-DD'), " + (
                "'YYYY-MM-DD'" if date else "'YYYYMMDD'"
            ) + ")"
        if dialect == "hive":
            return "FROM_UNIXTIME(UNIX_TIMESTAMP(" + literal(dialect, report_day) + ", 'yyyy-MM-dd'), " + (
                "'yyyy-MM-dd'" if date else "'yyyyMMdd'"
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
        value = f"TRIM({source})" if dialect in ("oracle", "dameng", "mysql", "hive") else f"TRIM({source}, ' ')"
    elif op == "UPPER":
        value = f"UPPER({source})"
    elif op == "LOWER":
        value = f"LOWER({source})"
    elif op == "CENTS":
        value = cents(dialect, source)
    elif op == "DATE8":
        value = date8(dialect, source)
    elif op == "SUBSTR":
        span = engine.parse_span(field.constant or "")
        if not span:
            raise ValueError(f"字段映射 第 {field.row} 行的截取缺少起点和长度")
        value = sql.substr(dialect, source, span[0], span[1])
    elif op == "CONCAT":
        if field.fallback:
            other = related
        elif engine._safe_suffix(field.constant or ""):
            other = literal(dialect, field.constant)
        else:
            raise ValueError(f"字段映射 第 {field.row} 行的拼接缺少后缀或同表字段")
        if not other:
            raise ValueError(f"字段映射 第 {field.row} 行的拼接缺少后缀或同表字段")
        # Oracle / 达梦的 || 在一侧非空时会把 NULL 当成空串，须与联调口径一样让任一侧为空则结果为空。
        missing = f"{source} IS NULL" if not field.fallback else f"{source} IS NULL OR {other} IS NULL"
        value = f"CASE WHEN {missing} THEN NULL ELSE {sql.concat(dialect, source, other)} END"
    else:
        raise ValueError(f"字段映射 第 {field.row} 行的规则尚未纳入目标库作业")
    if engine.uses_default(field) and op != "DICT":
        value = f"CASE WHEN {source} IS NULL THEN {literal(dialect, field.constant)} ELSE {value} END"
    return value
