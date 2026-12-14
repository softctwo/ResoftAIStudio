"""Derive a field-level hypothesis from dictionary rows. Do not manufacture business conditions."""

from __future__ import annotations
from collections import Counter, defaultdict

from . import agent_blend, agent_discover as discovery, source_rank as rank, standard_spec as spec

SIMPLE = "直接候选"
CHECK = "口径待核"
AMBIGUOUS = "多列待选"
LINK = "关联待核"
AGG = "汇总待核"
UNKNOWN = "待补访"


def metadata(db, t):
    return [
        discovery.column(v)
        for v in db.execute(
            """SELECT * FROM customer_fields WHERE asset=?
          AND table_name=? AND status!='移除' ORDER BY line,field LIMIT 4097""",
            (t["asset"], t["table"]),
        )
    ]


def keyed(columns):
    index = defaultdict(list)
    for i, col in enumerate(columns):
        for token in discovery.tokens(col["field"], col["name"]):
            index[token].append(i)
    return index


def match_one(target, columns, index):
    possible = []
    for i in sorted(discovery.find(index, target)):
        col = columns[i]
        level, _ = rank.name_match(target, col)
        if (
            level < 3
            or rank.type_check(target["type"], col["type"])
            or rank.type_check(col["type"], target["type"])
        ):
            continue
        if target["domain"] != col["domain"] or not col["name"] or not target["name"]:
            continue
        if level < 4 and rank.label(col["name"]) != rank.label(target["name"]):
            continue
        possible.append(col["field"])
    return possible[0] if len(possible) == 1 else ""


def relation(primary, secondary, pindex, sindex, mode):
    """Use the declared complete PK on the unique side. Never equate two numbers on shared spelling alone."""
    aggregate = mode == "明细汇总"
    anchor, other, others = (primary, secondary, sindex) if aggregate else (secondary, primary, pindex)
    keys = [c for c in anchor if c["key"] == "Y"]
    if not keys or len(keys) > 8:
        return []
    found = [match_one(c, other, others) for c in keys]
    if not all(found) or len(set(found)) != len(keys):
        return []
    return [
        dict(left=c["field"] if aggregate else f, right=f if aggregate else c["field"])
        for c, f in zip(keys, found, strict=True)
    ]


def support(target, c):
    a = rank.analyze(target, c)
    unit = discovery.unit(c["field"], c["name"])
    goal = discovery.unit(target["field"], target["name"])
    why = a["reason"]
    risks = a["alerts"][:]
    suggested = "直取" if a["direct"] else ""
    meaning = rank.aliases("", discovery.UNIT.sub("", target["name"]))[1]
    equivalent = bool(meaning and meaning == rank.aliases("", discovery.UNIT.sub("", c["name"]))[1])
    if equivalent and a["level"] == 0:
        why = "去掉单位后中文含义一致"
        risks = [s for s in risks if s != "无名称匹配"]
    if goal != unit or "冲突" in (goal, unit):
        risks.append("单位待核")
        suggested = ""
    if (
        goal == "元"
        and unit == "分"
        and equivalent
        and discovery.family(target) == "decimal"
        and discovery.family(c) == "int"
    ):
        suggested = "分转元"
        risks = [s for s in risks if s not in ("类型不同", "业务含义待核", "同名异义")]
    if (
        a["level"] >= 3
        and discovery.family(target) == "date"
        and discovery.family(c) == "text"
        and rank.dtype(c["type"]).size == 8
    ):
        suggested = "日期转换"
        risks.append("核实 YYYYMMDD")
    if target["domain"] or c["domain"]:
        risks.append("核实码表版本")
    if not target["field"] or not target["type"]:
        risks.append("目标定义不齐")
    if discovery.money(target) and not goal and not unit:
        risks.append("金额单位未声明")
    if discovery.SUM.search(target["name"]):
        risks.append("汇总口径待核")
    if not suggested and not risks:
        risks.append("取值规则待核")
    return suggested, why, list(dict.fromkeys(risks)), a["level"] or int(equivalent)


def candidate(target, t, col, route, join):
    rule, why, risks, level = support(target, col)
    if route == "关联":
        risks.append("核实多对一及生效日" if join else "未能唯一确定完整关联键")
    if route == "汇总":
        risks.append("明细防重、币种和汇总范围")
        if not join:
            risks.append("缺少完整的分组依据")
    key = spec.digest([t["id"], col["field"], route, join])[:24]
    return dict(
        id=key,
        source=t["id"],
        system=t["system"],
        version=t["version"],
        asset=t["asset"],
        table=t["table"],
        tableLabel=t["label"],
        column=col,
        route=route,
        join=join,
        rule=rule,
        why=why,
        risks=risks,
        level=level,
    )


def score(item):
    return (
        not bool(item["rule"]),
        -item["level"],
        len(item["risks"]),
        item["system"],
        item["table"],
        item["column"]["field"],
    )


