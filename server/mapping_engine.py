"""Compile canonical Excel Mapping rows to a bounded, replayable SQLite exercise.

Spreadsheet text is never a SQL fragment. A small grammar builds projections, and
an independent Python implementation checks each computed value and target type.
"""

import csv
import datetime
import io
import os
import re
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from . import volume_limits

_IDENT = re.compile(r"[A-Za-z_\u4e00-\u9fff][A-Za-z0-9_$#\u4e00-\u9fff]{0,63}")
_RULES = {
    "DICT": ("字典转换", "码值映射", "码值转换", "字典映射", "LOOKUP"),
    "COALESCE": ("优先级", "优先取值", "优先级取值"),
    "COPY": (
        "直取",
        "直接取值",
        "原样取值",
        "直接映射",
        "直接赋值",
        "原值映射",
        "原值",
        "直接取",
        "同源",
        "原样",
        "直传",
        "不转换",
        "DIRECT",
    ),
    "TRIM": ("去空格", "去首尾空格", "去除首尾空格", "去两端空格", "去除两端空格"),
    "UPPER": ("大写", "转大写", "转换为大写", "大写标准化"),
    "LOWER": ("小写", "转小写", "转换为小写", "小写标准化"),
    "CENTS": ("分转元", "分转换为元", "金额分转元", "分转元（保留两位小数）", "除以100", "/100"),
    "DATE8": (
        "日期转换",
        "日期格式化",
        "日期标准化",
        "YYYYMMDD转YYYY-MM-DD",
        "YYYYMMDD->YYYY-MM-DD",
        "YYYYMMDD→YYYY-MM-DD",
    ),
    "NULL": ("置空", "空值", "取空值", "空"),
    "SUBSTR": ("截取", "截取子串", "取子串", "SUBSTRING"),
    "CONCAT": ("拼接", "连接", "字符串拼接"),
}
_ALIASES = {name: op for op, names in _RULES.items() for name in (op, *names)}
_TYPES = {
    "text": "VARCHAR VARCHAR2 CHAR NCHAR NVARCHAR NVARCHAR2 TEXT STRING CLOB CHARACTER 字符 字符型 字符串 文本",
    "int": "BIGINT INTEGER INT SMALLINT TINYINT LONG INT2 INT4 INT8 整数 整型",
    "decimal": "DECIMAL NUMBER NUMERIC DEC FLOAT DOUBLE REAL 数值 数值型 金额 小数",
    "date": "DATE 日期 日期型",
    "datetime": "DATETIME TIMESTAMP 时间戳 日期时间",
    "bool": "BOOL BOOLEAN 布尔",
}
_FAMILIES = {name: family for family, names in _TYPES.items() for name in names.split()}


@dataclass(frozen=True)
class _Type:
    family: str
    size: int | None = None
    scale: int | None = None


@dataclass
class _Field:
    sheet: str
    row: int
    table: str
    target: str
    target_type: _Type
    origin: str
    source: str
    source_type: _Type
    op: str
    constant: str | None
    required: bool
    key: bool
    codes: dict
    related: str
    fallback: str
    join_key: str
    related_key: str
    alias: str = "s"
    related_alias: str = ""
    parts: list | None = None


@dataclass
class _Plan:
    fields: list[_Field]
    base: str
    joins: dict
    names: dict
    sql: str


def _parse_type(raw: str) -> _Type | None:
    spec = raw.upper().replace("（", "(").replace("）", ")").replace("，", ",")
    match = re.fullmatch(r"([A-Z0-9\u4e00-\u9fff]+)\s*(?:\(\s*(\d{1,6})\s*(?:,\s*(\d{1,2})\s*)?\))?", spec)
    if not match:
        return None
    name, size, scale = match.groups()
    family = _FAMILIES.get(name)
    if not family or (scale and family != "decimal") or (size and family in ("bool", "date")):
        return None
    if size:
        size = int(size)
        if (size == 0 and family != "datetime") or (scale and int(scale) > size):
            return None
    return _Type(family, size, int(scale or 0) if size and family == "decimal" else None)


def _safe_literal(literal):
    return (
        isinstance(literal, str)
        and len(literal) <= 128
        and literal.isprintable()
        and (not re.match(r"[=+@\-]", literal.lstrip()) or re.fullmatch(r"-\d+(?:\.\d+)?", literal))
    )


def conditional_gate(value=None):
    """条件必填门禁：默认阻断，可用 REGPILOT_CONDITIONAL_REQUIRED=warn 改为仅告警。"""
    if value is None:
        raw = os.environ.get("REGPILOT_CONDITIONAL_REQUIRED", "").strip().lower()
        value = raw or "block"
    if value not in ("block", "warn"):
        raise ValueError("条件必填门禁须为 block 或 warn")
    return value


_TRIGGER = re.compile(
    r"^([A-Za-z_\u4e00-\u9fff][A-Za-z0-9_$#\u4e00-\u9fff]{0,63})\s*=\s*(.+)$"
)
_CONDITIONAL_MARK = re.compile(r"条件必填(?:触发|豁免)?[:：]")
_EXEMPT_MARK = re.compile(r"条件必填豁免[:：]\s*(.*)$")
_TRIGGER_MARK = re.compile(r"条件必填(?:触发)?[:：]\s*(.+)$")
_SPAN = re.compile(r"^([1-9]\d{0,2})\s*[,，]\s*([1-9]\d{0,2})$")
_SUBSTR_CALL = re.compile(
    rf"(?:SUBSTR|SUBSTRING|截取)\s*\(\s*((?:{_IDENT.pattern}\.){{0,2}}{_IDENT.pattern})\s*,\s*([1-9]\d{{0,2}})\s*,\s*([1-9]\d{{0,2}})\s*\)",
    re.I,
)
_CONCAT_CALL = re.compile(
    rf"(?:CONCAT|拼接)\s*\(\s*({_IDENT.pattern})\s*,\s*(?:'((?:[^']|'')*)'|({_IDENT.pattern}))\s*\)"
    rf"|({_IDENT.pattern})\s*\|\|\s*(?:'((?:[^']|'')*)'|({_IDENT.pattern}))",
    re.I,
)


