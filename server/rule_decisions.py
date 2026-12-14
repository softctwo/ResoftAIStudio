"""Validate reviewer choices, run a complete rule suite and calculate a reproducible release proof."""

from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal
from . import (
    quality_core,
    quality_population,
    requirements,
    rule_conditions,
    rule_exclusions,
    rule_order,
    rule_examples,
    rule_effects,
    standard_spec,
)
from .workbench import checked

MODES = ("执行", "人工核验", "不适用", "待核实")
CELLS = {"id": 40, "field": 64, "check": 32, "arg": 256, "message": 200}


def safe(v, max_len):
    t = checked(v, max_len)
    if t and not t.isprintable():
        raise ValueError("规则内容请使用单行纯文本")
    return t


def serial(r):
    if not isinstance(r, dict):
        raise ValueError("检查项格式无效")
    rule = {k: safe(r.get(k, ""), n) for k, n in CELLS.items()}
    level = r.get("level", "阻断")
    skip = r.get("skipBlank", False)
    if level not in ("阻断", "提示") or type(skip) is not bool:
        raise ValueError("请核实级别和空值策略")
    return rule | dict(level=level, skipBlank=skip)


def draft(a, raw):
    if (
        not isinstance(raw, dict)
        or not isinstance(raw.get("items"), list)
        or len(raw["items"]) != len(a["items"])
    ):
        raise ValueError("请逐项整理条款处置")
    tests = raw.get("tests", {})
    if not isinstance(tests, dict) or len(tests) > quality_core.MAX_RULES:
        raise ValueError("用例清单无效")
    headers = [f["field"] for f in a["target"]["fields"]]
    keys = raw.get("keys", [])
    if (
        not isinstance(keys, list)
        or len(keys) > 8
        or any(k not in headers for k in keys)
        or len(keys) != len(set(keys))
    ):
        raise ValueError("业务键需选 0 到 8 个不重复的字段")
    data = dict(
        title=safe(raw.get("title", ""), 78),
        scope=safe(raw.get("scope", ""), 240),
        keys=keys,
        start=requirements.due(raw.get("start", "")),
        end=requirements.due(raw.get("end", "")),
        demo=a["document"]["kind"] == "demo",
        items=[],
        tests={},
    )
    bounds = quality_population.normalize(raw.get("population"), headers)
    if bounds:
        if bounds["asOf"]:
            raise ValueError("发文规则应使用执行时的报告日")
        data["population"] = bounds
    if not data["title"]:
        raise ValueError("请填写规则集名称")
    if data["end"] and data["end"] < data["start"]:
        raise ValueError("适用结束日早于起始日")
    uses = {}
    for clause, item in zip(a["items"], raw["items"], strict=True):
        ref = clause["id"]
        if not isinstance(item, dict) or item.get("mode") not in MODES or item.get("ref") != ref:
            raise ValueError("条款编号或处置方式不匹配，请重新研判")
        rules = item.get("rules", [])
        if not isinstance(rules, list) or len(rules) > 16:
            raise ValueError(ref + " · 每段最多 16 条检查")
        rows = [serial(r) for r in rules]
        mode = item["mode"]
        if mode == "执行":
            for r in rows:
                if r["id"] in tests:
                    if r["id"] in uses:
                        raise ValueError("附带用例的规则编号不能重复")
                    uses[r["id"]] = r
        data["items"].append(
            dict(
                ref=ref,
                mode=mode,
                rules=rows,
                reason=safe(item.get("reason", ""), 480),
                ack=item.get("ack") is True,
            )
        )
    if set(tests) - set(uses):
        raise ValueError("存在未绑定到执行规则的自定义用例，请先核实")
    for key, test in tests.items():
        r = uses[key]
        names = [r["field"], *rule_examples.dependencies(r)]
        if not set(names) <= set(headers):
            raise ValueError("用例引用了本次接口以外的字段")
        data["tests"][key] = rule_examples.custom_examples(test, names)
    return data


def conflicts(rules):
    rule_exclusions.check(rules)
    by_field = defaultdict(list)
    domains = {}
    seen = {}
    for r in rules:
        key = r["field"], r["check"], r["arg"]
        if key in seen:
            raise ValueError(f"{r['id']} 与 {seen[key]} 重复，请合并或说明其他条款由哪条规则覆盖")
        seen[key] = r["id"]
        by_field[r["field"]].append(r)
    for f, group in by_field.items():
        allowed = None
        lower = upper = None
        for r in group:
            kind, arg = r["check"], r["arg"]
            if kind in ("is", "enum"):
                options = {arg} if kind == "is" else set(arg.split("|"))
                if len(options) != len(arg.split("|")) or any(v != v.strip() for v in options):
                    raise ValueError(r["id"] + " · 码表存在重复值、空格或无法识别的固定值")
                allowed = options if allowed is None else allowed & options
            if kind == "range":
                a, b = map(Decimal, arg.split("|"))
                lower = a if lower is None else max(lower, a)
                upper = b if upper is None else min(upper, b)
            if kind == "nonnegative":
                lower = max(lower or 0, Decimal(0))
        if allowed is not None and not allowed:
            raise ValueError(f + " 的固定值与枚举规则没有共同允许值")
        if lower is not None and upper is not None and lower > upper:
            raise ValueError(f + " 的区间与非负要求互相矛盾")
        kinds = {r["check"] for r in group}
        if {"date", "date8"} <= kinds:
            raise ValueError(f + " 同时要求两种互斥的日期格式")
        if allowed is not None:
            domains[f] = allowed
            from .data_enhanced import validate_rules

            simple = [
                r
                for r in group
                if r["check"] not in ("is", "enum", "unique", "blank") and not rule_examples.dependencies(r)
            ]
            checks = validate_rules(simple, [{f: ""}])
            if checks and not any(all(test(0, {f: value})[0] for test in checks) for value in allowed):
                raise ValueError(f + " 的所有允许值均不满足其他检查，请核实")

    rule_order.consistency(rules, domains)
    for rule in rules:
        if rule["check"] in rule_conditions.COMPOUND:
            include, exceptions = rule_conditions.compile_terms(rule)
        elif rule["check"] == "required_if":
            name, _, code = rule["arg"].partition("=")
            include, exceptions = [(name, [code])], []
        else:
            continue
        for name, choices in include + exceptions:
            missing = set(choices) - domains.get(name, set(choices))
            if missing:
                raise ValueError(
                    f"{rule['id']} 条件码 {name} 的 {'、'.join(sorted(missing))} 不在本版枚举或固定值范围内"
                )
        if exceptions and all(
            name in domains and domains[name] <= set(choices) for name, choices in exceptions
        ):
            raise ValueError(f"{rule['id']} 的例外覆盖了本版全部允许值，规则无法触发")


