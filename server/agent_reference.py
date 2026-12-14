"""Evidence normalization for reviewing a saved Mapping after blind prediction."""

import re
import unicodedata

ID = r"[A-Za-z_][A-Za-z0-9_$#]*"
TABLE = re.compile(rf"({ID}(?:\.{ID}){{0,2}})(?:\s+(?:as\s+)?({ID}))?", re.I)
COLUMN = re.compile(rf"(?:({ID}(?:\.{ID}){{0,2}})\.)?({ID})")
NONE = {"", "-", "--", "—", "——", "/", "无", "n/a", "na", "未定"}
DIRECT = {"直取", "直接取值", "直接映射", "直接取", "直接"}
BLANK = {"留空", "默认空", "置空", "空值", "默认置空", "为空", "取空", "null"}
DAY = {"当期数据日期", "当期日期", "本期数据日期", "批次日期", "报送日期"}


def clean(s):
    return unicodedata.normalize("NFKC", s or "").strip()


def ident(s):
    return clean(s).casefold()


def literal(text):
    """Accept only explicit, unconditional literals. E.g. a default for NULL is not a constant."""
    m = re.fullmatch(
        r"""(?:默认为?|默认值为?|取固定值|固定值|常量)\s*[:=]?\s*['"“‘]([^'"‘’“”\n]{1,96})['"”’]""",
        clean(text),
    )
    return m[1] if m else ""


def rules(text, referenced, value=""):
    t = ident(text)
    if t in NONE:
        return ("未填写", "")
    if not referenced:
        if t in BLANK:
            return ("置空", "")
        if t in DAY:
            return ("当期日期", "")
        if t == "常量" and value:
            return ("常量", value)
        if v := literal(text):
            return ("常量", v)
        if t.endswith(("部门", "部", "中心", "岗", "系统")) and not re.search(r"[（）()\n=]", t):
            return ("待访谈", "")
        return ("其他说明", "")
    if t in DIRECT:
        return ("直取", "")
    if t in ("日期转换", "转大写", "转小写", "去空格", "分转元"):
        return (t, "")
    return ("复杂加工", "")


def refs(system, table, column):
    """Resolve explicit identifiers, table aliases and newline lists without using filter text."""
    system = ident(system)
    if system in NONE or not re.fullmatch(r"[\w .()（）+/-]{1,100}", system):
        return [], "系统缺失或占位"
    names = {}
    for value in re.split(r"[\n,，、]", clean(table)):
        token = ident(value.partition("--")[0])
        if not token:
            continue
        match = TABLE.fullmatch(token)
        if not match or token in NONE:
            return [], "表名不明确"
        name, alias = match.groups()
        names.setdefault(name, set()).update((name, name.rsplit(".", 1)[-1], alias or ""))
    if not names:
        return [], "表缺失"
    pairs = []
    warning = ""
    for c in re.split(r"[\n,，、]", clean(column)):
        if not c.strip():
            continue
        m = COLUMN.fullmatch(ident(c))
        if not m:
            return [], "列名不明确"
        prefix, field = m.groups()
        valid = [k for k, v in names.items() if prefix in v]
        if len(valid) == 1:
            physical = valid[0]
        elif len(names) == 1:
            physical = next(iter(names))
            if prefix and len(prefix) > 2:
                warning = "表列限定冲突"
        else:
            return [], "多表别名未唯一解析"
        if len(physical) < 3 and physical == prefix:
            warning = "仅见短别名"
        pairs.append((system, physical, field))
    if not pairs:
        return [], "列缺失"
    return list(dict.fromkeys(pairs)), warning


def implicit_alias(table, column):
    match = TABLE.fullmatch(ident(table))
    if not match:
        return False
    for col in re.split(r"[\n,，、]", clean(column)):
        c = COLUMN.fullmatch(ident(col))
        if c and c[1] and c[1] not in (match[1], match[1].rsplit(".", 1)[-1], match[2]):
            return True
    return False


def answer(values, line, sheet="字段映射"):
    r = list(values) + [""] * 15
    has_source = any(ident(x) not in NONE for x in r[3:5])
    pairs, issue = refs(*r[2:5]) if has_source else ([], "")
    has_logic = any(ident(x) not in NONE for x in r[5:12])
    kind, value = rules(r[5], has_source, r[6])
    if any(r[6:12]) and kind != "常量":
        kind = "复杂加工"
    # A table and a column without a transform still support the source test.
    status = "未填答案"
    if not has_source and not has_logic and any(r[2:6]):
        status = "占位或未定"
    elif has_source and (not pairs or issue):
        status = issue or "来源待核"
    elif kind == "复杂加工" or len(pairs) > 1:
        status = "复杂加工"
    elif pairs and kind == "未填写":
        status = "缺少加工逻辑"
    elif pairs or kind in ("置空", "当期日期", "常量"):
        status = "明确"
    elif has_logic:
        status = kind
    return dict(
        line=line,
        refs=pairs,
        status=status,
        kind=kind,
        value=value,
        sourceNote=issue,
        implicitAlias=bool(pairs and not issue and implicit_alias(r[3], r[4])),
        rawSource=list(r[2:5]),
        rule=r[5],
        has_source=has_source,
        present=bool(any(r[2:12])),
        sheet=sheet,
    )
