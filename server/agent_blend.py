"""Joint review of partial aggregates. Every selection is resolved from the pinned proposal."""

from __future__ import annotations

from collections import defaultdict
import re

from . import agent_discover as discover, compose_contract as cc, etl_design, source_rank as rank
from .reconciliation import required
from .workbench import checked

AMOUNTS = tuple(k for k in cc.UNITS if k != "笔")


def suggest_day(cols):
    days = [
        c
        for c in cols
        if (discover.temporal(c) or c["name"] in {"有效日", "快照日"}) and discover.family(c) == "date"
    ]
    return days[0]["field"] + " = :date" if len(days) == 1 else ""


def count_evidence(profile, columns, join):
    right = {j["right"] for j in join}
    ids = [c for c in columns if c["key"] == "Y" and c["field"] not in right]
    if len(ids) != 1:
        return []
    c = ids[0]
    return [i for i, obj in profile["counts"].items() if discover.count_key(obj, c["field"], c["name"])]


NON_ADDITIVE = re.compile(
    r"日均|月均|平均|最大|最小|占比|比率|利率|比例|中位|百分位|环比|同比|加权|(?:^|_)(?:avg|mean|max|min|rate|ratio)(?:_|$)",
    re.I,
)


def dimensions(cols, join):
    grouped = {k["right"].casefold() for k in join}
    selected = [c for c in cols if c["field"].casefold() not in grouped]

    def currency(c):
        return (
            discover.family(c) == "text"
            and discover.CCY.search(c["field"] + " " + c["name"])
            and not re.search("金额|折算额|余额|利率|数目|备注|名称|说明|描述|标志|标识符", c["name"])
        )

    return dict(
        currency=[c["field"] for c in selected if currency(c)],
        period=[
            c["field"] for c in selected if discover.temporal(c) and discover.family(c) in ("date", "text")
        ],
    )


def build(main, targets, profile, related, cache, options, rows):
    if not any(r["role"] == "汇总" for r in related):
        return None
    lanes = []
    grouped = defaultdict(dict)
    sequence = defaultdict(int)
    keys = [targets[i]["id"] for i in sorted(profile["declared"])]
    for r in related:
        aggregate = r["role"] == "汇总"
        prefix = "D" if aggregate else "A"
        sequence[prefix] += 1
        cols = cache[r["id"]][0]
        unique = [c for c in cols if c["key"] == "Y"] if aggregate else []
        blocked = []
        if not r["join"]:
            blocked.append("未匹配完整关联键")
        if aggregate:
            if not 1 <= len(unique) <= 8:
                blocked.append("需声明 1 至 8 列稳定流水唯一键")
            elif not {c["field"] for c in unique} - {k["right"] for k in r["join"]}:
                blocked.append("未发现独立于分组键的明细标识")
            for i in r["counts"]:
                grouped[i][r["id"]] = []
        lanes.append(
            dict(
                id=r["id"],
                alias=f"{prefix}{sequence[prefix]:02}",
                identity=unique[:8],
                blocked=blocked,
                where=suggest_day(cols),
                role="明细" if aggregate else "属性",
                dimensions=dimensions(cols, r["join"]) if aggregate else {},
            )
        )
    topics = []
    for i, t in enumerate(targets):
        if i in profile["declared"] or t["domain"]:
            continue
        counting = i in profile["counts"]
        if not counting:
            for choice in options[i]:
                if choice["route"] != "汇总":
                    continue
                c = choice["column"]
                unit = discover.unit(c["field"], c["name"])
                grouped[i].setdefault(choice["source"], []).append(
                    dict(
                        id=choice["id"],
                        column=c,
                        unit=unit,
                        why=choice["why"],
                        risks=choice["risks"],
                        valid=discover.family(c) in ("int", "decimal")
                        and (not unit or unit in AMOUNTS)
                        and not c["domain"]
                        and not NON_ADDITIVE.search(c["field"] + "_" + c["name"]),
                    )
                )
        if not grouped[i]:
            continue
        unit = "笔" if counting else discover.unit(t["field"], t["name"])
        blocked = []
        if not counting and NON_ADDITIVE.search(t["field"] + "_" + t["name"]):
            blocked.append("均值、比率等不能按明细直接求和，请先澄清分子、分母和时间口径")
        if not counting and unit and unit not in AMOUNTS:
            blocked.append("目标金额单位冲突或不支持")
        if not keys:
            blocked.append("缺少目标业务主键")
        if any(len(c) > 16 for c in grouped[i].values()):
            blocked.append("同路候选超过 16 列，需先澄清定义")
        topic = dict(
            id=t["id"],
            op="计数" if counting else "求和",
            unit=unit,
            blocked=blocked,
            routes=[dict(id=k, choices=grouped[i][k][:16]) for k in grouped[i]],
        )
        row = rows[i]
        if counting:
            row.update(
                status="汇总待核",
                ask="核实各系统同一"
                + profile["counts"][i]
                + "的编号范围和唯一键。排除跨系统镜像、冲销和重复记录后，是否按每笔唯一明细计数？",
                proposed="",
            )
        row["blend"] = len(grouped[i])
        topics.append(topic)
    if not topics:
        return None
    return dict(keys=keys, where=suggest_day(cache[main["id"]][0]), lanes=lanes, topics=topics)


