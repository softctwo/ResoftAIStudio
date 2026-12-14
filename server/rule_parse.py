"""Conservative Chinese requirement matcher. Only complete, supported phrases become candidates."""

from __future__ import annotations

from collections import defaultdict
import re
import unicodedata
from . import quality_core, mapping_engine, rule_order
from .meeting_notes import names
from .rule_conditions import BLANK_TEXT as BLANK
from .standard_spec import digest

TOKEN = r"\ue000(\d+)\ue001"
PART = r"\ue000\d+\ue001"
ATOM = r"""['"“”‘’]?([0-9a-zA-Z_\-\u4e00-\u9fff]{1,48})['"“”‘’]?"""
NUMBER = r"(-?[0-9]{1,18}(?:\.[0-9]{1,8})?)"
REQUIRED = r"(?:为必填|(?:应(?:当)?|必须|须|需|务必)(?:填写|填报|非空|有值|必填|为非空)|必填|非空|不能为空|不得为空|不能空缺|不可为空|应有值|不能为空值|不得缺失|不允许为空|不应为空|不为空)"
UNIQUE = (
    r"(?:必须|应(?:当)?|须|需)?(?:唯一|保持唯一|确保唯一|不得重复|不允许重复|不可重复|不能重复|具有唯一性)"
)
EQUALITY = r"(?:应(?:当)?|必须|需|须)?(?:等于|为|=)"
CONDITION = r"(?:若|当|仅当|在)?"
EXCEPT = re.compile(
    r"例外|除非|原则上|暂缓|不适用|可不|如果|否则|依情况|除.+外|不含|之外|以外|排除|包括|含但|列举|除外|不属于|例如|不限于|仅供|不局限|示例|举例|豁免|不需要|无需|另行|但|尚未|或有|(?:参照|详见|按照).*(?:附件|附录|列表|表格)"
)
PREFIX = re.compile(
    r"^(?:第[一二三四五六七八九十百千万零〇两0-9]+条(?:之[一二三四五六七八九十0-9]+)?|[(][0-9一二三四五六七八九十]+[)]|[0-9一二三四五六七八九十]+[、.])[:、]?\s*"
)
WHY = {
    "required": "有值检查，空串与纯空格均命中。",
    "blank": "禁填字段只允许空串。空格、0 和 NULL 字样都算有值。",
    "blank_when": "适用且未满足全部例外条件时只允许空串。条件列空白或首尾有空格时列为待核。",
    "unique": "按原始文本逐行核对重复值，重复组全部命中。",
    "unique_with": "组合键按字段顺序组成，不去前导零。重复组全部命中。",
    "is": "按原始文本精确匹配指定值。",
    "enum": "逐个匹配封闭码表，保留前导零和大小写。",
    "required_if": "仅当触发字段精确匹配指定值时检查非空。",
    "required_when": "同一列匹配任一码，适用列同时满足才触发。全部例外条件成立才排除。请逐项核实原码和例外依据。",
    "length": "按字符数计长，不按字节。等于上限时通过。",
    "decimal": "核对总位数和小数位，不做舍入。",
    "money": "整数最多 16 位，小数最多 2 位，允许负数。",
    "nonnegative": "检验不小于零，金额整数最多 16 位、小数最多 2 位。",
    "date": "检查真实日历日期，格式 YYYY-MM-DD。",
    "date8": "检查真实日历日期，格式 YYYYMMDD。",
    "range": "含上下限。最多 18 位整数与 8 位小数。",
    **{
        k: f"检查列 {sign} 对照列。{rule_order.NOTE}。"
        for k, (_, _, sign, *_) in rule_order.OPERATIONS.items()
    },
    "not_after": "两侧均要求 YYYY-MM-DD 日历日期，允许同一天。",
    "equal": "按原始文本核对两列，前导零和大小写影响结果。",
    "sum": "分项与合计均按金额格式检查，精确求和，差一分也命中。",
}


