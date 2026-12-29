"""Conservatively adapt spreadsheet processing notes to the Mapping compiler.

Expressions are recognised as *complete* patterns. Anything else goes back to the
compiler as an unsupported rule, never as SQL. Row filters stay attached for review.
"""

import re
from collections import defaultdict

from .mapping_engine import parse_concat, parse_substr

_ID = r"[A-Za-z_\u4e00-\u9fff][A-Za-z0-9_$#\u4e00-\u9fff]{0,63}"
_TABLE = re.compile(rf"({_ID}(?:\.{_ID}){{0,2}})(?:[ \t]+(?:AS[ \t]+)?({_ID}))?", re.I)
_REF = rf"(?:{_ID}\.)?{_ID}"
_SINGLE = r"'(?:[^'\r\n]|'')*'"
_LITERAL = rf"(?:{_SINGLE}|-?\d+(?:\.\d+)?)"
_CONSTANT = re.compile(
    rf"""默认(?:值)?(?:为|是|[:：=])?\s*({_LITERAL}|“[^”\n\r]*”|"[^"\n\r]*")"""
    r"(?:\s*(?:--|[-，,])\s*([\u4e00-\u9fff][\u4e00-\u9fffA-Za-z0-9、，,（）()。 ]*))?"
)
_DATE = re.compile(
    r"(?:当期数据日期|当期日期|当期报送日期|"
    r"默认当期数据日期转为数字(?:[,，]如[0-9]{8})?(?:int\(to_?char\(当期数据日期,'YYYYMMDD'\)\))?|"
    r"to_number\(to_char\(当期数据日期,'YYYYMMDD'\)\)|int\(to_?char\(当期数据日期,'YYYYMMDD'\)\))",
    re.I,
)
_CASE = re.compile(rf"case\s+(?:(?!when\b)({_REF})\s+)?(?=when\b)", re.I)
_WHEN = re.compile(rf"when\s+(?:({_REF})\s*=\s*)?({_LITERAL})\s+then\s*({_LITERAL})\s*", re.I)
_END = re.compile(rf"(?:else\s+({_LITERAL}|NULL)\s+)?end", re.I)
_SIMPLE = re.compile(rf"(TRIM|UPPER|LOWER|CENTS|DATE8)\s*\(\s*({_REF})\s*\)", re.I)
_UNRESOLVED = re.compile(r"[A-Za-z]\d{0,2}")
_RESERVED = {"from", "select", "where", "join", "union", "drop", "insert", "delete", "update", "as"}


def _literal(value):
    if value[0] in ("'", '"', "“"):
        return value[1:-1].replace("''", "'")
    return value


def _case(rule, matches):
    """Only scalar, single-field CASE with literal mappings and an explicit END."""
    header = _CASE.match(rule)
    if not header or (header[1] and not matches(header[1])):
        return None
    pos = header.end()
    codes = {}
    while branch := _WHEN.match(rule, pos):
        if bool(header[1]) == bool(branch[1]) or (branch[1] and not matches(branch[1])):
            return None
        code = _literal(branch[2])
        if not code or code in codes:
            return None
        codes[code] = _literal(branch[3])
        pos = branch.end()
    end = _END.fullmatch(rule, pos)
    if not codes or not end:
        return None
    fallback = end[1] or "NULL"
    if fallback == "''":
        return None
    return codes, "" if fallback.upper() == "NULL" else _literal(fallback)


def _declaration(text):
    m = _TABLE.fullmatch(text)
    if m and (m[2] or "").casefold() not in _RESERVED:
        return m[1], m[2] or ""
    return text, ""


