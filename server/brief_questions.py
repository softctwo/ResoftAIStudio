"""Build an evidence-seeking agenda from a real target contract, before the interview.

Candidate columns are prompts to verify. They are never written into answers, even
when both the target label and the physical name match the selected catalogue.
"""

from __future__ import annotations
from collections import Counter, defaultdict
import re
from . import (
    meeting_context as context,
    meeting_boundary,
    source_rank,
    local_model,
    standard_spec,
    mapping_engine,
)

BUSINESS = "业务负责人"
SOURCE = "数据负责人"
VERIFY = "测试负责人"
OPERATIONS = "台账与复核人"
ROLES = (BUSINESS, SOURCE, VERIFY, OPERATIONS)
STAGES = ("先核实", "重点", "常规")
FIELD = "字段"
TABLE = "场景"
RELATION = "关联"
FILTER = "筛选"
MONEY = re.compile(
    r"余额|金额|利率|价格|单价|合计|本金|费用|占比|汇率|人民币|币种折算|万元|比例|百分|[（(](元|分|亿|千元)[）)]"
)
CODE = re.compile(r"类别|分类|类型|状态|标志|标识|代码|码值|币种|性别|性质|证件种类|行业|地区|码表|评级")
DATE = re.compile(r"时点|时间|日期|生日|到期日|起息日|年月|年度|月份|报告日|账期|数据日")
PRIVATE = re.compile(r"姓名|证件|地址|电话|手机|邮箱|账号|卡号|客户号|身份证|联系方式")
MANUAL = re.compile(r"台[账帐]|手工|线下|补录|调整")
SUPPORT = {
    "grain": "用同机构多笔业务、跨机构同号及重复键分别举例，提供能定位记录的业务键。",
    "scope": "准备边界内、边界外各一笔，覆盖冲正、已结清与特殊状态。",
    "period": "确认跨月补记和节假日如何归期，写清时区、截止点及重跑范围。",
    "exceptions": "对账面值与历史报送值不一致的项目，分别保留两侧来源、授权记录和补录责任人。",
    "acceptance": "请业务方独立给出预期值、排除样例、允许误差和验收责任人。",
}


def labels(field, name):
    yield from source_rank.tokens(field, name)
    # Preserve the unit mismatch on the question. Never infer a conversion from the spelling.
    root = source_rank.SEPARATOR.sub("", source_rank.UNIT.sub("", source_rank.label(name)))
    if len(root) >= 2:
        yield 4, root


def index(analysis):
    table = analysis["origin"].get("table", "")
    by_name = defaultdict(set)
    by_id = {}
    cols = []
    for n, c in enumerate(analysis["columns"]):
        physical = c.get("physical", c["field"])
        identity = c.get("table", table)
        col = c | dict(table=identity, field=physical)
        cols.append(col)
        for k in labels(physical, col["name"]):
            by_name[k].add(n)
        by_id[(identity.casefold(), physical.casefold())] = n

    def match(f):
        hits = {k: by_name.get((k, v), set()) for k, v in labels(f["field"], f["name"])}
        physical = hits.get(0, set())
        business = hits.get(1, set())
        selected = set().union(*hits.values())
        # The prior field must belong to the same system and table, even if names collide.
        prior = f["prior"]
        same = by_id.get((prior[1].casefold(), prior[2].casefold())) if prior[1] and prior[2] else None
        if same is not None:
            origin = next((v for v in sources if v.get("table", "").casefold() == prior[1].casefold()), {})
            if origin.get("system", "").casefold() != prior[0].casefold():
                same = None
            else:
                selected.add(same)
        total = len(selected)
        out = []
        # Prior reference first, then exact joint, semantic, physical and alias matches.
        # Do not compare every target to every source with repeated tokenization.
        ids = []
        for tier in (([same] if same is not None else []), physical & business, business, physical, selected):
            if len(ids) >= 3:
                break
            ids.extend(n for n in sorted(tier)[:3] if n not in ids)
        for n in ids[:3]:
            col = cols[n]
            old = n == same
            level, why = source_rank.name_match(f, col)
            alerts = source_rank.analyze(f, col)["alerts"]
            if not level and n in hits.get(4, set()):
                why = "去除单位后名称相同"
                alerts = [x for x in alerts if x != "无名称匹配"]
                if "单位待核" not in alerts:
                    alerts.append("单位待核")
            out.append(
                dict(
                    name=col["name"],
                    field=col["field"],
                    table=col["table"],
                    type=col["type"],
                    why="原版引用" if old else why,
                    level=level,
                    alerts=alerts,
                    nullable=col["nullable"],
                    key=col["key"],
                )
            )
        return out, total, same is not None

    sources = [analysis["origin"], *[j["origin"] for j in analysis.get("joins", [])]]
    return match


