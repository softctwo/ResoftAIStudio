"""Trace fields of one QA finding using project evidence, never a column-name guess.

The selected hit or held condition is resolved again on every request. Ambiguous keys
are not matched between rounds. Raw values are compared before presentation clipping.
"""

from __future__ import annotations

import json
from decimal import Decimal, localcontext
from . import extract_trace, quality_evidence, rule_examples
from . import rule_conditions as gates
from .standard_spec import digest

ROUND_NAMES = ("previous", "current")
SUBSTITUTIONS = {"empty": "来源为空", "unmatched": "关联未匹配", "unknown": "码表未命中"}
ROLES = {"sum": "合计分项", "unique_with": "组合键"}
SIMPLE = {"CONST": "常量", "NULL": "置空", "PERIOD": "报告日"}


def roles(rule):
    result = {rule["field"]: "检查字段"}
    if rule["check"] in gates.COMPOUND:
        active, excepted = gates.compile_terms(rule)
        result.update((f, "触发字段") for f, _ in active)
        result.update((f, "例外字段") for f, _ in excepted)
    else:
        role = ROLES.get(rule["check"], "触发字段" if rule["check"] == "required_if" else "对照字段")
        for field in rule_examples.dependencies(rule):
            result.setdefault(field, role)
    return result


def shown(value):
    return value[:600] + "…" if value is not None and len(value) > 600 else value


def bound(sources, alias, field, role):
    table = next((s for s in sources if s["table"].casefold() == alias.casefold()), None)
    if not table or table.get("grouped"):
        raise ValueError("无法核实取数表或记录粒度，请检查已归档来源")
    col = next((v for v in table["columns"] if v["field"].casefold() == field.casefold()), None)
    if not col:
        raise ValueError("取数列与联调绑定不符，请核实归档版本")
    return dict(
        role=role,
        table=table["table"],
        physical=table.get("physical", table["table"]),
        system=table.get("system", ""),
        field=col["field"],
        column=col["column"],
        line=table["line"],
        value=col["value"],
        sheet=table["sheet"],
        file=table["name"],
        sha=table["sha"],
    )


def component(part):
    return {
        k: part[k]
        for k in (
            "row",
            "alias",
            "system",
            "physical",
            "column",
            "columnHeader",
            "op",
            "sign",
            "unit",
            "targetUnit",
            "count",
            "subtotal",
            "status",
            "name",
            "sha",
            "sheet",
            "where",
            "keys",
            "foreign",
            "identity",
            "missing",
            "group",
        )
    }


def field_path(trace, definition, record):
    key = definition["targetField"]
    op = definition["operation"]
    source = definition["sourceField"]
    route = []
    parts = []
    if definition.get("composition"):
        parts = [component(t) for t in definition["composition"]["parts"]]
    elif op not in SIMPLE:
        if not source:
            raise ValueError("无法核实目标字段的原列")
        route.append(bound(trace["sources"], definition["sourceTable"], source, "主取"))
        if not route[0]["system"]:
            route[0]["system"] = definition["system"]
        if definition["relatedField"]:
            route.append(
                bound(trace["sources"], definition["relatedTable"], definition["relatedField"], "备用")
            )
    applied = definition["applied"]
    note = SIMPLE.get(op, "")
    if applied:
        note = SUBSTITUTIONS.get(applied, applied) + (
            " · 转取备用列" if op == "COALESCE" else " · 使用默认值"
        )
    elif op == "COALESCE":
        note = "使用主取列"
    elif op == "COMPOSE":
        note = f"{len(parts)} 路组成 · 请分别核对小计"
    elif route and route[0]["line"] is None:
        note = "关联未匹配"
    elif route and route[0]["value"] == "":
        note = "来源为空"
    if len(route) > 1 and not applied:
        route[1].update(unused=True, value=None)
    signature = [
        op,
        definition["parameters"],
        definition["targetType"],
        [[r[k] for k in ("role", "table", "physical", "system", "field", "column")] for r in route],
        [
            [
                r[k]
                for k in (
                    "alias",
                    "system",
                    "physical",
                    "column",
                    "columnHeader",
                    "op",
                    "sign",
                    "unit",
                    "targetUnit",
                    "where",
                    "keys",
                    "foreign",
                    "identity",
                    "missing",
                    "group",
                )
            ]
            for r in parts
        ],
    ]
    return dict(
        output=record["values"][key],
        name=definition["targetName"],
        sheet=definition["sheet"],
        row=definition["rowNo"],
        rule=definition["rule"] or op,
        operation=op,
        applied=applied,
        note=note,
        inputs=route,
        parts=parts,
        signature=digest(signature),
    )