def _source(row, declarations):
    table, alias = _declaration(row.get("sourceTable", "").strip())
    source = row.get("sourceField", "").strip()
    split = re.fullmatch(rf"({_ID})\.({_ID})", source)
    if not table or not _TABLE.fullmatch(table):
        return lambda _: False
    if not alias and table.casefold() in declarations:
        candidates = declarations[table.casefold()]
        if len(candidates) == 1:
            alias, table = table, next(iter(candidates.values()))
        else:
            row["_aliasIssue"] = "ambiguous"
    elif not alias and _UNRESOLVED.fullmatch(table):
        row["_aliasIssue"] = "missing"
    names = {x.casefold() for x in (table, table.split(".")[-1], alias) if x}
    if split:
        prefix = split[1].casefold()
        if prefix not in names:
            if alias or prefix in declarations and set(declarations[prefix]) != {table.casefold()}:
                row["_aliasIssue"] = "mismatch"
            else:
                row["_aliasInferred"] = split[1]
                names.add(prefix)
        source = split[2]
    if alias and len(declarations.get(alias.casefold(), {})) > 1:
        row["_aliasIssue"] = "ambiguous"
    row.update(sourceTable=table, sourceField=source)

    def matches(ref):
        prefix, _, name = ref.rpartition(".")
        return name.casefold() == source.casefold() and (not prefix or prefix.casefold() in names)

    return matches


def is_period(raw):
    return raw in ("报送日期", "批次日期", "数据日期") or bool(_DATE.fullmatch(re.sub(r"\s+", "", raw)))


def _normalize(row, aliases):
    for flag in ("_aliasIssue", "_aliasInferred"):
        row.pop(flag, None)
    matches = _source(row, aliases)
    raw = row.get("rule", "").strip()
    if not raw:
        row["rule"] = "__MISSING_RULE__"
        return
    if is_period(raw):
        row["rule"] = "当期日期"
    elif re.fullmatch(r"(?:置空|留空|取空值|NULL)(?:\s*--[^\n\r]*)?", raw, re.I):
        row["rule"] = "NULL"
    elif constant := _CONSTANT.fullmatch(raw):
        if not constant[2] or not re.search(r"当|如果|条件|否则|除外|若|则|仅限|改为|需要|时取", constant[2]):
            row.update(rule="常量", defaultValue=_literal(constant[1]))
    elif raw.lower().startswith("case"):
        result = _case(raw, matches)
        if result:
            row.update(rule="字典转换", codes=result[0], defaultValue=result[1], dictionary="CASE")
    elif function := _SIMPLE.fullmatch(raw):
        if matches(function[2]):
            row["rule"] = function[1].upper()
    elif span := parse_substr(
        raw, row.get("sourceField", ""), row.get("sourceTable", ""), matches=matches
    ):
        row.update(rule="截取", defaultValue=span)
    elif parsed := parse_concat(raw, row.get("sourceField", "")):
        if parsed[0] == "lit":
            row.update(rule="拼接", defaultValue=parsed[1])
        else:
            row.update(rule="拼接", relatedField=parsed[1])
    elif re.fullmatch(_REF, raw) and matches(raw):
        row["rule"] = "COPY"


def normalize(rows: list[dict]) -> list[dict]:
    """Return fresh canonical rows. Resolve aliases only within the same target."""
    output = [dict(r) for r in rows]
    aliases = defaultdict(lambda: defaultdict(dict))
    known_types = {}
    for row in output:
        group = row.get("targetTable", "").strip().casefold()
        table, alias = _declaration(row.get("sourceTable", "").strip())
        if alias:
            aliases[group][alias.casefold()][table.casefold()] = table
    for row in output:
        group = row.get("targetTable", "").strip().casefold()
        _normalize(row, aliases[group])
        name = (row.get("sourceTable", "").casefold(), row.get("sourceField", "").casefold())
        if row.get("sourceType", "").strip():
            known_types[name] = row["sourceType"]
    for row in output:
        if row.get("sourceType", "").strip() or not row.get("sourceField"):
            continue
        name = (row.get("sourceTable", "").casefold(), row["sourceField"].casefold())
        rule = row["rule"].upper()
        if rule in ("CENTS", "分转元", "金额分转元", "分转换为元", "除以100", "/100") or re.search(
            r"/\s*100(?:\.0)?$", rule
        ):
            inferred = "INTEGER"
        elif rule in ("DATE8", "日期转换", "日期格式化", "日期标准化") or rule.startswith("YYYYMMDD"):
            inferred = "CHAR(8)"
        elif rule in ("字典转换", "DICT", "LOOKUP", "字典映射", "码值映射", "码值转换"):
            inferred = "TEXT"
        elif rule in ("截取", "拼接", "SUBSTR", "SUBSTRING", "CONCAT"):
            inferred = "TEXT"
        else:
            inferred = row.get("targetType", "")
        row["sourceType"] = known_types.setdefault(name, inferred)
    return output
