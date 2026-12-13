"""Same-record numeric bounds. Words are parsed as whole operators, never as SQL or expressions."""

from __future__ import annotations
from decimal import Decimal
import operator
import re
import unicodedata

# Label, textual indicator, symbol, comparison, example reference.
OPERATIONS = {
    "number_le": (
        "数值不大于",
        r"<=|≤|小于(?:或)?等于|不大于|不得大于|不应大于|不得超过|不超过|不应超过|不能超过|不高于|不得高于|至多为",
        "≤",
        operator.le,
        "核准额度",
    ),
    "number_ge": (
        "数值不小于",
        r">=|≥|大于(?:或)?等于|不小于|不得小于|不应小于|不低于|不得低于|不应低于|至少为",
        "≥",
        operator.ge,
        "最低余额",
    ),
    "number_lt": ("数值小于", r"<|小于|低于|少于", "<", operator.lt, "上限"),
    "number_gt": ("数值大于", r">|大于|高于|超过|多于", ">", operator.gt, "下限"),
}
PATTERN = "|".join(row[1] for row in OPERATIONS.values())
SYNTAX = re.compile(r"-?([0-9]{1,38})(?:\.([0-9]{1,38}))?")
NOTE = "两列各最多 38 位数字，不含负号和小数点，按同单位十进制比较，不做舍入"


def kind(phrase):
    return next((k for k, (_, pattern, *_) in OPERATIONS.items() if re.fullmatch(pattern, phrase)), "")


def valid(text):
    match = SYNTAX.fullmatch(text)
    return bool(match and len(match[1]) + len(match[2] or "") <= 38)


def predicate(field, check, arg):
    _, _, symbol, compare, _ = OPERATIONS[check]

    def evaluate(index, row):
        left, right = row[field], row[arg]
        if not valid(right):
            return (
                False,
                f"对照列 {arg} 为空" if not right.strip() else f"对照列 {arg} 须为最多 38 位的十进制数",
            )
        if not valid(left):
            return False, f"检查列 {field} 须为最多 38 位的十进制数"
        return compare(Decimal(left), Decimal(right)), f"应满足 {field} {symbol} {arg}，对照值 {right}"

    return evaluate


def norm(text):
    return unicodedata.normalize("NFKC", text or "").upper().strip()


def numeric(field):
    from .mapping_engine import _parse_type

    spec = norm(field.get("type"))
    data = _parse_type(spec)
    if not data or data.family not in ("int", "decimal"):
        return False
    if (data.size or 0) > 38 or spec.split("(")[0].strip() in ("REAL", "FLOAT", "DOUBLE"):
        return False
    label, key = norm(field.get("name")), norm(field.get("field"))
    if re.search(
        r"日期|时间戳|时点|YYYY|年月|报送日|到期日|起息日|放款日|发放日|编号|证号|证件|账号|代码|编码|标志",
        label,
    ):
        return False
    return not re.search(r"(?:^|_)(?:DATE|DAY|DT|ID|NO|CODE|KEY|FLAG|YYYYMMDD)(?:$|_)", key)


def dimensions(field):
    label = norm(field.get("name"))
    metalabel = label + " " + norm(field.get("field"))
    # A known scale or denomination on just one side is a reason to stop.
    units = re.findall(
        r"万亿元|亿元|千万元|百万元|十万元|万元|千元|百元|美元|欧元|日元|港元|人民币元|元|美分|人民币分|百分点|基点|%|‰|万笔|万户|万人|万元人民币"
        r"|(?<=[(【\s])(?:分|角|笔|户|人|天|日|月|年|件|份)(?=[)】\s]|$)"
        r"|(?<![A-Z])(?:USD|CNY|RMB|HKD|JPY|EUR|GBP|BPS?|PCT|YUAN|FEN|CENT|CENTS)(?![A-Z])",
        metalabel,
    )
    families = set()
    for pattern, family in (
        (r"金额|余额|本金|利息|费用|总额|额度|限额|价款|(?:^|_)(?:BAL|AMT|AMOUNT|BALANCE)(?:$|_)", "金额"),
        (r"占比|比率|利率|比例|折扣率|(?:^|_)(?:RATE|RATIO)(?:$|_)", "比例"),
        (r"笔数|数量|户数|人数|次数|(?:^|_)(?:CNT|COUNT)(?:$|_)", "计数"),
        (r"天数|日数|(?:^|_)DAYS(?:$|_)", "天数"),
    ):
        if re.search(pattern, label) or re.search(pattern, norm(field.get("field"))):
            families.add(family)
    return set(units), families


