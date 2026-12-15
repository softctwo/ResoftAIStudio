"""Conservative lexical projection evidence for short, desensitized ETL excerpts.

This is not a SQL runtime. Unresolvable relations/columns never become approved lineage.
"""

from __future__ import annotations

from decimal import Decimal
import re

from . import dbx_connector as cx

HIDE = re.compile(r"--[^\r\n]*|/\*[\s\S]*?(?:\*/|$)|'(?:''|\\.|[^'\\])*(?:'|$)")
IDENT = r"[^\W\d]\w*"
QUOTE = re.compile(r'["' + chr(96) + r"\[](" + IDENT + r')["' + chr(96) + r"\]]")
SELECT = re.compile(r"\bSELECT\b(.+?)\bFROM\b(.*)", re.I | re.S)
RELATION = re.compile(
    r"(?:^|\bJOIN\s+)\s*("
    + IDENT
    + r"(?:\s*\.\s*"
    + IDENT
    + r")?)(?:\s+(?:AS\s+)?(?!(?:ON|INNER|LEFT|RIGHT|FULL|CROSS|JOIN)\b)("
    + IDENT
    + r"))?",
    re.I,
)
PAIR = re.compile(
    r"(?<![\w.])(?:(?P<table>" + IDENT + r")\s*\.\s*)?(?P<column>" + IDENT + r")\b",
    re.I,
)
KEYWORDS = set(
    "ALL AS ON JOIN INNER LEFT RIGHT FULL OUTER CROSS WHERE GROUP ORDER HAVING LIMIT DISTINCT NULL TRUE FALSE IS NOT AND OR IN BETWEEN THEN CASE WHEN ELSE END LIKE ASC DESC DATE TIMESTAMP INTEGER CHAR TEXT DECIMAL VARCHAR NUMBER NUMERIC OVER BY PARTITION".split()
)


def mask(text):
    # Keep source offsets and line breaks without sending literal values to the model.
    def replace(match):
        value = match[0]
        mark = "?" if value.startswith("'") else " "
        return mark + re.sub(r"[^\n]", " ", value[1:])

    return HIDE.sub(replace, text)


def _parts(text):
    start = depth = 0
    for i, ch in enumerate(text):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and not depth:
            yield start, text[start:i]
            start = i + 1
        if depth < 0 or depth > 24:
            raise ValueError
    if depth:
        raise ValueError
    yield start, text[start:]


def _relation(table, views):
    name = re.sub(r"\s+", "", table).casefold()
    return [
        v
        for v in views
        if name in (v["table"].casefold(), (v["schema"] + "." + v["table"]).casefold())
    ]


def _from(text, sources):
    text = re.split(
        r"\b(?:WHERE|GROUP|ORDER|LIMIT|HAVING)\b", text, maxsplit=1, flags=re.I
    )[0].strip()
    if not text or text.startswith("(") or "," in text:
        return {}
    tables = {}
    for match in RELATION.finditer(text):
        candidates = _relation(match[1], sources)
        if len(candidates) != 1:
            return {}
        v = candidates[0]
        alias = (
            match[2] if match[2] and match[2].upper() not in KEYWORDS else v["table"]
        )
        if alias.casefold() in tables:
            return {}
        tables[alias.casefold()] = v
    if len(tables) != len(re.findall(r"\bJOIN\b", text, re.I)) + 1:
        return {}
    return tables


def _named(view, name):
    found = [c for c in view["columns"] if c.casefold() == name.casefold()]
    return found[0] if len(found) == 1 else ""


def _fields(expr, tables):
    refs = []
    for m in PAIR.finditer(expr):
        table, col = m["table"], m["column"]
        if not table and (
            col.upper() in KEYWORDS or expr[m.end() :].lstrip().startswith("(")
        ):
            continue
        candidates = [
            (v, _named(v, col))
            for k, v in tables.items()
            if not table or k == table.casefold()
        ]
        resolved = [p for p in candidates if p[1]]
        if len(resolved) != 1:
            return []
        if resolved[0] not in refs:
            refs.append(resolved[0])
    return refs