def tokenise(fields):
    """A trie uses literal labels. Imported column names are never executable patterns."""
    words = defaultdict(set)
    for i, f in enumerate(fields):
        for nm in names(f["name"]):
            if len(nm) >= 2:
                words[nm].add(i)
        words[f["field"].casefold()].add(i)
    trie = {}
    for key, dest in words.items():
        if not key:
            continue
        node = trie
        for ch in key:
            node = node.setdefault(ch, {})
        node[None] = dest

    def ident(ch):
        return ch.isascii() and (ch.isalnum() or ch == "_")

    def tokenize(text):
        text = unicodedata.normalize("NFKC", text)
        if "\ue000" in text or "\ue001" in text:
            raise ValueError("条款含不可识别的保留文字，请核对来源")
        result = []
        hits = []
        ambiguous = []
        start = 0
        while start < len(text):
            node = trie
            dest = start + 1
            matched = None
            for i in range(start, len(text)):
                node = node.get(text[i].casefold())
                if not node:
                    break
                if None in node:
                    if (start and ident(text[start]) and ident(text[start - 1])) or (
                        i + 1 < len(text) and ident(text[i]) and ident(text[i + 1])
                    ):
                        continue
                    dest = i + 1
                    matched = node[None]
            if matched and len(matched) == 1:
                idx = next(iter(matched))
                if idx not in hits:
                    hits.append(idx)
                result.append(f"\ue000{idx}\ue001")
            else:
                if matched:
                    for v in sorted(matched)[:16]:
                        if v not in hits:
                            hits.append(v)
                    ambiguous.append(text[start:dest])
                result.append(text[start:dest])
            start = dest
        return "".join(result), [fields[i]["field"] for i in hits[:20]], list(dict.fromkeys(ambiguous))

    return tokenize


def simple_value(value):
    """Boolean or conditional fragments may never be compared as a single literal."""
    return not re.search(
        r"或者|或|和|与|且|以及|等(?:等|值|之类)?$|分别|之一|以[上下来]|低于|大于|不小于|不等|任一|均|包含|同时|否则|不能|应当|不得|必须|如果|时则|按照|按规定|(?:[A-Z0-9]+)(?:AND|OR)[A-Z0-9]+",
        value,
    )


def coded_when(value, col, ending=REQUIRED):
    """Only a complete conjunction of quoted codes with an optional explicit exception."""
    m = re.fullmatch(
        r"(?:当|若)\s*(.+?)\s*时\s*,?\s*(?:则\s*)?"
        + TOKEN
        + r"\s*"
        + ending
        + r"(?:\s*,\s*(?:但\s*)?(.+?)\s*(?:的)?除外)?",
        value,
    )
    if not m:
        return None

    def group(body):
        tests = []
        for part in re.split(r"并且|且", body):
            pair = re.fullmatch(TOKEN + r"\s*(?:=|为|等于)\s*(.+)", part.strip())
            if not pair:
                return ""
            codes = []
            for literal in re.split(r"或者|或|、", pair[2]):
                raw = literal.strip()
                if (
                    not raw
                    or (raw[0], raw[-1]) not in {("“", "”"), ("‘", "’"), ('"', '"'), ("'", "'")}
                    or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,31}", raw[1:-1])
                ):
                    return ""
                codes.append(raw[1:-1])
            name = col(pair[1])
            if not re.fullmatch(r"[\w.\-]{1,64}", name):
                return ""
            tests.append(name + "=" + "|".join(codes))
        return "&".join(tests)

    trigger = group(m[1])
    exception = group(m[3]) if m[3] else ""
    if not trigger or (m[3] and not exception):
        return None
    if ending == REQUIRED and not exception and "|" not in trigger and "&" not in trigger:
        return None
    return m[2], trigger + ("!" + exception if exception else "")


def date_operand(field, explicit=False):
    """not_after only handles real YYYY-MM-DD dates. A bare comparator is not a date signal."""
    typ = unicodedata.normalize("NFKC", field.get("type", "") or "").strip().upper()
    kind = mapping_engine._parse_type(typ)
    label = unicodedata.normalize("NFKC", field.get("name", "") or "")
    if re.search(
        r"YYYYMMDD|8位日期|八位日期|金额|余额|数量|利率|额度|天数|笔数|本金|费用|占比|时间戳", label, re.I
    ):
        return False
    if kind and kind.family == "date":
        return True
    if kind and (kind.family != "text" or kind.size and kind.size < 10):
        return False
    if typ and not kind and typ not in ("STRING", "TEXT", "字符型", "字符", "YYYY-MM-DD"):
        return False
    return bool(
        explicit
        or re.search(r"(?:日期|时点|日)(?:$|\s|\(|【)", label)
        or re.search(r"(?:^|_)(?:DATE|DT)(?:$|_)", field["field"], re.I)
    )