def preview(a, d):
    rules = []
    trace = []
    by_mode = Counter()
    pending = []
    manual = []
    alerts = []
    required = set()
    for clause, item in zip(a["items"], d["items"], strict=True):
        mode = item["mode"]
        codes = item["rules"]
        ref = item["ref"]
        by_mode[mode] += 1
        if mode == "待核实":
            pending.append(ref + " 尚未处置")
            continue
        if not item["ack"]:
            pending.append(ref + " 未逐条确认")
        if mode != "执行":
            if not item["reason"]:
                pending.append(ref + " 缺少处置依据")
            if mode == "人工核验":
                manual.append(ref)
            continue
        if not codes:
            raise ValueError(ref + " · 请选择执行条件，或改为人工核验")
        if clause["dismissed"]:
            raise ValueError(ref + " · 要求追踪中已确认不适用，请先核实原条款")
        hints = clause["hints"]
        changed = codes != hints["rules"]
        if (changed or hints["alerts"]) and not item["reason"]:
            pending.append(ref + " 需说明人工选择、例外与空值策略")
        if changed:
            alerts.append(ref + " · 采用人工编制或修改的检查")
        for r in codes:
            if not r["message"]:
                raise ValueError(ref + " · 请填写检查项业务含义")
            rules.append(r)
            if r["check"] == "required":
                required.add(r["field"])
            if r["check"] in rule_conditions.COMPOUND:
                alerts.append(f"{ref} · 核对同列多码、各列同时满足和排除范围，不能将空白当作符合例外")
            trace.append(
                dict(
                    id=r["id"],
                    ref=ref,
                    item=clause["item"],
                    article=clause["article"],
                    line=clause["line"],
                    page=(clause.get("pdf") or {}).get("number"),
                    text=clause["text"],
                    basis=item["reason"],
                    changed=changed,
                )
            )
    if not rules:
        raise ValueError("至少需要一条执行规则。其余条款请明确记录处置方式")
    headers = [f["field"] for f in a["target"]["fields"]]
    plan = quality_core.prepare(
        dict(
            name=d["title"],
            scope=d["scope"],
            kind="compliance",
            keys=d["keys"],
            rules=rules,
            population=d.get("population"),
        ),
        headers,
    )
    conflicts(plan["rules"])
    guarded = {r["field"] for r in rules if r["check"] in ("enum", "is")}
    dependencies = {
        name
        for r in rules
        if r["check"] in rule_conditions.COMPOUND
        for name in rule_conditions.dependencies(r)
    }
    if unchecked := sorted(dependencies - guarded):
        alerts.append(
            "以下条件列未配置枚举或固定值检查。请与接口码表核对，其他码可能导致未触发或例外不成立 · "
            + " / ".join(unchecked[:12])
        )
    if not d["start"]:
        pending.append("请填写适用起始日")
    if not d["scope"]:
        pending.append("请明确机构、表名、时点与适用数据范围")
    if not d["keys"]:
        alerts.append("未配置业务键，复测不能逐行对齐，可能无法批量销项")
    if manual:
        alerts.append(f"另有 {len(manual)} 条需人工核验，本规则版本不能提供该部分结论")
    blanks = sorted({r["field"] for r in rules if r["skipBlank"] and r["field"] not in required})
    if blanks:
        alerts.append("下列字段仅对有值记录检查，需另行核实缺失值 · " + " / ".join(blanks[:12]))
    if a["document"]["total"] != len(a["items"]):
        alerts.append("本版仅检查所选条款，不能代表发文全量覆盖")
    if a["target"]["kind"] == "manual":
        alerts.append("手工接口未与项目字典绑定")
    if a["document"]["kind"] == "paste":
        alerts.append("原文为手工提供，须与正式发文版本核对")
    tests = rule_examples.suite(plan["rules"], d["tests"])
    if tests["failed"]:
        pending.append(f"{tests['failed']} 个用例预期与执行结果不一致")
    result = dict(
        plan=plan,
        trace=trace,
        tests=tests,
        alerts=alerts,
        pending=pending,
        manual=manual,
        counts=dict(by_mode),
    )
    effects = rule_effects.audit(a, d)
    if effects:
        result["effects"] = effects
        alerts.append(
            f"相对原文初选，修改 {effects['modified']} 项，移出自动检查 {effects['removed']} 项，新增 {effects['added']} 项。同批合成样例减少命中 {effects['fewer']}、增加命中 {effects['more']}、适用变化 {effects['scope']}。请核实业务依据。"
        )
    result["proof"] = standard_spec.digest([a["stamp"], d, result])
    return result