def _interpret(expr, refs, target, mart, roles):
    direct = PAIR.fullmatch(expr)
    ratio = re.fullmatch(
        r"(?:"
        + IDENT
        + r"\s*\.\s*)?"
        + IDENT
        + r"\s*([*/])\s*(\d{1,12}(?:\.\d{1,8})?)",
        expr,
    )
    tags = []
    for pattern, label in [
        (r"\b(SUM|MIN|MAX|COUNT|AVG)\s*\(", "汇总"),
        (r"\bCASE\b|\bDECODE\s*\(", "分支转换"),
        (r"\b(COALESCE|NVL|IFNULL)\s*\(", "缺省值"),
        (r"\bROUND\s*\(", "舍入"),
    ]:
        if re.search(pattern, expr, re.I):
            tags.append(label)
    if ratio:
        tags.append(("÷ " if ratio[1] == "/" else "× ") + ratio[2])
    method = "直取" if direct and refs else "、".join(tags) or "表达式"
    if not refs or not target:
        return method, "缺少唯一来源或明确的目标列，请核实表别名和投影顺序", True
    if not (direct or ratio) or len(refs) != 1:
        return method, "核实条件、粒度与精度", True
    v, col = refs[0]
    dest = next((r for r, c in roles[mart["id"]].items() if c == target), "")
    upstream = roles[v["id"]].get(dest)
    if dest and upstream and upstream != col:
        return method, "与联测列 " + upstream + " 不同", True
    if dest == "value" and upstream == col:
        source = Decimal(cx.UNITS[v["unit"]])
        goal = Decimal(cx.UNITS[mart["unit"]])
        if ratio:
            if ratio[1] == "*":
                source_scale, goal_scale = source, goal * Decimal(ratio[2])
            else:
                source_scale, goal_scale = source * Decimal(ratio[2]), goal
        else:
            source_scale, goal_scale = source, goal
        title = v["unit"] + " → " + mart["unit"]
        if source_scale != goal_scale:
            return method, title + "，倍率待核", True
        if ratio and ratio[1] == "/":
            return method, title + "，倍率相符，核实整除与尾差", False
        return method, title + "，倍率相符", False
    return (
        method,
        "与联测列对应相符" if upstream else "请确认取数字段",
        not bool(upstream),
    )


def review(masked, views, roles):
    if not masked.strip():
        return [], []
    src = [v for v in views if v["layer"] == "source"]
    mart = next(v for v in views if v["layer"] == "mart")
    body = QUOTE.sub(r"\1", masked).rstrip().removesuffix(";").rstrip()
    if (
        ";" in body
        or re.search(
            r"\bWITH\b|\(\s*SELECT\b|\bINTERSECT\b|\bEXCEPT\b|[$]|::", body, re.I
        )
        or not re.match(r"\s*(?:INSERT\s+INTO\b|SELECT\b)", body, re.I)
    ):
        return [], [
            "请按单条 INSERT SELECT 或 SELECT 分段核实，复杂子查询只提取关键词。"
        ]
    targets = []
    start = 0
    insert = re.match(
        r"\s*INSERT\s+INTO\s+("
        + IDENT
        + r"(?:\s*\.\s*"
        + IDENT
        + r")?)\s*\(([^()]+)\)\s*",
        body,
        re.I,
    )
    if insert:
        targets = [_named(mart, c.strip()) for c in insert[2].split(",")]
        if (
            not _relation(insert[1], [mart])
            or not all(targets)
            or len(set(targets)) != len(targets)
        ):
            return [], ["写入对象或目标列清单与已选择的集市不一致，请核实。"]
        start = insert.end()
    clauses = list(re.finditer(r"\bUNION(?:\s+ALL)?\b", body, re.I))
    ranges = zip(
        [start, *[m.end() for m in clauses]],
        [*[m.start() for m in clauses], len(body)],
        strict=True,
    )
    notes = []
    result = []
    for i, (lo, hi) in enumerate(ranges, 1):
        part = body[lo:hi]
        select = SELECT.fullmatch(part.lstrip())
        if not select or re.search(r"\bSELECT\b", select[1] + select[2], re.I):
            return [], ["投影列表不完整，请提供有明确来源表的 SELECT 语句。"]
        base = lo + len(part) - len(part.lstrip()) + select.start(1)
        aliases = _from(select[2], src)
        if not aliases:
            notes.append(
                f"第 {i} 路来源表名或别名未能唯一对应所选上游，需补充视图与关联说明。"
            )
        try:
            items = list(_parts(select[1]))
        except ValueError:
            return [], ["列清单括号未闭合或嵌套过深，请分段核实。"]
        if (
            len(items) > 96
            or targets
            and len(items) != len(targets)
            or any(re.fullmatch(r"(?:\w+\.)?\*", v.strip()) for _, v in items)
        ):
            return [], ["分支列数不一致、超限或存在星号，请展开列清单后复核。"]
        initial = not targets
        for pos, (offset, raw) in enumerate(items):
            line = body.count("\n", 0, base + offset + len(raw) - len(raw.lstrip())) + 1
            expr = raw.strip()
            match = re.search(r"\s+AS\s+(" + IDENT + r")$", expr, re.I)
            if match:
                expr = expr[: match.start()].strip()
            if initial:
                target_name = (
                    match[1]
                    if match
                    else expr.split(".")[-1]
                    if PAIR.fullmatch(expr)
                    else ""
                )
                targets.append(_named(mart, target_name))
            refs = _fields(expr, aliases)
            method, note, caution = _interpret(expr, refs, targets[pos], mart, roles)
            result.append(
                dict(
                    branch=i,
                    line=line,
                    target=targets[pos],
                    method=method,
                    note=note,
                    caution=caution,
                    destination=mart["id"],
                    refs=[dict(view=v["id"], column=col) for v, col in refs],
                    sources=[f"{v['label']} · {col}" for v, col in refs],
                )
            )
    return result, notes
