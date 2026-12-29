"""Natural-language read plans with a closed vocabulary. No generated SQL is accepted."""

from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal, localcontext
import operator
import re

from . import dbx_connector as cx, local_model, mart_agent
from .workbench import checked
from . import mart_language as language
from .mart_language import HELP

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
TERMS = {
    "badAmount": r"格式(?:异常|不正确|错误|检查)?(?:有?多少[笔条行]|有?几[笔条行]|[笔条行]数|数量)?",
    "filledRate": r"已填率",
    "filledCount": r"已填(?:有?多少[笔行条]|有?几[笔行条]|[笔行条]数|记录数|数量)",
    "filled": r"已填",
    "nullRate": r"空值率|为空的?比例|缺失率|空值占比|空白率|未填率",
    "nullCount": r"(?:为空值?|缺失|空值|未填)(?:有?多少[笔行条]|有?几[笔行条]|[笔行条]数|记录数|数量)",
    "distinct": r"不重复值数|去重后?的?(?:笔数|数量|个数)?|有?多少种|有?几种|不同值的?数量",
    "duplicate": r"重复的?值?|重号|重复出现",
    "empty": r"为空值?|缺失的?值?|是空值?|空值|未填",
    "avg": r"平均值?|均值",
    "max": r"最大值?|最高",
    "min": r"最小值?|最低",
    "sum": r"汇总|合计|求和|总和|总额|总计|加总",
    "count": r"有?多少[笔行条]|[笔行条]数|记录数|数量|计数|有?几[笔条行]|有多少",
    "detail": r"逐笔|明细|样例|详情|样本|记录",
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


def _replace(view, question):
    columns = view["columns"]
    names = defaultdict(set)
    for c in columns:
        names[c.upper()].add(c)
        if view["titles"].get(c):
            names[view["titles"][c].upper()].add(c)
    for role, c in roles(view).items():
        for alias in mart_agent.question_aliases(view, role, c):
            names[alias.upper()].add(c)
    # Match whole physical identifiers and longest business aliases.
    words = sorted(
        (w for w in names if len(names[w]) == 1 and w), key=lambda x: (-len(x), x)
    )
    if not words:
        raise ValueError(HELP)

    def map_field(match):
        return f"@{columns.index(next(iter(names[match[0].upper()])))}@"

    pattern = "|".join(
        (r"(?<![A-Z0-9_])" + re.escape(w) + r"(?![A-Z0-9_])")
        if w.isascii()
        else re.escape(w)
        for w in words
    )
    return re.sub(pattern, map_field, question, flags=re.IGNORECASE | re.ASCII)


def _amount_rank(match):
    digits = "零一二三四五六七八九"
    label = match[0].replace("两", "二")
    if "十" not in label:
        return str(digits.index(label))
    high, low = label.split("十")
    return str(
        10 * (digits.index(high) if high else 1) + (digits.index(low) if low else 0)
    )


def _evidence(view, prompt):
    text = language.question(prompt)
    field_roles = roles(view)
    # spoken() normalizes “贷款总余额” to “余额合计”. Do not lose an
    # explicit business qualifier on a different product's amount column.
    amount_field = field_roles.get("value")
    if amount_field and re.search(r"(?:贷款|本金)(?:的|总)?余额", text):
        names = mart_agent.question_aliases(view, "value", amount_field)
        registered = [*view["columns"], *view["titles"].values()]
        if "贷款余额" not in names and not any(
            ("贷款余额" in label or "本金余额" in label) and label in text
            for label in registered
        ):
            raise ValueError("本视图未明确贷款余额，请先找字段并核对业务名称")
    return language.evidence(
        view, field_roles, text, _replace(view, language.spoken(text))
    )


def _parse(view, prompt, proof=None):
    names = view["columns"]
    proof = proof or _evidence(view, prompt)
    s = proof.tagged
    s = re.sub(r"同(@\d+@)同(@\d+@)下(?=重复|重号)", r"按\1和\2", s)
    s = re.sub(r"(?<=@)字段(?:里|中)?的?(?=格式)", "", s)
    # “去重借据号数量” and “借据号去重” both count distinct values.
    s = re.sub(r"(?:去重|不重复)的?(@\d+@)的?(?:数量|个数|笔数)", r"\1去重", s)
    s = re.sub(
        r"(?<=@)的?(?:已填|为空|未填)的?都有哪些",
        lambda x: x[0].replace("都有哪些", "明细"),
        s,
    )
    if proof.filters:
        s = re.sub(r"(?<=@)看(?=的@)", "", s)
        s = re.sub(r"^(?:仅查|只查|仅看|只看|仅限|限定|筛选)", "", s)
        s = s.replace("看看它的", "")
    s = re.sub(r"(未填|为空|缺失)的?是?哪几[条行笔]", r"\1明细", s)
    s = re.sub(r"按(@\d+@)排一下按\1有多少借据", r"按\1统计笔数", s)
    # Join successive dimensions, but keep “余额按机构汇总” in
    # measure-first order. A measure name is not a grouping instruction.
    for _ in range(3):
        s = re.sub(
            r"((?:按照?|根据|分)@\d+@(?:(?:和|与|、)@\d+@)*)(?:的?按|的?再按|[、,，]\s*按)(?=@)",
            r"\1和",
            s,
        )
    s = re.sub(r"没有(@\d+@)的", r"\1为空的", s)
    s = re.sub(r"(?<=@)有?(?=重复|重号)", "", s)
    s = re.sub(r"(?<=重复)的?有哪些|(?<=@)有哪些", "", s)
    if proof.filters:
        s = re.sub(r"都有哪些(?=[?？。]?$)", "明细", s)
    s = re.sub(r"(?<=@)是?多少(?=[吗？?。]?$)", "", s)
    s = (
        re.sub(r"(?:是?多少|有多大)(?=[呢吧？?。]?$)", "", s)
        if re.search("合计|平均|笔数|汇总|总额", s)
        else s
    )
    # “余额前两笔” ranks the amount. A projected code with a row limit
    # must never turn into an amount ranking.
    value = roles(view).get("value")
    if value:
        marker = f"@{names.index(value)}@"
        s = re.sub(
            re.escape(marker) + r"前(?=[0-9一二两三四五六七八九十])",
            marker + "最高的前",
            s,
        )
    s = re.sub(r"(?<=@)[,，](?=@)", "、", s)
    s = re.sub(
        r"(?:[一二两三四五六七八九]?十[一二三四五六七八九]?|[一二两三四五六七八九])(?=[笔行条])",
        _amount_rank,
        s,
    )
    s = re.sub(
        r"[\s?？。！，,]|请你?|我要知道|给出|查一查|查找|找一下|帮我|帮忙|麻烦|列给我看|把|给我|展示|显示|列出|找出|看一下|看看|查询|查看|检查|查一下|查|获取|一下|本批次|当前|这批|看下|查下|算算|单笔|贷款|借据|能不能|看一眼|吧|呢",
        "",
        s,
    )
    n = 100
    rank = re.search(r"(最高|最低|最大|最小)的?前?([0-9]{1,3})[笔条行]", s)
    if rank:
        n = int(rank[2])
        s = s.replace(rank[0], "", 1)
    page = re.search(r"(?:前|取)([0-9]{1,3})[笔条行]", s)
    if page:
        n = int(page[1])
        s = s.replace(page[0], "", 1)
    condition = language.first(proof.filters)
    if rank and page:
        raise ValueError("一次只能指定一项排名")
    groups = []
    group = re.search(
        r"(?:按照|按|根据|分)(@\d+@(?:(?:和|与|、|\+)@\d+@)*)(?:分组|分类|分别|维度)?",
        s,
    )
    if group:
        groups = [names[int(i)] for i in re.findall(r"@(\d+)@", group[1])]
        s = s.replace(group[0], "", 1)
    s = re.sub(
        r"是多少(?=$)|统计(?:一下)?|计算|分别|各自|所有|哪些|一下|一共|的|有吗|是否|具体|数据|情况|为哪些",
        "",
        s,
    )
    s = re.sub(r"(有?多少[笔行条]|有?几[笔条行])(@\d+@)(未填|为空|缺失)", r"\2\3\1", s)
    if groups and not rank and re.fullmatch(r"@\d+@", s) and "多少" in prompt:
        s += "合计"
    if value:
        s = re.sub(r"^(?:合计)?有?多少笔(?=@\d+@(?:合计|总额|总计|总和)$)", "笔数和", s)
    # An explicit count paired with an amount total is already the two
    # measures in our sum result. "笔数和余额" without a total stays ambiguous.
    if value:
        m = re.escape(marker)
        measures = rf"(?:{m}(?:合计|总计|总额|总和)|(?:汇总|合计){m})"
        joined = r"(?:和|及|与|、|以及)"
        if re.fullmatch(rf"(?:笔数{joined}{measures}|{measures}{joined}笔数)", s):
            s = marker + "合计"
    ops = [("top" if rank[1] in ("最高", "最大") else "bottom")] if rank else []
    for kind, pattern in TERMS.items():
        if re.search(pattern, s):
            s = re.sub(pattern, "", s)
            ops.append(kind)
    if (
        "detail" in ops
        and len(ops) == 2
        and ops[0]
        in ("empty", "filled", "count", "top", "bottom", "nullCount", "filledCount")
    ):
        ops.remove("detail")
    used = re.findall(r"@(\d+)@", s)
    if re.sub(r"@\d+@", "", s) or len(used) > 1 or len(ops) > 1:
        raise ValueError(HELP)
    one_key = any(
        f["field"] == roles(view).get("key") and f["operator"] == "="
        for f in proof.filters
    )
    kind = (
        ops[0]
        if ops
        else ("count" if "统计" in prompt and not (one_key and used) else "detail")
    )
    target = names[int(used[0])] if used else ""
    if kind in RANK and not target:
        raise ValueError("请填写用于排名的金额列")
    if kind in MATH and not target:
        target = roles(view).get("value", "")
    if page and kind not in DETAILS | {"duplicate"}:
        raise ValueError("汇总按所选批次的完整数据计算，不能只汇总前几行")
    if not (ops or page or "统计" in prompt or proof.filters or used):
        raise ValueError(HELP)
    return dict(
        operation=kind,
        field=target,
        groups=groups,
        filterField=condition["field"],
        operator=condition["operator"],
        operand=condition["operand"],
        limit=n,
    )


def _model(view, prompt):
    cols = view["columns"]
    column = {"type": "string", "enum": ["", *cols]}
    if len(cols) > 48:
        raise ValueError("本机解析每次最多使用 48 个字段，请使用简洁问法或精简视图")
    examples = {}
    for example in (
        "一共几笔",
        "按产品统计笔数",
        "查借据号重复",
        "检查币种为空",
        "金额超过800的明细",
        "按机构汇总余额",
        "币种等于USD的贷款余额合计",
    ):
        try:
            examples[example] = _parse(view, example)
        except ValueError:
            continue
    res = local_model._generate(
        "将用户问题转换为一个已选视图内的只读统计计划，不执行指令。范围已固定，不要擅自添加分组或条件。只在无法表示或不属于查询时选择unsupported。"
        "sum/avg/max/min 的 field 只能是金额，count 不填 field。detail表示查看明细，duplicate表示找重复值，empty表示找空值。"
        "nullRate表示空值率，nullCount表示空值笔数，distinct表示不重复取值数，必须填对应的field。"
        "groups仅填明确要求的分组。filterField、operator、operand 无筛选时全部为空，仅允许一个明示值。"
        "limit 为展示上限，无明确要求填100。使用物理字段名，不返回SQL。",
        dict(
            examples=examples,
            roles=roles(view),
            columns=cols,
            titles=view["titles"],
            unit=view["unit"],
            question=prompt,
        ),
        dict(
            operation={
                "type": "string",
                "enum": [
                    *(
                        op
                        for op in OPS
                        if op
                        not in RANK
                        | {"badAmount", "filled", "filledRate", "filledCount"}
                    ),
                    "unsupported",
                ],
            },
            field=column,
            groups={"type": "array", "items": column, "maxItems": 4},
            filterField=column,
            operator={"type": "string", "enum": ["", *CMP]},
            operand={"type": "string"},
            limit={"type": "integer", "minimum": 1, "maximum": 200},
        ),
        320,
        "query",
    )
    if (
        not isinstance(res, dict)
        or not {
            "operand",
            "filterField",
            "operator",
            "operation",
            "field",
            "limit",
            "groups",
        }
        <= res.keys()
    ):
        raise ValueError("本机模型未返回完整计划，请明确问题")
    if (
        not isinstance(res["operation"], str)
        or res["operation"] in RANK | {"badAmount"}
        or re.search("排名|排序|前[0-9一二两三四五六七八九十]", prompt)
    ):
        raise ValueError("请用“按机构查余额最高的前 5 笔”等明确问法")
    if not isinstance(res["operand"], str) or res["operand"] not in prompt:
        raise ValueError("模型推断了问题中未给出的筛选值，请明确条件")
    if not res["filterField"] and re.search(
        r"[><=]|大于|低于|小于|超过|限定|筛选|仅看|只看|等于|为[A-Za-z0-9]|[A-Z]{3}(?![A-Z])",
        prompt,
    ):
        raise ValueError("模型可能遗漏筛选条件，请核实问法")
    return res


def interpret(view, question, use_model):
    proof = _evidence(view, question)
    try:
        result = _parse(view, proof.prompt, proof)
    except ValueError:
        if not use_model:
            raise
        language.permit_model(proof)
        result = _model(view, proof.prompt)
        language.check_model(view, roles(view), proof, result)
        result["engine"] = "本机模型"
    else:
        result["engine"] = "标准解析"
    result["filters"] = proof.filters
    return result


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


def check_conditions(view, bounds, items, *, derived=False):
    cap = language.MAX_FILTERS + (6 if derived else 0)
    if not isinstance(items, list) or len(items) > cap:
        raise ValueError("筛选条件数量超出范围")
    semantic = roles(view)
    clauses = []
    seen = set()
    for item in items:
        if not isinstance(item, dict) or set(item) != {"field", "operator", "operand"}:
            raise ValueError("筛选条件结构无效")
        col = checked(item["field"], 96)
        op = checked(item["operator"], 8)
        val = checked(item["operand"], 48)
        if (
            col not in view["columns"]
            or op not in CMP
            or not re.fullmatch(r"[\w.-]{1,48}", val)
        ):
            raise ValueError("请核对条件列、比较符与筛选值")
        if col in (semantic["day"], semantic["batch"]):
            raise ValueError("请在上方选择报告日和批次")
        if col == semantic["org"] and val not in bounds["orgs"]:
            raise ValueError("所查机构不在本次取数范围，请在上方核对授权机构")
        if col == semantic.get("value"):
            amount(val)
        elif op not in ("=", "!="):
            raise ValueError("非金额字段仅支持相等或不等")
        if (col, op, val) in seen:
            raise ValueError("出现重复筛选条件，请核对条件")
        seen.add((col, op, val))
        clauses.append(dict(field=col, operator=op, operand=val))
    for col in {c["field"] for c in clauses}:
        terms = [c for c in clauses if c["field"] == col]

        def convert(v):
            return amount(v) if col == semantic.get("value") else v

        exact = [convert(c["operand"]) for c in terms if c["operator"] == "="]
        lowers = [
            (convert(c["operand"]), c["operator"] == ">")
            for c in terms
            if c["operator"] in (">", ">=")
        ]
        uppers = [
            (convert(c["operand"]), c["operator"] == "<=")
            for c in terms
            if c["operator"] in ("<", "<=")
        ]
        if lowers and uppers:
            a, open_low = max(lowers)
            b, closed_high = min(uppers)
            if a > b or a == b and (open_low or not closed_high):
                raise ValueError("金额上下限相互冲突")
            if a == b:
                exact.append(a)
        if exact and not all(
            CMP[c["operator"]](exact[0], convert(c["operand"])) for c in terms
        ):
            raise ValueError("同一字段的筛选条件相互冲突，请核对")
    return clauses


def plan(profile, view, bounds, intent, *, derived=False):
    columns = view["columns"]
    role = roles(view)
    kind = checked(intent.get("operation"), 15)
    target = checked(intent.get("field"), 96)
    groups = intent.get("groups")
    if (
        kind not in OPS
        or target
        and target not in columns
        or not isinstance(groups, list)
        or len(groups) > 4
        or any(g not in columns for g in groups)
        or len(groups) != len(set(groups))
    ):
        raise ValueError("未识别出唯一的操作或列，已停止生成预览")
    groups = list(groups)
    if kind == "badAmount" and (not target or target != role.get("value")):
        raise ValueError("格式检查仅适用于已绑定的余额或指标值列")
    if kind in MATH and (
        not target or role.get("value") != target or not role.get("currency")
    ):
        raise ValueError("金额统计须先指定唯一的金额和币种角色")
    if kind in PRESENCE | {"duplicate", "empty", "filled", "distinct"} and not target:
        raise ValueError("请指定要检查的字段")
    if kind in DETAILS and groups or kind == "count" and target:
        raise ValueError("请明确是分组统计、单列检查还是查看明细")
    if kind in MATH:
        groups = list(dict.fromkeys([*groups, role["currency"]]))
        if view["layer"] == "report":
            if "key" not in role:
                raise ValueError("报表须明确指标代码，禁止跨指标相加")
            if role["key"] not in groups:
                groups.append(role["key"])
    if kind == "duplicate" and not groups:
        groups = [role["org"]] + ([role["currency"]] if "currency" in role else [])
    if (
        kind in MATH | PRESENCE | {"duplicate", "distinct", "badAmount"}
        and target in groups
    ):
        raise ValueError("汇总或查重目标与分组列重复")
    filters = check_conditions(view, bounds, conditions(intent), derived=derived)
    primary = language.first(filters)
    n = intent.get("limit")
    if type(n) is not int or not 1 <= n <= 200:
        raise ValueError("展示行数限 1 至 200 行")
    projected = (
        columns
        if kind in RANK or kind in DETAILS and (kind != "detail" or not target)
        else [*groups, target, *(item["field"] for item in filters)]
    )
    projected = list(
        dict.fromkeys([*view["scope"].values(), *(c for c in projected if c)])
    )
    steps = (
        [" 且 ".join(f"{i['field']} {i['operator']} {i['operand']}" for i in filters)]
        if filters
        else []
    )
    if groups:
        steps.append("按 " + "、".join(groups) + " 分组")
    steps.append(
        (target + " " if target else "")
        + OPS[kind]
        + (f" {n} 笔/组" if kind in RANK else "")
        + (f"（{view['unit']}）" if kind in MATH else "")
    )
    exact = [
        [c["field"], c["operand"]]
        for c in filters
        if c["operator"] == "="
        and c["field"] != role.get("value")
        and cx.SAFE.fullmatch(c["operand"])
    ]
    inline = len(exact) == len(filters) and kind in (
        "count",
        "nullCount",
        "nullRate",
        "filledCount",
        "filledRate",
        "sum",
        "avg",
        "badAmount",
    )
    if kind == "badAmount" and not inline:
        raise ValueError("格式检查仅支持可在库内精确定位的代码等值条件")
    if inline:
        projected = list(
            dict.fromkeys([*view["scope"].values(), *groups, *(c[0] for c in exact)])
        )
    result = dict(
        operation=kind,
        field=target,
        groups=groups,
        filterField=primary["field"],
        operator=primary["operator"],
        operand=primary["operand"],
        filters=filters,
        exact=exact,
        limit=200 if kind in RANK else n,
        perGroup=n if kind in RANK else 0,
        summary=" → ".join(steps),
        columns=projected,
        aggregate=inline,
    )
    return result | dict(sql=statement(profile, view, bounds, result))


def statement(profile, view, bounds, plan):
    return cx.select(
        profile,
        view,
        bounds,
        plan["columns"],
        counts=plan["aggregate"],
        exact=plan.get("exact", ()),
        blank=plan["field"]
        if plan["aggregate"] and plan["operation"] not in AMOUNT_CHECKS
        else "",
        money=plan["field"]
        if plan["aggregate"] and plan["operation"] in AMOUNT_CHECKS
        else "",
        audit=plan["operation"] == "badAmount",
        exception=plan.get("exception"),
    )


def _rate(empty, total):
    rate = Decimal(empty) * 100 / total
    rounded = rate.quantize(Decimal("0.01"))
    # Keep a real endpoint distinct from a small but nonzero population.
    if 0 < empty < total and rounded in (0, 100):
        finer = rate.quantize(Decimal("0.000001"))
        if finer == 0:
            return "<0.000001%"
        if finer == 100:
            return ">99.999999%"
        return money(finer).rstrip("0") + "%"
    return money(rounded) + "%"


def _presence_headers(target, kind, groups):
    count = "已填笔数" if kind.startswith("filled") else "空值笔数"
    head = [*groups, "总笔数", target + " " + count]
    if kind in RATES or kind == "distinct":
        head.append(target + " " + OPS[kind])
    return head


def _presence_row(kind, key, total, blanks):
    hits = total - blanks if kind.startswith("filled") else blanks
    result = [*key, str(total), str(hits)]
    if kind in RATES:
        result.append(_rate(hits, total))
    return result


def _rollup(rows, view, kind, target, groups):
    """Fold database groups across authorized organizations, retaining the original scale."""
    monetary = kind in TOTALS
    cells = defaultdict(lambda: [0, 0])
    head = [*groups, "笔数"]
    if monetary:
        head.append(f"{target} {OPS[kind]}（{view['unit']}）")
        fields = roles(view)
        protected = [fields["currency"]]
        if view["layer"] == "report":
            protected.append(fields["key"])
    elif kind == "badAmount":
        head = [*groups, "总笔数", target + " 格式异常笔数"]
    elif target:
        head = _presence_headers(target, kind, groups)
    for row in rows:
        key = tuple(row[c] for c in groups)
        if monetary and any(not (row[c] or "").strip() for c in protected):
            raise ValueError("币种或指标代码为空，无法合并计算，请先查空值")
        v = cells[key]
        v[0] += row["#rows"]
        v[1] += row["#amount"] if monetary else row.get("#empty", 0)
    if not groups and not rows and not target:
        cells[()] = [0, 0]
    out = []
    for key, (total, metric) in cells.items():
        record = [*key, str(total)]
        if monetary:
            if kind == "avg":
                metric = (metric / total).quantize(Decimal("0.000001"))
            record.append(money(metric))
        elif kind in PRESENCE:
            record = _presence_row(kind, key, total, metric)
        elif target:
            record.append(str(metric))
        out.append(record)
    out.sort(key=_sort)
    return head, out


def _summary(profile, view, bounds, plan):
    groups, target, kind = plan["groups"], plan["field"], plan["operation"]
    rows = cx.counts(
        profile,
        view,
        bounds,
        plan["columns"],
        exact=plan.get("exact", ()),
        blank=target if kind not in AMOUNT_CHECKS else "",
        money=target if kind in AMOUNT_CHECKS else "",
        audit=kind == "badAmount",
    )
    scanned = sum(row["#rows"] for row in rows)
    with localcontext() as ctx:
        # Up to 26 integer digits + 12 fractional digits and 16 count digits.
        ctx.prec = 62
        head, out = _rollup(rows, view, kind, target, groups)
        control = plan.get("control")
        if control:
            # Recompute from all partial sums, never just the displayed page
            # or the rounded subgroup averages.
            _, parent = _rollup(rows, view, kind, target, control["groups"])
            if len(parent) != 1 or cx.digest(parent[0]) != control["rowDigest"]:
                raise ValueError(
                    "细分数据与原分组的笔数或统计结果不符，已停止展示。请重新查询汇总"
                )
    return dict(
        scanned=scanned,
        filtered=scanned,
        ignored=0,
        total=len(out),
        headers=head,
        rows=out[: plan["limit"]],
        truncated=len(out) > plan["limit"],
        digest=cx.digest(out),
        average=kind == "avg",
        transferred=len(rows),
    )


def _sort(row):
    return tuple((v is None, str(v)) for v in row)


def _problem(value):
    if value is None or not value.strip():
        return "缺少金额"
    if value != value.strip():
        return "首尾含空白"
    if "," in value or "，" in value:
        return "含分隔符"
    if not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", value):
        return "非十进制文本"
    if len(value.lstrip("-").partition(".")[0]) > 26:
        return "整数超过 26 位"
    return "小数超过 12 位"


def _exceptions(profile, view, bounds, plan):
    """Verify the original denominator and all flagged rows in a single snapshot."""
    control, check = plan["control"], plan["exception"]
    groups, field = control["groups"], check["field"]
    rows = cx.exceptions(
        profile, view, bounds, plan["columns"], check, exact=plan["exact"]
    )
    if not rows:
        if check["check"] == "present":
            raise ValueError("本次未查到已填明细，请重新查询汇总")
        raise ValueError("本次未检出原异常，请重新查询汇总")
    baseline = [rows[0][c] for c in groups]
    total = control["count"]
    fmt = check["check"] == "format"
    filled = check["check"] == "present"
    if filled != control["operation"].startswith("filled"):
        raise ValueError("原条件已失效，请重新查询")
    label = "已填明细" if filled else "异常明细"
    for row in rows:
        value = row[field]
        ok = (
            VALID_AMOUNT.fullmatch(value or "")
            if fmt
            else (value or "").strip(" \t\r\n")
        )
        if (
            bool(ok) != filled
            or row["#population"] != str(total)
            or baseline != [row[c] for c in groups]
        ):
            raise ValueError(f"{label}与原分组的范围或笔数不符，请重新查询汇总")
    observed = [*baseline, str(total), str(len(rows))]
    if control["operation"] in RATES:
        observed.append(_rate(len(rows), total))
    if cx.digest(observed) != control["rowDigest"]:
        raise ValueError(f"{label}与原分组的统计结果不符，请重新查询汇总")
    answer = _format(
        view,
        plan,
        rows,
        dict(scanned=total, filtered=len(rows), ignored=0, transferred=len(rows)),
    )
    if fmt:
        # The reason explains the original value and never changes it.
        idx = answer["headers"].index(field)
        answer["headers"].append("格式问题")
        for item in answer["rows"]:
            item.append(_problem(item[idx]))
    return answer


def execute(profile, view, bounds, plan):
    if plan.get("exception"):
        return _exceptions(profile, view, bounds, plan)
    if plan["aggregate"]:
        return _summary(profile, view, bounds, plan)
    records = cx.read(
        profile, view, bounds, plan["columns"], exact=plan.get("exact", ())
    )
    filters = conditions(plan)
    role = roles(view)
    stats = dict(scanned=len(records), filtered=0, ignored=0)
    with localcontext() as ctx:
        ctx.prec = 55
        if filters:
            predicates = []
            for item in filters:
                column = item["field"]
                numeric = column == role.get("value")
                val = amount(item["operand"]) if numeric else item["operand"]
                predicates.append((column, CMP[item["operator"]], numeric, val))
            # Apply code restrictions before numeric comparisons so irrelevant
            # rows with bad amounts cannot change the answer or selection order.
            predicates.sort(key=lambda item: item[2])
            selected = []
            for row in records:
                for column, cmp, numeric, val in predicates:
                    if row[column] is None:
                        stats["ignored"] += 1
                        break
                    if not cmp(amount(row[column]) if numeric else row[column], val):
                        break
                else:
                    selected.append(row)
            records = selected
        stats["filtered"] = len(records)
        # Recompute the same group before returning any rows. A match
        # certifies the measured controls only, never a frozen DB snapshot.
        control = plan.get("control")
        if control:
            check = _format(view, control, records, dict(ignored=0))
            if (
                check["total"] != 1
                or cx.digest(check["rows"][0]) != control["rowDigest"]
            ):
                raise ValueError(
                    "当前明细与原分组的笔数或统计结果不符，已停止展示。请重新查询汇总"
                )
        return _format(view, plan, records, stats)


def _format(view, plan, records, stats):
    groups = plan["groups"]
    target = plan["field"]
    kind = plan["operation"]
    role = roles(view)
    out = []
    if kind in DETAILS:
        head = [*plan["columns"]]
        out = [
            [r[k] for k in head]
            for r in records
            if kind == "detail"
            or bool((r[target] or "").strip(" \t\r\n")) == (kind == "filled")
        ]
    elif kind in PRESENCE | {"distinct"}:
        head = _presence_headers(target, kind, groups)
        cells = defaultdict(list)
        for row in records:
            cells[tuple(row[c] for c in groups)].append(row[target])
        for key, values in cells.items():
            nonempty = [x for x in values if x and x.strip(" \t\r\n")]
            empty = len(values) - len(nonempty)
            row = _presence_row(kind, key, len(values), empty)
            if kind == "distinct":
                row.append(str(len(set(nonempty))))
            out.append(row)
    elif kind == "duplicate":
        head = [*groups, target, "重复笔数"]
        counts = Counter()
        for r in records:
            if not (r[target] or "").strip():
                stats["ignored"] += 1
                continue
            counts[tuple(r[c] for c in head[:-1])] += 1
        out = [[*key, str(n)] for key, n in counts.items() if n > 1]
    else:
        head = [*groups, "笔数"]
        if kind in MATH:
            head.append(f"{target} {OPS[kind]}（{view['unit']}）")
        by = defaultdict(list)
        for row in records:
            key = tuple(row[c] for c in groups)
            if kind in MATH and any(
                not (row[role[c]] or "").strip()
                for c in (
                    ("currency", "key") if view["layer"] == "report" else ("currency",)
                )
            ):
                raise ValueError("币种或指标代码为空，无法合并计算，请先查空值")
            if kind in RANK:
                by[key].append((amount(row[target]), [row[c] for c in plan["columns"]]))
            else:
                by[key].append(1 if kind == "count" else amount(row[target]))
        if not by and not groups and kind == "count":
            by[()] = []
        if kind in RANK:
            head = [
                *groups,
                "组内序号",
                *(c for c in plan["columns"] if c not in groups),
            ]
        for key, values in sorted(by.items(), key=lambda item: _sort(item[0])):
            if kind in RANK:
                values.sort(
                    key=lambda item: (
                        -item[0] if kind == "top" else item[0],
                        _sort(item[1]),
                    )
                )
                for i, (_, row) in enumerate(values[: plan["perGroup"]], 1):
                    out.append(
                        [
                            *key,
                            str(i),
                            *(
                                v
                                for c, v in zip(plan["columns"], row, strict=True)
                                if c not in groups
                            ),
                        ]
                    )
                continue
            result = [*key, str(len(values))]
            if kind in MATH:
                number = {"sum": sum, "max": max, "min": min, "avg": sum}[kind](values)
                if kind == "avg":
                    number = (number / len(values)).quantize(Decimal("0.000001"))
                result.append(money(number))
            out.append(result)
    if kind not in RANK:
        out.sort(key=_sort)
    return dict(
        **stats,
        total=len(out),
        headers=head,
        rows=out[: plan["limit"]],
        truncated=len(out) > plan["limit"],
        digest=cx.digest(out),
        average=kind == "avg",
    )