def exact(data, keys, why):
    if (
        not isinstance(data, dict)
        or set(data) != set(keys)
        or not all(isinstance(v, dict) for v in data.values())
    ):
        raise ValueError(why)
    return data


def select_unit(expected, pick):
    if pick not in AMOUNTS or (expected and expected != pick):
        raise ValueError("请明确金额单位，不能改写或忽略字典单位")
    return pick


def terms(topic, plan, aliases):
    if topic["blocked"]:
        raise ValueError(topic["blocked"][0])
    picks = exact(plan.get("picks"), [r["id"] for r in topic["routes"]], "请逐路选用或说明排除依据")
    counting = topic["op"] == "计数"
    dest = plan.get("unit")
    if not counting:
        select_unit(topic["unit"], dest)
    elif dest != "笔":
        raise ValueError("计数单位只能是笔")
    uses = []
    skipped = []
    for route in topic["routes"]:
        source = route["id"]
        take = picks[source]
        lane = aliases[source]
        if take.get("exclude"):
            if set(take) != {"exclude"}:
                raise ValueError("已排除的来源不能同时选用")
            reason = required(take["exclude"], 180, "请说明排除依据")
            skipped.append(dict(source=source, alias=lane["alias"], exclude=reason))
            continue
        if lane["blocked"]:
            raise ValueError(lane["blocked"][0] + "，请核实来源或注明排除依据")
        direction = take.get("direction")
        if direction not in ("加", "减"):
            raise ValueError("请明确每路取数的加减方向")
        col = ident = ""
        unit = take.get("unit")
        if counting:
            if take.get("option") or unit != "笔":
                raise ValueError("计数不接受源金额列，请按唯一流水计笔")
        else:
            selected = next((v for v in route["choices"] if v["id"] == take.get("option")), None)
            if not selected or not selected["valid"]:
                raise ValueError("请从该路的有效金额候选中选列")
            unit = select_unit(selected["unit"], unit)
            col = selected["column"]["field"]
            ident = selected["id"]
        uses.append(
            dict(
                source=source,
                alias=lane["alias"],
                option=ident,
                column=col,
                op=topic["op"],
                direction=direction,
                unit=unit,
                targetUnit=dest,
            )
        )
    if not 1 <= len(uses) <= 16:
        raise ValueError("每个目标需选用 1 至 16 路明细")
    return dict(terms=uses, skipped=skipped)


def bindings(branch, scope, overrides):
    """Resolve adopted primary-key fields and scalar lookups as joint review prerequisites."""
    from . import agent_review

    needs = branch["blend"]["keys"]
    keys = {}
    attrs = {}
    for row in branch["rows"]:
        fid = row["id"]
        if fid in overrides:
            continue
        v = scope["fields"].get(fid)
        if not v or v["decision"] != "采纳" or v.get("assembly"):
            continue
        pick = agent_review.option(row, v["option"])
        if fid in needs:
            if pick["route"] != "主表" or pick["rule"] not in ("直取", "日期转换"):
                raise ValueError("主键应来自主表直取或日期转换")
            keys[fid] = pick["column"]["field"]
        elif pick["route"] == "关联":
            attrs[fid] = pick["source"]
    if not needs or len(keys) != len(needs) or len(set(keys.values())) != len(needs):
        raise ValueError("请先逐项核定目标主键在主表中的唯一取法")
    return dict(keys=keys, attrs=attrs)


def validate_filter(db, t, condition, all_rows):
    from . import agent_fields

    clause = checked(condition, 1200)
    if not clause:
        if all_rows is not True:
            raise ValueError("请填写过滤条件或明确确认该来源全量参与")
        return ""
    _, columns = etl_design.predicate(clause, t["table"], "2000-01-01")
    names = {c["field"].casefold() for c in agent_fields.metadata(db, t)}
    if any(c.casefold() not in names for c in columns):
        raise ValueError("来源过滤列未在该版字典登记")
    return clause