def assessment(rule, record):
    reason = record.get("decision", {})
    if reason.get("scope", gates.APPLIES) != gates.APPLIES:
        return reason["scope"] + " · 未检查"
    if rule["skipBlank"] and not record["values"][rule["field"]].strip():
        return "按规则跳空 · 未检查"
    return "命中" if record["hit"] else "已检查 · 未命中"


def one_round(service, run, record, rule, names, parts=None):
    if not record:
        return None
    cfg = json.loads(run["config"])
    if rule not in cfg["plan"]["rules"]:
        raise ValueError("两轮质量规则有变化，无法按原条件对照")
    keys = cfg["plan"]["keys"]
    if record["identity"] and json.loads(record["identity"]) != [record["values"][f] for f in keys]:
        raise ValueError("测试业务键与原行不一致")
    base = dict(
        qualityId=run["id"],
        revision=run["revision"],
        qualitySha=run["sha"],
        fileSha=cfg["sha"],
        file=cfg["name"],
        line=record["line"],
        origin=record.get("origin", ""),
        outcome=assessment(rule, record),
    )
    if rule["check"] in gates.CONDITIONAL and gates.legacy(cfg["plan"], json.loads(run["summary"])):
        raise ValueError("旧版底稿没有完整条件覆盖证据，请按当前规则重新测试")
    if decision := record.get("decision"):
        base["assessment"] = dict(decision["terms"]) | {
            rule["field"]: decision["label"] + " · " + decision["target"]
        }
    if not base["origin"]:
        return base | dict(fields={k: dict(output=record["values"][k]) for k in names})
    data = extract_trace.trace(
        service,
        run["project"],
        dict(material=cfg["source"]["id"], line=record["line"]),
        inspection=dict(fields=set(names), headers=cfg["headers"], values=record["values"], sha=cfg["sha"]),
    )
    if parts is not None:
        parts.update(
            {d["targetField"]: d["composition"]["parts"] for d in data["fields"] if d["composition"]}
        )
    fields = {d["targetField"]: field_path(data, d, record) for d in data["fields"]}
    if set(fields) != set(names):
        raise ValueError("本条检查的字段未能逐一对应到归档取数定义")
    if [record["values"][k] for k in data["keys"]] != [str(v) for v in data["businessKey"]]:
        raise ValueError("联调业务键与送测文件不一致")
    return base | dict(
        fields=fields,
        run=data["id"],
        etlSha=data["sha"],
        merge=data["merge"],
        seq=data["seq"],
        pos=data["pos"],
        scene=data["scene"],
        sceneName=data["name"],
        table=data["target"],
        version=data["version"],
        date=data["date"],
        digest=data["digest"],
        where=data["where"],
        keys=data["keys"],
        key=data["businessKey"],
    )


def differences(first, last):
    """Per-term arithmetic is only valid when both bindings and units agree exactly."""
    for a, b in zip(first, last, strict=True):
        notes = []
        old, new = a["subtotal"], b["subtotal"]
        if old != new and old is not None and new is not None:
            with localcontext() as ctx:
                ctx.prec = len(old) + len(new) + 2
                delta = Decimal(new) - Decimal(old)
                if delta:
                    notes.append(f"{delta.normalize():+f} " + b["targetUnit"])
        if n := b["count"] - a["count"]:
            notes.append(f"{n:+d} 笔")
        if a["status"] != b["status"]:
            notes.append(a["status"] + " → " + b["status"])
        if notes:
            b["movement"] = " · ".join(notes)


def changed_fields(before, after):
    """Only describe observed changes. Source row numbers and filenames alone are not data changes."""
    flags = []
    if before["output"] != after["output"]:
        flags.append("送测值变化")
    if "signature" not in before or "signature" not in after:
        return flags
    if before["signature"] != after["signature"]:
        flags.append("取法或绑定变化")
    else:
        if any(
            a["value"] != b["value"]
            for a, b in zip(before["inputs"], after["inputs"], strict=True)
            if not a.get("unused") and not b.get("unused")
        ):
            flags.append("绑定原值变化")

        def totals(cell):
            return [(p["subtotal"], p["count"], p["status"]) for p in cell["parts"]]

        if totals(before) != totals(after):
            flags.append("分路贡献变化")
            differences(before["parts"], after["parts"])
    if before["applied"] != after["applied"]:
        flags.append("替代取值变化")
    return flags


def trim(fields):
    for data in fields.values():
        for cell, key in [(data, "output"), *((r, "value") for r in data.get("inputs", []))]:
            brief = shown(cell[key])
            if brief != cell[key]:
                cell["length"] = len(cell[key])
                cell["clipped"] = True
                cell[key] = brief
        data.pop("signature", None)