def caution(a, b):
    if a["field"] == b["field"]:
        return "检查字段不能和对照字段相同"
    if not numeric(a) or not numeric(b):
        return "请先确认两列的数值类型和单位或日期格式，再确定比较方式"
    left, family = dimensions(a)
    right, other = dimensions(b)
    if left != right or len(family | other) > 1:
        return "两列单位、币种或业务含义存在差异，请先核实换算和取数口径"
    return ""


def consistency(rules, domains):
    """Reject impossible joint nonblank numeric bounds before signing a rulebook.

    Orient every edge from the smaller to the larger column. Strongly connected
    sets must be equal, so a strict edge within such a set makes it infeasible.
    A single topological pass over the collapsed graph propagates the smallest
    possible lower bounds, intersecting ranges and finite numeric options.
    This deliberately does not solve decimal scales or conditional rules.
    """
    if not any(r["check"] in OPERATIONS for r in rules):
        return
    from collections import defaultdict

    edges = defaultdict(list)
    numeric_fields = set()
    for r in rules:
        a, b, op = r["field"], r["arg"], r["check"]
        if op in OPERATIONS:
            numeric_fields.update([a, b])
            if op in ("number_ge", "number_gt"):
                a, b = b, a
            edges[a].append((b, op in ("number_lt", "number_gt"), r["id"]))
        if op == "equal":
            edges[a].append((b, False, r["id"]))
            edges[b].append((a, False, r["id"]))

    def reachable(start):
        seen = set()
        stack = [start]
        while stack:
            v = stack.pop()
            if v not in seen:
                seen.add(v)
                stack.extend(target for target, _, _ in edges[v])
        return seen

    reach = {f: reachable(f) for f in sorted(numeric_fields)}
    for col in sorted(set.union(*reach.values()) - numeric_fields):
        reach[col] = reachable(col)
    groups = {f: tuple(sorted(g for g in reach[f] if f in reach[g])) for f in reach}
    # All descendants of a distinct group have a strictly smaller reachable set.
    order = sorted(set(groups.values()), key=lambda g: (-len(reach[g[0]]), g))
    for g in order:
        for field in g:
            for target, strict, rid in edges[field]:
                if strict and target in g:
                    raise ValueError(
                        f"{rid} · {field} 必须小于 {target}，但其他检查已要求反向关系。请核对循环比较 "
                        + "、".join(g)
                    )

    within = defaultdict(list)
    for r in rules:
        within[r["field"]].append(r)
    extreme = Decimal("9" * 38)
    floors = {}
    for group in order:
        floor = floors.get(group, (Decimal("-" + "9" * 38), False))
        ceiling = extreme
        finite = None
        for field in group:
            if field in domains:
                candidates = {Decimal(x) for x in domains[field] if valid(x)}
                finite = candidates if finite is None else finite & candidates
            for rule in within[field]:
                if rule["check"] == "range":
                    lo, hi = map(Decimal, rule["arg"].split("|"))
                    floor = max(floor, (lo, False))
                    ceiling = min(ceiling, hi)
                elif rule["check"] == "nonnegative":
                    floor = max(floor, (Decimal(0), False))
                elif rule["check"] == "date":
                    raise ValueError(field + " 既要求 YYYY-MM-DD 日期又参与数值比较，请核实格式")
        if finite is not None:
            feasible = [v for v in finite if (v, False) >= floor and v <= ceiling]
            if not feasible:
                raise ValueError("、".join(group) + " 的固定值或枚举与数值比较没有共同允许值")
            floor = (min(feasible), False)
        if floor > (ceiling, False):
            raise ValueError("、".join(group) + " 的数值区间与其他字段的比较相矛盾，请检查边界和比较方向")
        for field in group:
            for target, strict, _ in edges[field]:
                dest = groups[target]
                if dest != group:
                    pushed = floor[0], floor[1] or strict
                    floors[dest] = max(floors.get(dest, pushed), pushed)