def infer(clause, fields, tokenize):
    original = clause["text"]
    text = PREFIX.sub("", unicodedata.normalize("NFKC", original).strip()).strip(" ;。\t\n")
    value, hits, ambiguous = tokenize(text)
    v = re.sub(r"\s+", "", value)
    found = []
    risks = []
    if ambiguous:
        risks.append("同名字段不唯一 · " + "、".join(ambiguous[:4]))
    if not hits:
        risks.append("缺少与当前接口一致的字段名称")

    def col(i):
        return fields[int(i)]["field"]

    coded = coded_when(value, col)
    prohibited = coded_when(value, col, BLANK)
    if not prohibited:
        simple = re.fullmatch(
            CONDITION
            + r"\s*"
            + TOKEN
            + r"\s*(?:=|为|等于)\s*([a-zA-Z0-9][a-zA-Z0-9_.-]{0,31})\s*时\s*,?\s*(?:则\s*)?"
            + TOKEN
            + r"\s*"
            + BLANK,
            value,
        )
        if simple and simple_value(simple[2]):
            prohibited = (simple[3], col(simple[1]) + "=" + simple[2])
    if re.search(r"[Ａ-Ｚａ-ｚ０-９]", original) and (
        prohibited or coded or ("时" in v and re.search(REQUIRED, v))
    ):
        risks.append("原文含全角代码或字符，请核实原始取值")
    if not (coded or prohibited) and EXCEPT.search(v):
        risks.append("含例外、附录或适用范围限制")
    if re.search(r"跨表|跨制度|勾稽|多张表|合并报表|同期|上期|去年|上月|上报期", v):
        risks.append("需跨表或跨期核对")

    def add(key, kind, arg="", skip=None):
        field = col(key)
        if kind in ("money", "nonnegative", "sum"):
            risks.append("请确认金额格式、单位和整数位限制")
        if kind in ("required_if", "required_when", "blank_when"):
            risks.append("请确认触发值与接口实际码值一致")
        if kind in ("blank", "blank_when"):
            risks.append("请核对禁填依据与接口空值表示，仅空串通过。可不填或无需填报须另行核实")
        if kind in rule_order.OPERATIONS:
            risks.append("请核实两列币种、单位和统计口径。对照列缺失时会命中，另行确认检查列的必填要求")
        if kind == "not_after":
            risks.append("请确认两个日期字段的格式")
        if skip is None:
            skip = kind not in (
                "blank",
                "blank_when",
                "required",
                "required_if",
                "required_when",
                "unique",
                "unique_with",
            )
        ident = "DQ-" + digest([clause["id"], field, kind, arg])[:9].upper()
        rule = dict(
            id=ident, field=field, check=kind, arg=arg, message=original[:180], level="阻断", skipBlank=skip
        )
        try:
            quality_core.normalize([rule], [f["field"] for f in fields])
        except ValueError as exc:
            risks.append("规则参数需要核对 · " + str(exc))
            return
        found.append(rule)

    if not risks:
        if prohibited:
            add(prohibited[0], "blank_when", prohibited[1])
        elif m := re.fullmatch(TOKEN + BLANK, v):
            add(m[1], "blank")
        elif coded:
            add(coded[0], "required_when", coded[1])
            risks.append("组合条件须核实各列码表、例外适用范围与边界样例")
        elif m := re.fullmatch(
            CONDITION + TOKEN + r"(?:=|为|等于)" + ATOM + r"(?:时|的|情况下),?(?:则)?" + TOKEN + REQUIRED, v
        ):
            literal = m[2]
            raw_value = re.fullmatch(
                CONDITION
                + r"\s*"
                + TOKEN
                + r"\s*(?:=|为|等于)\s*(.*?)\s*(?:时|的|情况下)\s*,?\s*(?:则\s*)?"
                + TOKEN
                + r"\s*"
                + REQUIRED,
                value,
            )
            quoted = {
                literal,
                "“" + literal + "”",
                "‘" + literal + "’",
                '"' + literal + '"',
                "'" + literal + "'",
            }
            if raw_value and raw_value[2] in quoted and simple_value(literal):
                add(m[3], "required_if", col(m[1]) + "=" + m[2])
            else:
                risks.append("多值或复合触发条件需要人工核实")
        elif m := re.fullmatch(
            TOKEN + r"(?:应|须|必须)?(?:满足)?" + REQUIRED + r"(?:且|并且|并|,)" + UNIQUE, v
        ):
            add(m[1], "required")
            add(m[1], "unique")
        elif m := re.fullmatch(TOKEN + REQUIRED, v):
            add(m[1], "required")
        elif m := re.fullmatch(TOKEN + UNIQUE, v):
            add(m[1], "unique")
        elif m := re.fullmatch(
            r"("
            + PART
            + r"(?:(?:、|和|与|\+|,|及)"
            + PART
            + r"){1,7})(?:的)?(?:组合|联合|组合键|联合主键)(?:值)?"
            + UNIQUE,
            v,
        ):
            keys = re.findall(TOKEN, m[1])
            add(keys[0], "unique_with", "|".join(col(k) for k in keys[1:]))
        elif m := re.fullmatch(
            r"(" + PART + r"(?:(?:、|和|与|,|及)" + PART + r"){1,11})(?:均|都)" + REQUIRED, v
        ):
            for key in re.findall(TOKEN, m[1]):
                add(key, "required")
        elif m := re.fullmatch(
            TOKEN
            + r"(?:的)?(?:最大|字符)?长度(?:应|须)?(?:不大于|不得超过|不超过|小于等于|上限为|最多为|<=|为上限)([0-9]{1,5})(?:位|个字符|字符)",
            v,
        ):
            add(m[1], "length", m[2])
        elif m := re.fullmatch(
            TOKEN
            + r"(?:的)?(?:字段)?(?:数据)?(?:格式|类型|精度)?(?:应|须|必须)?(?:为|采用|使用|是|:)(?:DECIMAL|NUMERIC|NUMBER)\(([0-9]{1,2}),([0-9]{1,2})\)",
            v,
            re.I,
        ):
            add(m[1], "decimal", m[2] + "|" + m[3])
        elif m := re.fullmatch(
            TOKEN
            + r"(?:的)?(?:日期)?(?:格式)?(?:应(?:当)?|必须|须)?(?:符合|采用|使用|按|为|是|:)(YYYYMMDD|YYYY-MM-DD)(?:格式)?(?:填报|报送)?",
            v,
            re.I,
        ):
            add(m[1], "date8" if "-" not in m[2] else "date")
        elif m := re.fullmatch(
            TOKEN
            + r"(?:的)?(?:币种代码|取值|码值)?(?:应(?:当)?|必须|须|只可|仅可|只能|仅允许|限定)?(?:为|是|取|限定为|限于|取值为|:)(.+)",
            v,
        ):
            options = re.split(r"、|,|\||或", m[2])
            if (
                1 < len(options) <= 40
                and all(
                    re.fullmatch(
                        r"""(?:[a-zA-Z0-9_-]{1,16}|['"“‘][a-zA-Z0-9_\-\u4e00-\u9fff]{1,16}['"”’])""", x
                    )
                    for x in options
                )
                and not re.search(
                    "等|以及|其他|之一|包括但|允许|之外|时|如果|若|应|超过|必须|填写|填报|不得|不可|为空|大于|小于|限制|低于|高于",
                    m[2],
                )
            ):
                add(m[1], "enum", "|".join(re.fullmatch(ATOM, x)[1] for x in options))
            elif x := re.fullmatch(r"(?:固定)?['\"“‘]?([A-Za-z0-9_-]{1,40})['\"”’]?", m[2]):
                if not re.search(r"[a-zA-Z0-9_]\s+[a-zA-Z0-9_]", value) and simple_value(x[1]):
                    add(m[1], "is", x[1])
        if not found:
            if m := re.fullmatch(
                TOKEN + r"(?:应(?:当)?|必须|须)?(?:固定值为|固定为|恒为|统一填报|固定填报|等于|=)" + ATOM, v
            ):
                if simple_value(m[2]):
                    add(m[1], "is", m[2])
                else:
                    risks.append("固定值包含复合表述，请核实")
            elif m := re.fullmatch(
                TOKEN
                + r"(?:应|必须|须)?(?:为非负数|为非负金额|非负|不得为负(?:值|数)?|不小于0|不得小于0|>=0|大于等于0)",
                v,
            ):
                if re.search(
                    r"金额|余额|本金|费用|利息|总额|数额|余款|价款|[a-z]amt|balance|amount",
                    fields[int(m[1])]["name"] + col(m[1]),
                    re.I,
                ):
                    add(m[1], "nonnegative")
                else:
                    risks.append("非金额字段的非负限制需要手工设计上下界")
            elif m := re.fullmatch(
                TOKEN
                + r"(?:的)?(?:取值范围|范围)?(?:应|必须|须)?(?:为|在|是|介于|:)?(?:\[)?"
                + NUMBER
                + r"(?:至|到|,|~|和)"
                + NUMBER
                + r"(?:\])?(?:之间)?(?:[,(]?(?:含两端|含端点|含上下限|含)\)?)?",
                v,
            ):
                if "[" in v and "]" in v or "含" in v:
                    add(m[1], "range", m[2] + "|" + m[3])
                else:
                    risks.append("区间是否包含两个端点尚未明确")
            elif m := re.fullmatch(
                TOKEN
                + r"(?:应当|应|须|必须|需)?(不晚于|不得晚于|不能晚于|不应晚于|早于或等于|"
                + rule_order.PATTERN
                + ")"
                + TOKEN,
                v,
            ):
                explicit = "晚于" in m[2] or "早于" in m[2]
                left, right = fields[int(m[1])], fields[int(m[3])]
                check = rule_order.kind(m[2])
                if left["field"] == right["field"]:
                    risks.append("检查字段不能和对照字段相同")
                elif (
                    explicit
                    or check == "number_le"
                    and m[2] in ("<=", "≤", "不大于", "小于等于", "小于或等于")
                ) and all(date_operand(x, explicit) for x in (left, right)):
                    add(m[1], "not_after", col(m[3]))
                elif explicit:
                    risks.append("请核对两列的日期格式，不能直接按 YYYY-MM-DD 判断先后")
                elif issue := rule_order.caution(left, right):
                    risks.append(issue)
                else:
                    add(m[1], check, col(m[3]))
            elif m := re.fullmatch(TOKEN + r"(?:应|须|必须)?与" + TOKEN + r"(?:一致|相同|相等)", v):
                add(m[1], "equal", col(m[2]))
            elif m := re.fullmatch(TOKEN + EQUALITY + TOKEN + r"(?:一致|相同|相等)?", v):
                add(m[1], "equal", col(m[2]))
            elif m := re.fullmatch(
                TOKEN
                + r"(?:应(?:当)?|须|必须)?(?:等于|=|为)("
                + PART
                + r"(?:(?:、|和|与|\+|,|及)"
                + PART
                + r"){1,7})(?:的)?(?:之和|之合|合计|总和|相加)?",
                v,
            ):
                if "+" in v or re.search("之和|之合|合计|总和|相加", v):
                    add(m[1], "sum", "|".join(col(i) for i in re.findall(TOKEN, m[2])))
    if not found and not risks:
        risks.append("原文不能完整转换为现有的检查，请人工核对")
    if found and any(r["skipBlank"] for r in found):
        if not any(r["check"] == "required" for r in found):
            risks.append("按单独的必填规则管理空值，当前检查仅覆盖有值记录")
    return dict(
        rules=found, related=hits, alerts=list(dict.fromkeys(risks)), reasons=[WHY[r["check"]] for r in found]
    )
