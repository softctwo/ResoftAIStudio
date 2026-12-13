"""Apply reviewed amount columns from the same independent snapshot as one atomic draft change."""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from decimal import localcontext

from . import delta_lookup as lookup, delta_math as math, standard_spec as spec
from .reconciliation import required


def choices(form, body):
    raw = body.get("config")
    columns = body.get("amounts")
    if not isinstance(raw, dict) or "aggregate" in raw:
        raise ValueError("多列匹配仅支持同一张逐笔快照。流水请按项目单独汇总")
    if not isinstance(columns, dict) or set(columns) - set(math.VALUES) or not 2 <= len(columns) <= 4:
        raise ValueError("请指定同一底稿的两至四个核实项目")
    result = {}
    used = set()
    for role in math.VALUES:
        if role not in columns:
            continue
        option = columns[role]
        if role in form.get("lookups", {}):
            raise ValueError(math.LABELS[role] + "已经关联底稿，请先核实原引用")
        if not isinstance(option, dict) or set(option) != {"amount", "unit"}:
            raise ValueError("每栏只需指定取值列和原单位")
        col = required(option["amount"], 128, "请选择要核实的金额列")
        if col.casefold() in used:
            raise ValueError("不同复算项目不能共用同一底稿金额列")
        used.add(col.casefold())
        result[role] = raw | dict(kind=role, amount=col, unit=option["unit"])
    return result


def preview(facts, form, plans, previous):
    indexed = {k: {r["ref"]: r for r in p["rows"]} for k, p in plans.items()}
    statuses = Counter()
    signals = Counter()
    rows = []
    for item in facts["items"]:
        ref = item["ref"]
        actual = deepcopy(form["answers"].get(ref, {}))
        cells = {}
        errors = []
        for role, by_ref in indexed.items():
            entry = by_ref[ref]
            prior = actual.get(role, "")
            value = entry.get("value")
            error = entry.get("error", "")
            if role == "before" and error == "无历史侧金额":
                cells[role] = dict(status="无历史侧", skip=True)
                continue
            if not error and prior and prior != value:
                error = "金额冲突"
            if not error and role in ("ledger", "scope") and not actual.get("base"):
                error = "缺独立底数"
            if not error:
                try:
                    lookup.avoid_reuse(plans[role], [entry], previous)
                    math.number(value)
                except ValueError as exc:
                    error = str(exc)
            if error:
                errors.append(math.LABELS[role] + " · " + error)
            else:
                actual[role] = value
            cells[role] = dict(
                status=error or ("同值补证" if prior else "可带入"),
                prior=prior,
                value=value,
                raw=entry.get("raw"),
                observed=entry.get("observed"),
                line=entry.get("line"),
                valid=not error,
            )
        calc = None
        if not errors:
            with localcontext() as ctx:
                ctx.prec = 80
                calc = math.one(item, actual)
            if item["lv"] is None and calc["ledger"] not in ("", "0"):
                calc["signals"].insert(0, "本次缺行，先核实账外台账")
            signals.update(calc["signals"])
        status = "需核实" if errors else "可带入"
        statuses[status] += 1
        first = next(iter(indexed.values()))[ref]
        rows.append(
            dict(
                ref=ref,
                key=item["key"],
                currency=first["currency"],
                lv=item["lv"],
                rv=item["rv"],
                lines=first["lines"],
                hits=first["hits"],
                cells=cells,
                math=calc,
                errors=errors,
                ready=not errors,
            )
        )
    first = next(iter(plans.values()))
    return dict(
        rows=rows,
        statuses=dict(statuses),
        signals=dict(signals),
        stats=first["stats"],
        name=first["name"],
        sha=first["sha"],
        roles=list(plans),
        columns={k: dict(amount=p["config"]["amount"], unit=p["config"]["unit"]) for k, p in plans.items()},
    )


def handle(service, db, project, facts, body, proof):
    work = deepcopy(proof["form"])
    configs = choices(work, body)
    results = lookup.resolve(service, db, project, facts, configs)
    plans = {k: results[k] for k in configs}
    known = list(proof.get("matches", []))
    token = spec.digest(["columns-v1", proof["digest"], [(k, p["stamp"]) for k, p in plans.items()]])
    view = preview(facts, work, plans, known)
    if body["op"] == "proofSetScan":
        return view | dict(token=token)
    if body.get("confirmed") is not True or body.get("token") != token:
        raise ValueError("调查内容或匹配依据变化，请重新预检并确认")
    selection = lookup.pick(view, body.get("selection"))
    added = {}
    for role, p in plans.items():
        refs = [x["ref"] for x in selection if not x["cells"][role].get("skip")]
        if not refs:
            continue
        chosen = lookup.pick(lookup.current(p, work["answers"]), refs)
        lookup.bind(work, p, chosen, known)
        known.append(p | dict(rows=chosen))
        added[role] = len(chosen)
    if not added:
        raise ValueError("没有可带入的金额")
    return dict(form=work, count=len(selection), added=added)