def provenance(stamp):
    return (stamp.get("actor", "") + " · " + stamp["evidence"] + " · " + stamp["note"][:340]).strip(" ·")


def shape(lane):
    return [
        (rank.aliases(c["field"], c["name"])[1] or c["field"].casefold(), rank.label(c["type"]), c["domain"])
        for c in lane["identity"]
    ]


def verify_dimensions(lane, table, clause):
    """Dates and currencies outside the join cannot silently collapse into one amount."""
    from . import predicate_audit

    dims = lane.get("dimensions", {})
    if not any(dims.values()):
        return ""
    parsed = predicate_audit.Filter(clause, table)
    codes = set()
    for kind, cols in dims.items():
        for field in cols:
            terms = parsed.terms.get(field.casefold(), [])
            fixed = [items[0] for op, items in terms if op in ("=", "IN") and len(items) == 1]
            if kind == "period":
                if not any(tag == "period" for tag, _ in fixed):
                    raise ValueError(
                        "报告日未参与分组，请使用 " + field + " = :date 或 :day8 限定本期，防止跨期累加"
                    )
            else:
                values = {code for tag, code in fixed if tag == "text" and code.strip()}
                if len(values) != 1:
                    raise ValueError("币种未参与分组，请以 " + field + " 限定单一币种，防止不同币种相加")
                codes.update(values)
    if len(codes) > 1:
        raise ValueError("来源过滤的币种不一致")
    return next(iter(codes), "")


def actions(db, branch, scope, body, stamp):
    blend = branch.get("blend")
    packet = body.get("assembly")
    if not blend or not isinstance(packet, dict) or packet.get("confirm") is not True:
        raise ValueError("请确认组合取值方案、来源范围及依据")
    choices = packet.get("fields")
    topics = {v["id"]: v for v in blend["topics"]}
    if (
        not isinstance(choices, dict)
        or not choices
        or set(choices) - topics.keys()
        or not all(isinstance(p, dict) for p in choices.values())
    ):
        raise ValueError("请在本场选择可组合的目标字段")
    if any(k in scope["fields"] for k in choices) and packet.get("replace") is not True:
        raise ValueError("需明确确认替换这些目标的原评审")
    prior = {k for k, v in scope["fields"].items() if v.get("assembly")}
    if prior - choices.keys():
        raise ValueError("同一场的已组合字段需一同复核。取消组合请先对该字段单独改为补访")
    needs = bindings(branch, scope, choices)
    aliases = {lane["id"]: lane for lane in blend["lanes"]}
    sources = {s["id"]: s for s in branch["related"]}
    result = []
    details = set()
    units = {}
    total = 0
    for fid, t in topics.items():
        if fid not in choices:
            continue
        plan = terms(t, choices[fid], aliases)
        for v in plan["terms"]:
            details.add(v["source"])
            key = (v["source"], v["column"])
            if units.setdefault(key, v["unit"]) != v["unit"]:
                raise ValueError("同源同列的金额单位不一致")
            total += 1
        result.append(stamp | dict(field=fid, decision="采纳", option="", assembly=plan))
    if total > 256:
        raise ValueError("每场最多 256 项字段组成")
    active = details | set(needs["attrs"].values())
    if len(active) >= cc.LIMIT:
        raise ValueError("每场最多纳入 23 路非主表来源")
    settings = exact(packet.get("lanes"), active, "请为所有使用的来源核实匹配及缺失策略，不接受无关来源")
    mode = packet.get("duplicates")
    if len(details) > 1:
        if mode not in ("全局唯一", "独立编号"):
            raise ValueError("请核实跨系统流水编号范围")
        if mode == "全局唯一":
            fingerprints = [shape(aliases[k]) for k in sorted(details)]
            if any(f != fingerprints[0] for f in fingerprints[1:]):
                raise ValueError("跨源防重需各路流水唯一键的顺序、类型及业务含义一致")
    elif mode != "单路":
        raise ValueError("单路明细只在本来源内检查唯一键")
    lanes = []
    currencies = {}
    for key, lane in aliases.items():
        if key not in active:
            continue
        cfg = settings[key]
        r = sources[key]
        if lane["blocked"]:
            raise ValueError(lane["blocked"][0])
        detail = key in details
        if detail and set(needs["keys"].values()) - {p["left"] for p in r["join"]}:
            raise ValueError("明细分组需要覆盖全部目标主键")
        clause = validate_filter(db, r, cfg.get("where", ""), cfg.get("allRows"))
        currencies[key] = verify_dimensions(lane, r["table"], clause)
        missing = cfg.get("missing")
        extra = cfg.get("extra")
        if missing not in (("拒绝", "留空", "按零") if detail else ("拒绝", "留空")) or extra not in (
            "拒绝",
            "登记",
        ):
            raise ValueError("需确认来源未命中及选外处理。仅明细缺行允许按零")
        lanes.append(
            dict(
                source=key,
                alias=lane["alias"],
                role=lane["role"],
                where=clause,
                missing=missing,
                extra=extra,
                group="同号检查" if detail and mode == "全局唯一" else "",
                identity=[c["field"] for c in lane["identity"]],
            )
        )
    for v in result:
        currency = {currencies[t["source"]] for t in v["assembly"]["terms"] if t["op"] == "求和"}
        if len(currency) > 1:
            raise ValueError("同一目标不能累加不同币种或混用定币和未定币的来源")
    result[0]["layout"] = dict(
        lanes=lanes, dependencies=needs, duplicates=mode, fields=[v["field"] for v in result]
    )
    return result