def _safe_suffix(literal):
    return (
        isinstance(literal, str)
        and 1 <= len(literal) <= 128
        and literal.isprintable()
        and not re.match(r"[=+@]", literal.lstrip())
    )


def parse_span(text):
    match = _SPAN.fullmatch((text or "").strip())
    if not match:
        return None
    start, length = int(match[1]), int(match[2])
    if start > 256 or length > 256:
        return None
    return start, length


def parse_substr(raw, column="", table="", matches=None):
    text = (raw or "").strip()
    if span := parse_span(text):
        return f"{span[0]},{span[1]}"
    match = _SUBSTR_CALL.fullmatch(text)
    if not match:
        return None
    ref, start, length = match[1], match[2], match[3]
    if matches is not None:
        if not matches(ref):
            return None
    elif column:
        allowed = {column.casefold()}
        if table:
            allowed.add(f"{table}.{column}".casefold())
            last = table.split(".")[-1]
            if last:
                allowed.add(f"{last}.{column}".casefold())
        if ref.casefold() not in allowed:
            return None
    return f"{int(start)},{int(length)}"


def parse_concat(raw, column=""):
    text = (raw or "").strip()
    match = _CONCAT_CALL.fullmatch(text)
    if not match:
        return None
    left = match[1] or match[4]
    literal = match[2] if match[1] else match[5]
    other = match[3] if match[1] else match[6]
    if column and left.casefold() != column.casefold():
        return None
    if literal is not None:
        value = literal.replace("''", "'")
        return ("lit", value) if _safe_suffix(value) else None
    if other and _IDENT.fullmatch(other) and other.casefold() != (column or "").casefold():
        return ("field", other)
    return None


def _reason_text(value):
    text = (value or "").strip()
    if not text or len(text) > 160 or not text.isprintable() or re.match(r"[=+@]", text):
        return ""
    return text


def _remark_clause(remark, pattern):
    marked = pattern.search(remark or "")
    if not marked:
        return ""
    rest = marked[1]
    nxt = _CONDITIONAL_MARK.search(rest)
    if nxt:
        rest = rest[: nxt.start()]
    return rest.strip(" \t；;，,")


def _trigger_text(value):
    text = (value or "").strip()
    match = _TRIGGER.fullmatch(text)
    if not match or not _safe_literal(match[2].strip()):
        return ""
    return match[1] + "=" + match[2].strip()


def _rule(raw, column, table, default, expression):
    if raw in ("当期日期", "报送日期", "批次日期"):
        return "PERIOD", default
    if raw.upper() in ("表达式", "EXPRESSION", "EXPR"):
        if not expression:
            return "", None
        raw = expression
    if raw.upper() in ("常量", "固定值", "常数", "CONST", "CONSTANT"):
        return ("CONST", default) if default and _safe_literal(default) else ("", None)
    if not raw:
        return "COPY", None
    compact = re.sub(r"\s+", "", raw.upper())
    if compact in _ALIASES:
        op = _ALIASES[compact]
        if op == "DICT":
            return op, default or None
        if op == "SUBSTR":
            return op, parse_substr(default) or parse_substr(expression, column, table)
        if op == "CONCAT":
            parsed = parse_concat(expression, column) if expression else None
            if parsed and parsed[0] == "lit":
                return op, parsed[1]
            return op, default or None
        return op, None
    if span := parse_substr(raw, column, table):
        return "SUBSTR", span
    if parsed := parse_concat(raw, column):
        return "CONCAT", parsed[1] if parsed[0] == "lit" else None
    if column:
        for ref in (column.upper(), f"{table}.{column}".upper()):
            if compact == ref:
                return "COPY", None
            if compact in (ref + "/100", ref + "/100.0"):
                return "CENTS", None
            for op in ("TRIM", "UPPER", "LOWER", "DATE8", "CENTS"):
                if compact == f"{op}({ref})":
                    return op, None
    const = re.fullmatch(r"(?:CONST(?:ANT)?|固定值|常量|常数)\s*[:：=]\s*(.+)", raw, re.IGNORECASE)
    if const or re.fullmatch(r"'(?:[^']|'')*'", raw):
        literal = const.group(1) if const else raw
        if len(literal) >= 2 and literal[0] == literal[-1] and literal[0] in "'\"":
            literal = literal[1:-1].replace(literal[0] * 2, literal[0])
        if _safe_literal(literal):
            return "CONST", literal
    return "", None


def _quote(value):
    return "'" + value.replace("'", "''") + "'"


DEFAULTABLE = {"COPY", "CENTS", "DATE8", "TRIM", "UPPER", "LOWER"}


def uses_default(f):
    return f.op in DEFAULTABLE and f.constant is not None


def projection_width(plan):
    """联调投影会同时取出目标值、行号和待核验原值，列数可能接近映射字段的两倍。"""
    checked = sum(
        1
        for f in plan.fields
        if f.op in ("DATE8", "CENTS", "DICT", "TRIM", "UPPER", "LOWER", "COALESCE") or uses_default(f)
    )
    sources = 1 + len(plan.joins)
    return len(plan.fields) + sources + len(plan.joins) + checked


def _expression(f):
    expression = _render(f)
    if uses_default(f):
        return f'CASE WHEN {f.alias}."{f.source}" IS NULL THEN {_quote(f.constant)} ELSE {expression} END'
    return expression