def target_defects(fields):
    """Key by stable field ID. Repeated names refer to distinct rows, including case variants."""
    by_name = Counter(f["field"].casefold() for f in fields)
    defects = {}
    for f in fields:
        name = f["field"]
        if not name:
            defects[f["id"]] = "目标物理名缺失"
        elif not mapping_engine._IDENT.fullmatch(name):
            defects[f["id"]] = "目标物理名格式异常"
        elif by_name[name.casefold()] > 1:
            defects[f["id"]] = "目标物理名重复"
    return defects


def field_card(f, match, defect):
    candidates, total, old = match(f)
    s = f["suggestion"]
    name = f["name"]
    flags = s["flags"]
    key = f["key"] == "Y"
    manual = bool(MANUAL.search(name) or {"人工补录", "人工调整"}.intersection(flags))
    number = bool(
        MONEY.search(name)
        or f["type"].upper().startswith(("DECIMAL", "NUMBER", "NUMERIC"))
        or any("单位待核" in x["alerts"] for x in candidates)
    )
    coded = bool(f["domain"] or CODE.search(name))
    dated = bool(DATE.search(name) or f["type"].upper().startswith(("DATE", "TIMESTAMP")))
    role = OPERATIONS if manual else BUSINESS if number or coded or dated else SOURCE
    tags = []
    asks = []
    need = []
    if key:
        tags.append("业务键")
        asks.append("确认唯一性、前导零和复合键顺序，说明重复与缺失处理。")
        need.append("相同编号不同机构、空键与重复键")
    if number:
        tags.append("金额与精度")
        asks.append("分别写明原值和目标单位、比例、保留位数、舍入时点与负值口径。")
        need.append("零、负值、临界小数和大额独立复算")
    if coded:
        tags.append("值域")
        asks.append("确认源值、报送码、映射表版本和未命中策略。")
        need.append("正常码、未知码与空值")
    if dated:
        tags.append("时点")
        asks.append("确认用业务日、入账日还是报告日，以及跨期和缺失日期处理。")
        need.append("跨月与报告日边界")
    if f["required"] == "C":
        tags.append("条件必填")
        asks.append("说明触发必填和允许留空的条件，各举一例。")
        need.append("条件成立与不成立")
    if manual:
        tags.append("台账与调整")
        asks.append("说明系统是否有原值、差额来自何处，提供补录业务键、维护人和审批依据。")
        need.append("原值、审批单、台账与调整后结果")
    if PRIVATE.search(name):
        tags.append("敏感字段")
        asks.append("确认取用权限、掩码和存留范围，仅给出脱敏样例。")
    if total > 1:
        tags.append("多个候选")
        asks.append("区分同名来源，若有备用值请说明优先顺序与切换条件。")
    if not total and not s["origin"]:
        tags.append("来源待定位")
    if f["prior"][2] and not old:
        tags.append("原来源未定位")
    if "口径冲突" in flags:
        tags.append("原话冲突")
    for x in candidates[:1]:
        tags.extend(x["alerts"])
    tags = list(dict.fromkeys(tags))
    if s["lines"] and not defect:
        tags.append("已有原话")
    level = (
        0
        if key
        or manual
        or "原话冲突" in tags
        or "原来源未定位" in tags
        or (not total and f["required"] == "Y" and not s["origin"])
        else 1
        if tags or f["required"] == "Y"
        else 2
    )
    stem = "核实既有说法，" if s["lines"] else ""
    question = stem + "请说明业务含义、来源表和字段、加工逻辑及空值处理。" + "".join(asks)
    if defect:
        level, role = 0, SOURCE
        tags.insert(0, defect)
        question = (
            f"「目标字段」第 {f['line']} 行（{f['id']}）{defect}。请按接口规范核定本行独立物理名和类型，提供依据，不可合并同名行。"
            + question.removeprefix(stem)
        )
        need.insert(0, "接口规范版本及列序号")
    return dict(
        kind=FIELD,
        fieldId=f["id"],
        row=f["line"],
        defect=defect,
        field=f["field"],
        label=name or f["field"] or f["id"],
        dtype=f["type"],
        required=f["required"],
        key=key,
        domain=f["domain"][:360],
        role=role,
        level=level,
        tags=tags,
        refs=[] if defect else s["lines"][:12],
        candidates=candidates,
        count=total,
        question=question,
        sample="；".join(need) or "实际取值、空值和独立预期各一例",
        prior=" · ".join(v for v in f["prior"][:4] if v)[:420],
    )