def resolve(service, row, parent, body, *, routes=None):
    if any(k in body for k in ("source", "material", "field", "rule", "parent", "record", "side")):
        raise ValueError("请从测试项选择要核实的记录，不可替换材料、规则或原行")
    if sum(k in body for k in ("hit", "condition", "composition")) != 1 or (
        "condition" not in body and "line" in body
    ):
        raise ValueError("请选择一条异常、条件待核记录或组成变动项")
    context = quality_evidence.detail(service, row, parent, body, trace_context=True)
    rule = context["rule"]
    names = roles(rule)
    cfg = json.loads(row["config"])
    if parent:
        old = json.loads(parent["config"])
        if row["family"] != parent["family"] or old["plan"] != cfg["plan"]:
            raise ValueError("两轮口径不一致，无法核实原行")
    records = [context[k] for k in ROUND_NAMES if context[k]]
    if not any(r.get("origin") for r in records):
        raise ValueError("当前记录没有可核实的联调直接输出或合并送测原件")
    if len(records) == 2 and (not records[0]["identity"] or records[0]["identity"] != records[1]["identity"]):
        raise ValueError("业务键不完整或未对齐，不能把不同记录合并核实")
    sides = {
        name: one_round(
            service, run, context[name], rule, names, None if routes is None else routes.setdefault(name, {})
        )
        for name, run in zip(ROUND_NAMES, (parent, row), strict=True)
    }
    old, now = sides.values()
    fields = [
        dict(
            field=k,
            role=role,
            changes=changed_fields(old["fields"][k], now["fields"][k]) if old and now else [],
        )
        for k, role in names.items()
    ]
    alerts = []
    if "composition" in body:
        alerts.append("从组成变化进入，按该字段在本计划中的首条检查定位。明细变化与规则命中分开核实。")
    if parent and (not old or not now):
        alerts.append("仅一轮有可定位的记录，不能推断另一轮的取数。")
    if any(s and not s["origin"] for s in sides.values()):
        alerts.append("一侧只有送测原值，未按文件名、行号或同名列推断其取数。")
    if old and now and old["origin"] and now["origin"]:
        for key, label in [
            ("table", "目标表"),
            ("scene", "取数场景"),
            ("date", "联调日期"),
            ("digest", "工作簿"),
            ("where", "取数条件"),
        ]:
            if old[key] != now[key]:
                alerts.append(label + "发生变化，请核实适用范围。")
        if old["keys"] != now["keys"] or old["key"] != now["key"]:
            alerts.append("两轮的联调主键不同，本页仅按测试业务键对照，请复核粒度。")
    if now and "未检查" in now["outcome"]:
        alerts.append("本轮未按原条件完成检查，核实触发码、空值策略和例外依据后再复测。")
    same = [
        item["field"]
        for item in fields
        if "分路贡献变化" in item["changes"] and "送测值变化" not in item["changes"]
    ]
    if same:
        alerts.append(
            "、".join(same)
            + " 送测值未变，分路金额、笔数或缺行状态有变化。请核查各路明细，差额按本轮减上轮计算。"
        )
    identity = records[0]["identity"]
    if not identity:
        alerts.append("没有唯一完整的测试业务键，仅追溯这一笔，不跨轮匹配。")
    proof = dict(
        rule=rule,
        fields=fields,
        keys=cfg["plan"]["keys"],
        key=json.loads(identity) if identity else [],
        demo=cfg["demo"],
        alerts=alerts,
        **sides,
    )
    if ref := cfg.get("book"):
        link = next((c for c in ref["clauses"] if c["id"] == rule["id"]), None)
        if not link:
            raise ValueError("已发布规则缺少条款依据，请核实原版本")
        proof["book"] = {k: ref[k] for k in ("revision", "title", "reference", "day", "digest")} | dict(
            link=link
        )
    from . import quality_members

    proof["pairing"] = {
        k: quality_members.status(old, now, k)
        for k in names
        if any(s and s["fields"][k].get("parts") for s in (old, now))
    }
    proof["stamp"] = digest(proof)
    for side in sides.values():
        if side:
            trim(side["fields"])
    return proof


def handle(service, row, parent, body, op):
    if op in ("traceMoves", "traceMovesFile", "traceOrder"):
        from . import quality_members

        routes = {}
        proof = resolve(service, row, parent, body, routes=routes)
        return quality_members.handle(service, row["project"], proof, routes, body, op)
    proof = resolve(service, row, parent, body)
    if op == "traceRow":
        return proof
    if body.get("confirmed") is not True or body.get("stamp") != proof["stamp"]:
        raise ValueError("请重新核实原行、版本和摘要，再确认导出内部底稿")
    from .quality_trace_file import workbook

    return workbook(proof)