def _render(f):
    if f.op == "COMPOSE":
        from .compose_sql import value_expr

        return value_expr(f)
    if f.op == "NULL":
        return "NULL"
    if f.op == "CONST":
        return _quote(f.constant)
    if f.op == "PERIOD":
        if f.target_type.family in ("int", "decimal"):
            return f"CAST({_quote(f.constant)} AS INTEGER)"
        if f.target_type.family == "date":
            return _quote(datetime.datetime.strptime(f.constant, "%Y%m%d").date().isoformat())
        return _quote(f.constant)
    col = f'{f.alias}."{f.source}"'
    if f.op == "DICT":
        default = _quote(f.constant) if f.constant is not None else "NULL"
        cases = " ".join(f"WHEN {_quote(k)} THEN {_quote(v)}" for k, v in f.codes.items())
        return f"CASE CAST({col} AS TEXT) {cases} ELSE {default} END"
    if f.op == "COALESCE":
        return f'COALESCE({col}, {f.related_alias}."{f.fallback}")'
    if f.op == "COPY":
        return col
    if f.op == "CENTS":
        return (
            f"CASE WHEN {col} IS NULL THEN NULL ELSE "
            f"printf('%s%d.%02d', CASE WHEN {col}<0 THEN '-' ELSE '' END, "
            f"abs({col}/100), abs({col}%100)) END"
        )
    if f.op == "DATE8":
        return f"substr({col},1,4) || '-' || substr({col},5,2) || '-' || substr({col},7,2)"
    if f.op in ("TRIM", "UPPER", "LOWER"):
        return f"{f.op}({col})"
    if f.op == "SUBSTR":
        start, length = f.constant.split(",")
        return f"substr({col},{int(start)},{int(length)})"
    if f.op == "CONCAT":
        other = f'{f.alias}."{f.fallback}"' if f.fallback else _quote(f.constant)
        return f"CASE WHEN {col} IS NULL THEN NULL ELSE {col} || {other} END"
    raise ValueError("未识别的转换规则")


MAX_JOIN_COLUMNS = 8


def join_columns(value):
    """Parse one side of an ordered equijoin without ever accepting SQL or aliases."""
    names = [s.strip() for s in re.split("[,，、]", value)]
    if (
        len(names) > MAX_JOIN_COLUMNS
        or not all(_IDENT.fullmatch(s) for s in names)
        or len({s.casefold() for s in names}) != len(names)
    ):
        raise ValueError(f"须填写 1 至 {MAX_JOIN_COLUMNS} 个不重复的物理字段名，按对应顺序用逗号分隔")
    return names


def key_pairs(left, right):
    return zip(left.split(","), right.split(","), strict=True)


def join_label(pair):
    return " AND ".join(f"{a} = {b}" for a, b in key_pairs(*pair)) if pair else ""


def _plan(fields, issues, reserved):
    """Resolve declarations before projections, irrespective of workbook row order."""

    def problem(f, field, message):
        issues.append(
            dict(
                sheet=f.sheet,
                rowNo=f.row,
                field=field,
                severity="error",
                message=message,
                suggestion="请统一主表并为每张关联表指定唯一一组按顺序对应的主表关联键、关联表键，复杂关联先建视图",
            )
        )

    initial = len(issues)
    origins = {f.origin.casefold(): f.origin for f in fields if f.origin}
    links = [f for f in fields if f.related and f.join_key and f.related_key]
    base = links[0].origin.casefold() if links else next(iter(origins), "")
    joins, aliases = {}, {base: "s"}
    for f in links:
        child = f.related.casefold()
        pair = f.join_key.casefold(), f.related_key.casefold()
        if f.origin.casefold() != base or child == base:
            problem(f, "relatedTable", "只支持同一主表与不同关联表之间的左关联")
        elif child in joins and joins[child] != pair:
            problem(f, "joinKey", "同一关联表存在冲突的关联条件")
        elif child not in joins:
            joins[child] = pair
            aliases[child] = f"j{len(joins)}"
            origins[child] = f.related
            if len(joins) == 33:
                problem(f, "relatedTable", "单个目标表最多关联 32 张表")
    for f in fields:
        if f.origin and f.origin.casefold() not in aliases:
            problem(f, "sourceTable", "同一目标引用多个源表，缺少关联条件")
        elif f.related and (f.related.casefold() not in joins or f.origin.casefold() != base):
            problem(f, "joinKey", "未找到该关联表的有效关联条件")
        else:
            f.alias = aliases.get(f.origin.casefold(), "s")
            f.related_alias = aliases.get(f.related.casefold(), "")
    if len(issues) > initial:
        return None
    # Keep qualified names as single local identifiers. Never attach external databases.
    names = {}
    for key, name in (origins or {"": "__series"}).items():
        while name.casefold() in reserved or name.casefold() in origins and name.casefold() != key:
            name = "_" + name
        names[key] = name
    plan = _Plan(fields, base, joins, names, "")
    plan.sql = f'CREATE TEMP TABLE "{fields[0].table}" AS\n' + select_sql(plan) + ";"
    return plan


def select_sql(plan, extra=(), where=""):
    """Projection over a validated plan. Only the compiler supplies extra expressions and predicates."""
    columns = [f'{_expression(f)} AS "{f.target}"' for f in plan.fields]
    projections = ",\n  ".join([*columns, *extra])
    sql = f'SELECT\n  {projections}\nFROM "{plan.names[plan.base]}" AS s'
    for i, (child, (join_key, related_key)) in enumerate(plan.joins.items(), 1):
        alias = f"j{i}"
        condition = " AND ".join(
            f's."{left}" = {alias}."{right}"' for left, right in key_pairs(join_key, related_key)
        )
        sql += f'\nLEFT JOIN "{plan.names[child]}" AS {alias} ON {condition}'
    return sql + ("\nWHERE " + where if where else "")