def compose(ctx):
    a = context.analyze(ctx)
    role_for = {
        "grain": BUSINESS,
        "scope": BUSINESS,
        "period": SOURCE,
        "exceptions": OPERATIONS,
        "acceptance": VERIFY,
    }
    cards = []

    def add(kind, role, label, question, sample, refs, tags=None, prior="", field="", level=0):
        cards.append(
            dict(
                kind=kind,
                field=field,
                role=role,
                label=label,
                question=question,
                sample=sample,
                refs=refs,
                tags=tags or (["已有原话"] if refs else []),
                prior=prior,
                level=level,
                candidates=[],
                count=0,
            )
        )

    for topic, (label, question, _) in context.TOPICS.items():
        line = a["topics"].get(topic, {}).get("line")
        add(TABLE, role_for[topic], label, question, SUPPORT[topic], [line] if line else [])
    add(
        FILTER,
        SOURCE,
        "过滤条件",
        "逐项对应纳入范围、时点、产品和状态码。若由上游筛选，请确认边界及核验方法。",
        "同一报告日的纳入、排除各一例和相邻日期反例",
        [r["line"] for r in meeting_boundary.statements(a) if r["fromText"]][:12],
        prior=a["target"]["predicate"],
    )
    for j in a.get("joins", []):
        tab = j["origin"]["table"]
        add(
            RELATION,
            SOURCE,
            tab + " 关联关系",
            f"明确 {a['origin']['table']} 和 {tab} 的关联方式、按序两侧键、是否唯一及未命中处理。",
            "同号跨机构、关联表重复、无匹配和空键",
            j["refs"][:12],
            j["errors"][:3] + j["risk"][:3],
            field=tab,
        )
    match = index(a)
    defects = target_defects(a["fields"])
    cards.extend(field_card(f, match, defects.get(f["id"], "")) for f in a["fields"])
    for i, c in enumerate(cards, 1):
        c["keyId"] = f"Q{i:03d}"
        c["priority"] = STAGES[c["level"]]
        c["minutes"] = (
            4
            if c["kind"] == RELATION
            else 3
            if c["kind"] != FIELD or c["level"] == 0
            else 2
            if c["level"] == 1
            else 1
        )
    return dict(
        source=a["source"],
        table=a["target"]["table"],
        name=a["target"]["label"],
        scene=a["target"]["scene"],
        stamp=ctx.stamp,
        risks=ctx.risk,
        defects=len(defects),
        cards=cards,
        tag=standard_spec.digest([ctx.stamp, cards]),
    )


# Concrete interview time budgets, not confidence scores.
FOCUS = {
    "基础口径": ("先确认统计单位、业务范围及取数时点，避免后续取数沿用不同口径。", BUSINESS),
    "来源与关联": ("优先解决候选歧义、原字段失联、联合键和缺失关联。", SOURCE),
    "台账与例外": ("先核实系统缺口、台账责任、调整授权和复核路径。", OPERATIONS),
    "测试与复算": ("先明确预期、取值边界和用于验收的独立底稿。", VERIFY),
}


def schedule(packet, answers, minutes, focus="", model=False):
    if (
        type(minutes) is not int
        or minutes not in (15, 30, 45, 60, 90, 120)
        or not isinstance(focus, str)
        or focus
        and focus not in FOCUS
    ):
        raise ValueError("请选择有效的访谈重点和时长")
    todo = [c for c in packet["cards"] if not answers.get(c["keyId"], {}).get("resolved")]
    roles = Counter(c["role"] for c in todo)
    choices = [name for name, (_, role) in FOCUS.items() if roles[role]]
    picked = focus or next(iter(choices), "基础口径")
    mode = "手选议题" if focus else "按未决事项安排"
    if model and not focus and len(choices) > 1:
        try:
            result = local_model._generate(
                "优先核实会影响取数和验收的未决风险。只选择本场访谈优先议题，按已提供的汇总数选择。",
                {
                    "可用分钟": minutes,
                    "各方待核实数": dict(roles),
                    "优先事项": dict(Counter(c["role"] for c in todo if c["level"] == 0)),
                    "场景未答": sum(c["kind"] == TABLE for c in todo),
                    "字段来源不唯一": sum(c["kind"] == FIELD and c["count"] != 1 for c in todo),
                },
                {"focus": {"type": "string", "enum": choices}},
                56,
            )
            if result.get("focus") not in choices:
                raise ValueError
            picked = result["focus"]
            mode = local_model.status()["model"] + " · 仅按汇总选择议题"
        except (ValueError, KeyError, AttributeError):
            mode = "模型未能选择有效议题，按未决事项安排"
    lead = FOCUS[picked][1]

    def order(c):
        core = c["kind"] == TABLE and c["label"] in ("记录粒度", "统计范围", "取数时点")
        target = c["role"] == lead or (
            lead == VERIFY and set(c["tags"]).intersection(("金额与精度", "值域", "时点", "业务键"))
        )
        return (
            not core,
            not bool(c.get("defect")),
            not (core or target),
            c["level"],
            bool(c["refs"]) and not core,
            c["keyId"],
        )

    items = []
    used = 0
    for c in sorted(todo, key=order):
        if used + c["minutes"] <= minutes:
            items.append(c["keyId"])
            used += c["minutes"]
    return dict(
        minutes=minutes,
        focus=picked,
        mode=mode,
        reason=FOCUS[picked][0] if todo else "本版问题均已有答复，下一步核实原话与字段依据。",
        items=items,
        roles=roles,
        used=used,
        left=len(todo) - len(items),
    )