def followup(t, state, candidates):
    if state == UNKNOWN:
        return "核实来源系统和物理表列，若只在手工台账中维护，请登记补录责任、频率和复核凭据。"
    if state == AGG:
        return "逐路确认输出粒度、分组键、流水防重、正负方向、币种、单位和无明细时的取值，先汇总再关联。"
    if state == LINK:
        return "确认全部关联键、主表缺键、来源多条、业务生效日和关联落空时的处理。"
    if state == AMBIGUOUS:
        return "逐一对照候选列的业务定义与反例，确认在本场景的适用边界和取值优先级。"
    if t["key"] == "Y":
        return "以跨系统重复号为例，确认唯一性、前导零以及是否需加入系统、机构或日期。"
    if candidates and "单位待核" in candidates[0]["risks"]:
        return "核实双方金额单位、利息范围和精度，并提供一笔独立复算值。"
    if discovery.temporal(t):
        return "区分业务日期、报告日期和批次跑数日期，核对跨期样本。"
    if t["domain"]:
        return "逐码核对来源与目标代码含义、失效版本和未知码处理。"
    return "请核实字段含义、来源时点、空值处理和一笔穿行样本。"


def propose(t, options):
    direct = sorted((c for c in options if c["route"] == "主表"), key=score)
    related = sorted((c for c in options if c["route"] == "关联"), key=lambda c: (not c["join"], score(c)))
    aggregate = sorted((c for c in options if c["route"] == "汇总"), key=lambda c: (not c["join"], score(c)))
    picks = direct + related + aggregate
    if len(direct) > 1:
        state = AMBIGUOUS
    elif direct:
        state = CHECK if direct[0]["risks"] or not direct[0]["rule"] or t["key"] == "Y" else SIMPLE
        if discovery.money(t) and aggregate:
            state = AGG
    elif aggregate:
        state = AGG
    elif len(related) > 1:
        state = AMBIGUOUS
    elif related:
        state = LINK
    else:
        state = UNKNOWN
    choice = ""
    if len(direct) == 1 and state not in (AMBIGUOUS, AGG):
        choice = direct[0]["id"]
    elif state == LINK and related[0]["join"]:
        choice = related[0]["id"]
    # Preserve at least one of each route before truncating a high-cardinality candidate set.
    limited = direct[:5] + related[:4] + aggregate[:5]
    return dict(
        id=t["id"],
        status=state,
        total=len(picks),
        options=limited,
        proposed=choice,
        ask=followup(t, state, picks),
    )


def branch(db, targets, profile, entry, helpers, cache):
    def fetch(t):
        if t["id"] not in cache:
            v = metadata(db, t)
            if len(v) > 4096 or not v:
                raise ValueError("所选来源表不存在或超过 4096 个字段")
            cache[t["id"]] = (v, keyed(v))
        return cache[t["id"]]

    cols, ci = fetch(entry)
    options = defaultdict(list)
    related = []
    for t in [entry, *helpers]:
        is_main = t["id"] == entry["id"]
        if not is_main and t["role"] not in ("补充属性", "明细汇总"):
            continue
        source, index = fetch(t)
        join = [] if is_main else relation(cols, source, ci, index, t["role"])
        mode = "主表" if is_main else "汇总" if t["role"] == "明细汇总" else "关联"
        taken = 0
        for c in source:
            for n in sorted(discovery.find(profile["index"], c)):
                target = targets[n]
                if mode == "关联" and (c["key"] == "Y" or n in profile["declared"]):
                    continue
                if mode == "汇总" and n not in profile["amount"]:
                    continue
                item = candidate(target, t, c, mode, join)
                if mode == "关联" and not join and options[n]:
                    continue
                options[n].append(item)
                taken += 1
        counts = agent_blend.count_evidence(profile, source, join) if mode == "汇总" else []
        if (taken or counts or t.get("_evidence")) and not is_main:
            related.append(
                dict(
                    id=t["id"],
                    system=t["system"],
                    table=t["table"],
                    version=t["version"],
                    role=mode,
                    keys=t["keys"],
                    label=t["label"],
                    join=join,
                    count=taken + len(counts),
                    counts=counts,
                    asset=t["asset"],
                    keyEvidence=[
                        dict(
                            left=next(c for c in cols if c["field"] == p["left"]),
                            right=next(c for c in source if c["field"] == p["right"]),
                        )
                        for p in join
                    ],
                )
            )
    rows = [propose(t, options[i]) for i, t in enumerate(targets)]
    risks = entry["risks"][:]
    if entry["role"] != "出数候选":
        risks.append("手选来源尚未证实能独立出数")
    if not entry["keys"]:
        risks.append("须向源系统确认业务粒度")
    if not any(discovery.temporal(c) for c in cols):
        risks.append("未识别报告日列，核实源快照时点")
    blend = agent_blend.build(
        entry, targets, profile, related, cache, options, rows, bool(any(t.get("_evidence") for t in helpers))
    )
    return dict(
        main=entry,
        related=related,
        blend=blend,
        risks=risks,
        rows=rows,
        stats=dict(Counter(r["status"] for r in rows)),
    )