def register_filters(db, t, entries, where, columns=()):
    from . import agent_fields, agent_sheet

    if not where and not columns:
        return
    _, filters = etl_design.predicate(where, t["table"], "2000-01-01")
    by_name = {c["field"].casefold(): c for c in agent_fields.metadata(db, t)}
    for col in [*filters, *columns]:
        c = by_name.get(col.casefold())
        if not c:
            raise ValueError("过滤、来源或唯一键字段已不在当前字典")
        agent_sheet.register(entries, t, c)


def write(db, branch, scope, raw, sheets, entries, sid):
    main = branch["main"]
    register_filters(db, main, entries, scope["where"])
    reviewed = {k: v for k, v in scope["fields"].items() if v.get("assembly")}
    if not reviewed:
        return None
    layout = scope.get("layout")
    if (
        not layout
        or set(layout["fields"]) != set(reviewed)
        or layout["dependencies"] != bindings(branch, scope, reviewed)
    ):
        raise ValueError("主键、属性或组合字段已调整，请重新完成本场组合评审")
    from . import agent_sheet

    for name, header in cc.LAYOUT.items():
        if name not in sheets:
            if any(name.casefold() == k.casefold().strip() for k in sheets):
                raise ValueError("组合附表名称冲突")
            sheets[name] = [header.split()]
            raw["sheets"].append(dict(name=name, headerRow=1, rows=sheets[name]))
    lanes = sheets[cc.LANES]
    rows = sheets[cc.TERMS]
    lanes.append([sid, "BASE", main["system"], main["table"], "主表", *[""] * 7, provenance(scope)])
    sources = {s["id"]: s for s in branch["related"]}
    attached = defaultdict(list)
    for fid in layout["fields"]:
        v = reviewed[fid]
        for t in v["assembly"]["terms"]:
            rows.append(
                [
                    sid,
                    fid,
                    t["alias"],
                    t["column"],
                    t["op"],
                    t["direction"],
                    t["unit"],
                    t["targetUnit"],
                    provenance(v),
                ]
            )
            if t["column"]:
                attached[t["source"]].append(t["column"])
    for lane in layout["lanes"]:
        key = lane["source"]
        t = sources[key]
        for pair in t["keyEvidence"]:
            agent_sheet.register(entries, main, pair["left"])
            agent_sheet.register(entries, t, pair["right"])
        register_filters(db, t, entries, lane["where"], lane["identity"] + attached[key])
        join = [",".join(p[k] for p in t["join"]) for k in ("left", "right")]
        lanes.append(
            [
                sid,
                lane["alias"],
                t["system"],
                t["table"],
                lane["role"],
                *join,
                ",".join(lane["identity"]),
                lane["where"],
                lane["missing"],
                lane["extra"],
                lane["group"],
                layout["duplicates"] + " · " + provenance(layout)[:565],
            ]
        )
    return dict(
        sources=len(layout["lanes"]) + 1,
        fields=len(reviewed),
        terms=sum(len(v["assembly"]["terms"]) for v in reviewed.values()),
        excluded=sum(len(v["assembly"]["skipped"]) for v in reviewed.values()),
        duplicates=layout["duplicates"],
    )