def _compile(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 10000:
        raise ValueError("Mapping 需包含 1 到 10000 行字段映射")
    issues, fields = [], []
    groups, sources, targets = {}, {}, set()
    audits = []
    gate = conditional_gate()
    for index, raw in enumerate(rows, 1):
        if not isinstance(raw, dict):
            raise ValueError(f"第 {index} 条映射不是字段对象")

        def val(name):
            v = raw.get(name)
            return "" if v is None else str(v).strip()

        def raw_text(name):
            v = raw.get(name)
            return "" if v is None else str(v)

        sheet = val("sheet") or "Mapping"
        number = raw.get("rowNo", index)
        if type(number) is not int or number < 1:
            number = index

        def issue(field, message, suggestion, severity="error"):
            issues.append(
                dict(
                    sheet=sheet,
                    rowNo=number,
                    field=field,
                    severity=severity,
                    message=message,
                    suggestion=suggestion,
                )
            )

        def flag(name):
            x = val(name).upper()
            if name == "required" and x in ("C", "条件必填"):
                trigger = _trigger_text(val("conditionalWhen"))
                remark = val("remark")
                if not trigger:
                    trigger = _trigger_text(_remark_clause(remark, _TRIGGER_MARK))
                reason = _reason_text(val("conditionalReason"))
                if not reason:
                    reason = _reason_text(_remark_clause(remark, _EXEMPT_MARK))
                if trigger:
                    issue(
                        name,
                        "条件必填已登记触发条件 " + trigger,
                        "请在监管测试中配置 required_if 规则，并按触发样本复核空值",
                        "warning",
                    )
                    audits.append(
                        dict(sheet=sheet, rowNo=number, field=target or val("targetField"), action="登记触发", reason=trigger)
                    )
                elif reason:
                    issue(
                        name,
                        "条件必填已豁免：" + reason,
                        "豁免只放开本次就绪门禁，须保留理由并在监管测试中补齐触发条件",
                        "warning",
                    )
                    audits.append(
                        dict(sheet=sheet, rowNo=number, field=target or val("targetField"), action="豁免", reason=reason)
                    )
                elif gate == "warn":
                    issue(
                        name,
                        "条件必填尚未验证",
                        "请在监管测试中配置 required_if 规则，指定触发字段和值",
                        "warning",
                    )
                else:
                    issue(
                        name,
                        "条件必填尚未配置触发条件",
                        "请填写触发字段和值，例如 conditionalWhen=status=01；确需先联调时填写豁免理由",
                    )
                return False
            if x in (
                "1",
                "Y",
                "YES",
                "TRUE",
                "是",
                "必填",
                "非空",
                "主键",
                "PK",
                "NOT NULL",
                "√",
                "必输",
                "M",
            ):
                return True
            if x not in (
                "",
                "0",
                "N",
                "NO",
                "FALSE",
                "否",
                "可空",
                "非主键",
                "非必填",
                "可选",
                "NULL",
                "O",
            ):
                issue(name, "无法识别约束标记", "使用 Y 或 N 标注约束")
            return False

        def identifier(name, label, qualified=False):
            x = val(name)
            parts = x.split(".")
            if not x:
                issue(name, f"缺少{label}", f"请填写{label}的物理名称")
            elif (
                not all(_IDENT.fullmatch(p) for p in parts)
                or len(parts) > (3 if qualified else 1)
                or (qualified and x.lower().startswith("sqlite_"))
            ):
                issue(name, f"{label}不是有效标识符", "表名支持 schema.table，字段名只填写单个物理名称")
                return ""
            return x

        def join_list(name, label):
            try:
                return ",".join(join_columns(val(name)))
            except ValueError as exc:
                issue(name, label + "格式无效", str(exc))
                return ""

        def dtype(name, fallback):
            x = val(name)
            if not x:
                issue(name, "缺少字段类型，按推断类型造数", "按数据字典补录字段类型与长度精度", "warning")
                return fallback
            parsed = _parse_type(x)
            if not parsed:
                issue(name, "无法解析字段类型", "使用如 VARCHAR(32)、INTEGER、DECIMAL(18,2) 或 DATE 的类型")
            return parsed or fallback

        start = len(issues)
        filter_names = ("filter", "filterCondition", "过滤条件")
        filter_field = next((key for key in filter_names if val(key)), None)
        if filter_field:
            issue(
                filter_field,
                "过滤条件未纳入字段投影，仅验证合成数据",
                "请按原表核对取数范围，在已过滤的视图中完成业务数据验证",
                "warning",
            )
        if val("_aliasIssue"):
            issue(
                "sourceTable",
                "源表别名无法唯一对应到物理表",
                "请填写源表物理名称或 表名 AS 别名，并核对字段前缀",
            )
        elif val("_aliasInferred"):
            issue(
                "sourceField",
                "已按本行源表解释字段前缀",
                "请复核映射关系，建议明确填写 表名 AS 别名",
                "warning",
            )
        table = identifier("targetTable", "目标表", True)
        target = identifier("targetField", "目标字段")
        group = table.casefold()
        op, literal = _rule(
            val("rule"), val("sourceField"), val("sourceTable"), val("defaultValue"), val("expression")
        )
        codes = {}
        if op == "PERIOD":
            try:
                if not re.fullmatch("[0-9]{8}", literal):
                    raise ValueError
                datetime.datetime.strptime(literal, "%Y%m%d")
            except ValueError:
                issue("defaultValue", "当期日期无效", "请填写 8 位有效报送日期，例如 20261130")
        if op == "DICT":
            codes = raw.get("codes")
            if (
                not isinstance(codes, dict)
                or not 1 <= len(codes) <= 256
                or not all(k and _safe_literal(k) and _safe_literal(v) for k, v in codes.items())
            ):
                issue(
                    "dictionary",
                    "缺少有效的字典映射",
                    "关联已定义码表，指定 1 至 256 组原码和目标码，每个值不超过 128 字符",
                )
            if literal is not None and not _safe_literal(literal):
                issue("defaultValue", "字典默认值无效", "请填写不含公式、控制字符且至多 128 字符的默认值")
        if val("rule") == "__MISSING_RULE__":
            issue("rule", "缺少加工逻辑", "请明确填写直取、常量、置空或其他受支持的转换规则")
        elif not op:
            if val("rule") in ("常量", "固定值", "常数", "CONST", "CONSTANT"):
                issue("defaultValue", "常量缺少有效值", "填写不含公式、控制字符且至多 128 字符的默认值")
            else:
                issue(
                    "expression" if val("rule") == "表达式" else "rule",
                    "规则超出沙箱可执行范围",
                    "改用直取、去首尾空格、转大写、转小写、分转元、DATE8、截取、拼接、字典转换、优先级、常量或置空，复杂逻辑请先在视图实现",
                )
        elif not val("rule"):
            issue("rule", "未填写转换规则，暂按直取处理", "确认无需转换后填入 COPY", "warning")
        key, required = flag("key"), flag("required")
        if val("defaultValue"):
            default = val("defaultValue")
            if op in DEFAULTABLE:
                if not _safe_literal(default):
                    issue("defaultValue", "默认值无效", "请填写不含公式和控制字符的 128 字符以内目标值")
                elif key:
                    issue(
                        "defaultValue",
                        "业务主键不能用默认值补齐",
                        "请回查主键缺失原因，或将口径明确的固定维度声明为常量",
                    )
                else:
                    literal = default
                    issue(
                        "defaultValue",
                        "源值为空时使用目标默认值",
                        "核对单位、格式与业务依据，联调后按行检查默认值使用情况",
                        "warning",
                    )
            elif op in ("NULL", "COALESCE"):
                issue(
                    "defaultValue",
                    "当前规则不会使用默认值",
                    "请清空多余的默认值，或将多级取值放在已核实的源视图",
                )
        if op == "SUBSTR" and not parse_span(literal or ""):
            issue("defaultValue", "截取缺少起点和长度", "请填写如 1,4 的起点和长度，起点从 1 开始")
        concat_field = ""
        if op == "CONCAT":
            parsed = parse_concat(val("rule"), val("sourceField")) or parse_concat(
                val("expression"), val("sourceField")
            )
            suffix = raw_text("defaultValue")
            if val("relatedField"):
                concat_field = val("relatedField")
            elif parsed and parsed[0] == "field":
                concat_field = parsed[1]
            elif parsed and parsed[0] == "lit":
                literal = parsed[1]
            elif suffix and _safe_suffix(suffix):
                literal = suffix
            else:
                issue("rule", "拼接缺少后缀或同表字段", "请在默认值填写后缀，或在关联字段填写同一源表的第二段字段")
            if any(val(k) for k in ("relatedTable", "joinKey", "relatedKey")):
                issue("relatedTable", "拼接只使用同一源表字段", "请清空关联表和关联键，把第二段字段填在关联字段")
        elif val("defaultValue") and op == "CONST" and literal != val("defaultValue"):
            issue("defaultValue", "常量与默认值不一致", "请只保留已核实的常量值")
        if op == "NULL" and (required or key):
            issue("rule", "非空字段不能置空", "请指定非空常量或源字段")
        if target and table:
            if (group, target.casefold()) in targets:
                issue("targetField", "同一目标表存在重复字段", "核对同名字段，确保每个目标字段只配置一次")
            targets.add((group, target.casefold()))
        source, origin, source_type = "", "", _Type("text")
        related = fallback = join_key = related_key = ""
        if op not in ("CONST", "NULL", "PERIOD"):
            origin = identifier("sourceTable", "源表", True)
            source = identifier("sourceField", "源字段")
            source_type = dtype("sourceType", _Type("int" if op == "CENTS" else "text"))
            if concat_field:
                fallback = identifier("relatedField", "拼接字段") if val("relatedField") else concat_field
                if fallback and not _IDENT.fullmatch(fallback):
                    issue("relatedField", "拼接字段不是有效标识符", "请填写同一源表的单个物理字段名")
                    fallback = ""
            elif op == "COALESCE" or any(
                val(k) for k in ("relatedTable", "relatedField", "joinKey", "relatedKey")
            ):
                related = identifier("relatedTable", "关联表", True)
                if op == "COALESCE":
                    fallback = identifier("relatedField", "关联字段")
                elif val("relatedField"):
                    issue(
                        "relatedField",
                        "该规则不会使用备用字段",
                        "优先取非空值请选择优先级。声明左关联请清空关联字段，另行从关联表取值",
                    )
                if val("joinKey") or val("relatedKey") or op != "COALESCE":
                    join_key = join_list("joinKey", "主表关联键")
                    related_key = join_list("relatedKey", "关联表键")
                    if join_key and related_key and join_key.count(",") != related_key.count(","):
                        issue("relatedKey", "主表与关联表的键列数不同", "请逐项核对两侧键的列数和顺序")
                        related_key = ""
            if group and origin:
                if source:
                    prev = sources.setdefault((origin.casefold(), source.casefold()), source_type)
                    if prev != source_type:
                        issue(
                            "sourceType",
                            "同一源字段定义了不同类型",
                            "请按元数据字典统一源字段类型、长度和精度",
                        )
        elif any(val(k) for k in ("relatedTable", "relatedField", "joinKey", "relatedKey")):
            issue(
                "relatedTable", "该规则没有主表取值，无法声明左关联", "请清除关联设置，改在主表取值行声明关联"
            )
        output = {"CENTS": _Type("decimal", 18, 2), "DATE8": _Type("date")}.get(op, source_type)
        target_type = dtype("targetType", output)
        if op == "CENTS" and not (
            source_type.family == "int"
            or (source_type.family == "decimal" and source_type.scale in (None, 0))
        ):
            issue("sourceType", "分转元需要整数分值", "源类型请使用 INTEGER 或 DECIMAL(p,0)")
        if op in ("TRIM", "UPPER", "LOWER", "SUBSTR", "CONCAT") and source_type.family != "text":
            issue("sourceType", "字符串转换要求字符型源字段", "核对源类型，或在视图中转成字符型")
        if op in ("SUBSTR", "CONCAT") and target_type.family != "text":
            issue("targetType", "截取和拼接要求字符型目标字段", "请将目标类型改为 VARCHAR 或 CHAR")
        if op == "DATE8" and source_type.family not in ("text", "int", "decimal"):
            issue("sourceType", "DATE8 需要八位年月日", "请使用存放 YYYYMMDD 的字符或整数源字段")
        if op == "CENTS" and (
            target_type.family == "int" or target_type.family == "decimal" and target_type.scale in (0, 1)
        ):
            issue("targetType", "目标精度无法保留分值", "建议将金额字段调整为 DECIMAL(18,2)")
        if (
            op == "COPY"
            and target_type.family == source_type.family == "text"
            and target_type.size
            and (source_type.size or 0) > target_type.size
        ):
            issue(
                "targetType",
                "目标字符长度小于源字段，存在截断风险",
                "检查源数据最大长度或扩大目标字段长度",
                "warning",
            )
        if not any(i["severity"] == "error" for i in issues[start:]):
            f = _Field(
                sheet,
                number,
                table,
                target,
                target_type,
                origin,
                source,
                source_type,
                op,
                literal,
                required or key,
                key,
                codes,
                related,
                fallback,
                join_key,
                related_key,
            )
            if (uses_default(f) or f.op == "DICT" and f.constant is not None) and (
                invalid := _violation(f, f.constant)
            ):
                issue(
                    "defaultValue",
                    "默认值" + invalid,
                    "填写转换后的目标值，包括规定的长度、日期格式、金额单位与精度",
                )
                continue
            groups.setdefault(group, []).append(f)
            limit = volume_limits.table_fields()
            if len(groups[group]) == limit + 1:
                issue("targetTable", f"单表超过 {limit} 个映射字段", "请按主题拆分后再验证")
    plans = []
    sqlite_limit = volume_limits.sqlite_columns()
    for mappings in groups.values():
        plan = _plan(mappings, issues, groups)
        if plan:
            if len(mappings) > sqlite_limit:
                issues.append(
                    dict(
                        sheet=mappings[0].sheet,
                        rowNo=mappings[0].row,
                        field="targetTable",
                        severity="error",
                        message=f"单表 {len(mappings)} 个映射字段超过 SQLite 执行上限 {sqlite_limit} 列",
                        suggestion="请按主题拆分后再做沙箱验证",
                    )
                )
            specs, _, _ = _fixtures(plan, 1)
            wide = [name for name, cols in specs.items() if len(cols) > sqlite_limit]
            if wide:
                issues.append(
                    dict(
                        sheet=mappings[0].sheet,
                        rowNo=mappings[0].row,
                        field="sourceTable",
                        severity="error",
                        message="源表列数超过 SQLite 执行上限 " + str(sqlite_limit),
                        suggestion="请减少该源表参与验证的字段后再执行",
                    )
                )
            plans.append(plan)
            fields.extend(
                dict(sheet=f.sheet, rowNo=f.row, transform=f.op, expression=_expression(f)) for f in mappings
            )
    errors = sum(i["severity"] == "error" for i in issues)
    summary = dict(
        rowCount=len(rows),
        targetCount=len({t[0] for t in targets}),
        sourceCount=len(
            {s[0] for s in sources} | {f.related.casefold() for g in groups.values() for f in g if f.related}
        ),
        errorCount=errors,
        warningCount=len(issues) - errors,
    )
    sql = "" if errors else "\n\n".join(plan.sql for plan in plans)
    summary["conditionalAudit"] = audits
    return {"issues": issues, "summary": summary, "fields": fields, "sql": sql}, plans


def inspect_rows(rows: list[dict]) -> dict:
    """Report all detectable problems at the workbook's original coordinates."""
    return _compile(rows)[0]


def _synthetic(f, i, fallback=False):
    """Fictional boundary values. Never read the workstation's business data."""
    if f is None:
        return f"K{i:04}"
    source = (f.fallback if fallback else f.source).upper()
    target = f.target.upper()
    kind = f.source_type.family
    if uses_default(f) and i % 3 == 0:
        return None
    if f.op == "COALESCE" and not fallback and i % 2 == 0:
        return None
    if f.op == "DICT":
        keys = list(f.codes)
        return keys[(i - 1) % len(keys)]
    if f.op == "DATE8":
        date = (
            "20261130"
            if target == "AS_OF"
            else (datetime.date(2024, 2, 28) + datetime.timedelta(i)).strftime("%Y%m%d")
        )
        return int(date) if kind in ("int", "decimal") else date
    if f.op == "CENTS":
        return {1: 0, 2: 9, 3: 500}.get(i, (i * 86753) % 83521271)
    if kind == "int":
        return i
    if kind == "decimal":
        return f"{i}.{i % 10}" if f.source_type.scale else i
    if kind == "date":
        return "2026-11-30"
    if kind == "datetime":
        return "2026-11-30 09:00:00"
    if kind == "bool":
        return i % 2
    if source in ("CUST_ID", "CUSTOMER_ID", "CUST_NO") or target == "KHBH":
        value = f"C{i:06}"
    elif source in ("CUST_NAME", "CUSTOMER_NAME") or target == "KHMC":
        value = f"示例客户{i:04}"
    elif source in ("ORG_ID", "BRANCH_NO", "ORG_CODE") or target in ("ORG_CODE", "JGBH"):
        value = f"010{(i - 1) % 3 + 1}"
    elif source in ("PHONE", "MOBILE", "TEL", "MOBILE_NO") or target in ("SJHM", "LXDH"):
        value = ("0002" if fallback or source == "MOBILE" else "0001") + f"{i:07}"
    elif source in ("ID_NO", "ID_NUM", "CERT_NO", "ID_NUMBER", "CERT_ID") or target == "ZJHM":
        value = f"TEST{i:014}"
    elif target == "ACCOUNT_ID":
        value = f"AC{i:04}"
    elif target == "AS_OF":
        value = "2026-11-30"
    elif target == "ITEM_CODE":
        value = f"a0{i % 2 + 1}"
    elif target in ("CURRENCY", "BZ", "BIZH") or source == "CCY":
        value = "USD" if i % 4 == 0 else "CNY"
    elif source in ("ADDRESS", "ADDR", "HOME_ADDR", "MAIL_ADDR"):
        value = f"示例路{i}号"
    else:
        width = min(5, f.source_type.size or 5)
        value = f"{'B' if fallback else 'V'}{i:04}"[-width:]
    if f.op == "TRIM":
        return f" {value} "
    if f.op == "UPPER":
        return value.lower()
    return value


def _fixtures(plan, count):
    """Materialise shared sources once. Link each child row by its declared key."""
    specs = {name: {} for name in plan.names}
    for f in plan.fields:
        if not f.origin:
            continue
        columns = specs[f.origin.casefold()]
        column = f.source.casefold()
        if column not in columns or f.op in ("DATE8", "CENTS", "DICT", "COALESCE"):
            columns[column] = (f, False)
        if f.op == "COALESCE":
            specs[f.related.casefold()].setdefault(f.fallback.casefold(), (f, True))
        if f.op == "CONCAT" and f.fallback:
            columns.setdefault(f.fallback.casefold(), (f, True))
    for child, (left, right) in plan.joins.items():
        for a, b in key_pairs(left, right):
            specs[plan.base].setdefault(a, (None, False))
            specs[child].setdefault(b, (None, False))
    if not specs[plan.base]:
        specs[plan.base]["__idx"] = (None, False)
    examples = {}
    for table, columns in specs.items():
        examples[table] = [
            {name: _synthetic(f, i, fallback) for name, (f, fallback) in columns.items()}
            for i in range(1, count + 1)
        ]
    # No generated many-to-many joins. The reference side has at most one record per key.
    lookup = {}
    for child, (left, right) in plan.joins.items():
        keyed = {}
        for parent, related in zip(examples[plan.base], examples[child]):
            key = tuple(parent[c] for c in left.split(","))
            if None not in key:
                related.update(zip(right.split(","), key, strict=True))
                keyed.setdefault(key, related)
        lookup[child] = keyed
        examples[child] = list(keyed.values())
    linked = []
    for parent in examples[plan.base]:
        row = {plan.base: parent}
        for child, (left, _) in plan.joins.items():
            row[child] = lookup[child].get(tuple(parent[c] for c in left.split(",")), {})
        linked.append(row)
    return specs, examples, linked


def _expected(f, row):
    if f.op == "PERIOD":
        if f.target_type.family in ("int", "decimal"):
            return int(f.constant)
        if f.target_type.family == "date":
            return f"{f.constant[:4]}-{f.constant[4:6]}-{f.constant[6:]}"
        return f.constant
    if f.op in ("CONST", "NULL"):
        return f.constant
    value = row[f.origin.casefold()].get(f.source.casefold())
    if f.op == "COALESCE":
        return value if value is not None else row[f.related.casefold()].get(f.fallback.casefold())
    if f.op == "DICT":
        return f.codes.get(str(value), f.constant) if value is not None else f.constant
    if value is None or f.op == "COPY":
        return f.constant if value is None and uses_default(f) else value
    if f.op == "CENTS":
        return f"{Decimal(value) / 100:.2f}"
    if f.op == "DATE8":
        return datetime.datetime.strptime(str(value), "%Y%m%d").date().isoformat()
    if f.op == "TRIM":
        return str(value).strip(" ")
    if f.op == "UPPER":
        return str(value).upper()
    if f.op == "LOWER":
        return str(value).lower()
    if f.op == "SUBSTR":
        start, length = (int(part) for part in f.constant.split(","))
        return str(value)[start - 1 : start - 1 + length]
    if f.op == "CONCAT":
        if f.fallback:
            other = row[f.origin.casefold()].get(f.fallback.casefold())
            return None if other is None else str(value) + str(other)
        return str(value) + f.constant
    raise ValueError("未识别的转换规则")


def _violation(f, value):
    t = f.target_type
    if value is None or not str(value).strip():
        return "必填字段为空" if f.required else ""
    raw = str(value)
    if t.family == "text" and t.size and len(raw) > t.size:
        return f"超出目标长度 {t.size}"
    if t.family in ("decimal", "int"):
        if not re.fullmatch(r"-?[0-9]+(\.[0-9]+)?", raw):
            return "非数值"
        whole, _, fraction = raw.lstrip("-").partition(".")
        if t.family == "int" and fraction:
            return "非整数"
        if (
            t.family == "decimal"
            and t.size
            and (len(whole.lstrip("0")) > t.size - t.scale or len(fraction) > t.scale)
        ):
            return f"超出目标精度 ({t.size},{t.scale})"
    if t.family == "bool" and raw.lower() not in ("1", "0", "true", "false"):
        return "布尔值格式错误"
    try:
        if t.family == "date":
            if not re.fullmatch("[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
                return "日期时间格式错误"
            datetime.date.fromisoformat(raw)
        elif t.family == "datetime":
            if not re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?", raw
            ):
                return "日期时间格式错误"
            datetime.datetime.strptime(raw.split(".", 1)[0], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return "日期时间格式错误"
    return ""


def _verify(fields, actual, linked, findings):
    keys = [i for i, f in enumerate(fields) if f.key]
    key_rows = [tuple(row[i] for i in keys) for row in actual]
    frequency = Counter(key_rows)
    failures = [[] for _ in actual]
    verification = []
    for i, f in enumerate(fields):
        errors = Counter()
        first = None
        evidence = []
        for j, (row, source) in enumerate(zip(actual, linked)):
            value = row[i]
            reason = _violation(f, value)
            try:
                if value != _expected(f, source):
                    reason = "转换结果不一致"
            except (InvalidOperation, ValueError, TypeError):
                reason = "源数据格式无法转换"
            if not reason and f.key and frequency[key_rows[j]] > 1:
                reason = "主键重复"
            if reason:
                first = first or j + 1
                failures[j].append(f.target)
                errors[reason] += 1
                evidence.append([j + 1, "NULL" if value is None else str(value), reason])
        verification.append(
            dict(
                sheet=f.sheet,
                rowNo=f.row,
                targetTable=f.table,
                targetField=f.target,
                transform=f.op,
                checked=len(actual),
                failed=sum(errors.values()),
                reason="、".join(errors),
                firstFailed=first,
            )
        )
        if evidence:
            findings.append(dict(check=verification[-1], rows=evidence))
    return failures, verification


def _execute(db, plan, count, script, findings):
    specs, examples, linked = _fixtures(plan, count)
    for key, name in plan.names.items():
        # No type affinity: preserve cents as integers and strings with leading zeros verbatim.
        columns = ", ".join(f'"{col}"' for col in specs[key])
        ddl = f'CREATE TEMP TABLE "{name}" ({columns});'
        db.execute(ddl)
        script.append(ddl)
        if examples[key]:
            values = [tuple(row.values()) for row in examples[key]]
            insert = f'INSERT INTO "{name}" VALUES '
            db.executemany(insert + "(" + ",".join("?" for _ in specs[key]) + ");", values)
            # The downloadable script is generated only from SQLite-quoted fixture values.
            literals = ", ".join(f'quote("{col}")' for col in specs[key])
            quoted = db.execute(f'SELECT {literals} FROM "{name}"')
            script.append(insert + "\n" + ",\n".join("(" + ", ".join(row) + ")" for row in quoted) + ";")
    db.execute(plan.sql)
    table = plan.fields[0].table
    query = f'SELECT * FROM "{table}";'
    actual = db.execute(query).fetchall()
    script.extend([plan.sql, query])
    for name in plan.names.values():
        drop = f'DROP TABLE temp."{name}";'
        db.execute(drop)
        script.append(drop)
    if len(actual) != count:
        raise ValueError(f"{table} 关联结果行数与预期不符，请核对关联键")
    failures, verification = _verify(plan.fields, actual, linked, findings)
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    columns = [f.target for f in plan.fields]
    writer.writerow(columns)
    writer.writerows(actual)
    rows = [
        [("NULL" if cell is None else str(cell)) for cell in row]
        + ["通过" if not bad else "异常 · " + "、".join(bad[:3])]
        for row, bad in zip(actual[:100], failures)
    ]
    return dict(
        name=table,
        columns=columns + ["校验"],
        rows=rows,
        generatedData=output.getvalue(),
        issues=sum(bool(b) for b in failures),
    ), verification


def run(rows: list[dict], count: int) -> dict:
    """Execute only generated SQL on a fresh in-memory DB, returning the ETL task contract."""
    if type(count) is not int or not 1 <= count <= 500:
        raise ValueError("造数行数须为 1 到 500 的整数")
    inspection, plans = _compile(rows)
    if inspection["summary"]["errorCount"]:
        first = next(i for i in inspection["issues"] if i["severity"] == "error")
        raise ValueError(f"{first['sheet']} 第 {first['rowNo']} 行 {first['message']}。{first['suggestion']}")
    if len(rows) * count > 200000 or len(plans) > 128:
        raise ValueError("单次验证最多 128 个目标表、20 万个目标单元格，请拆分工作表或减少造数行数")
    tables, verification, findings = [], [], []
    script = ["-- Excel Mapping 合成数据验证脚本，请在空白 SQLite 会话中运行。", "BEGIN;"]
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("PRAGMA temp_store=MEMORY")
        for plan in plans:
            table, checks = _execute(db, plan, count, script, findings)
            verification.extend(checks)
            tables.append(table)
    script.append("COMMIT;")
    total = len(tables) * count
    failed = sum(table["issues"] for table in tables)
    metrics = [
        ("目标表", len(tables)),
        ("映射字段", len(rows)),
        ("合成记录", total),
        ("验证通过", total - failed),
    ]
    passed = failed == 0
    summary = (
        f"合成夹具通过。SQLite 沙箱已执行 {len(tables)} 张表的 {len(rows)} 项映射，"
        f"逐字段核验 {total} 条合成数据。只证明规则形状，不证明客户码值和精度。"
        if passed
        else f"合成夹具未通过。SQLite 沙箱已执行 {len(tables)} 张表的 {len(rows)} 项映射，"
        f"逐字段核验 {total} 条合成数据，{failed} 条异常。只证明规则形状，不证明客户码值和精度。"
    )
    if count > 100:
        summary += " 每表预览前 100 条，下载 SQL 可重现全部记录。"
    first = tables[0]
    return dict(
        summary=summary,
        metrics=[dict(label=k, value=str(v)) for k, v in metrics],
        columns=first["columns"],
        rows=first["rows"],
        content="\n\n".join(script),
        filename="mapping_sandbox.sql",
        steps=[
            "按工作表和行号检查字段、类型、码表与关联条件",
            "用合成数据建立临时源表",
            "在隔离 SQLite 内存库执行生成的 SQL",
            "独立复算并检查非空、精度、长度与主键唯一性",
        ],
        issues=failed,
        passKind="fixture",
        passLabel="合成夹具通过" if passed else "",
        generatedData=first["generatedData"],
        tables=tables,
        verification=verification,
        _findingData=findings,
    )
