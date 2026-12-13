"""Append counterexamples to a confirmed workbook. Never return or fill projected answers."""

from __future__ import annotations

from copy import deepcopy
from itertools import islice

from . import (
    mapping_excel,
    standard_spec as spec,
    standards,
    trial_compute,
    trial_seed_data as seed,
    trial_sheet as sheet,
)

LIMIT = 6
MAX_ATTEMPTS = 24


def edits(kit, variant, base, n):
    """Yield single changes to the business condition from typed inputs."""
    main = kit.main
    if variant.where is not None:
        key = variant.subject.casefold()
        for item in kit.exclusions():
            if item.at[1] == key:
                yield {key: item.value}, item.focus
        for _, vs in kit.terms[key]:
            for raw in sorted(vs):
                yield {key: raw}, "例外"
        yield {key: None}, "空值"
        return
    if variant.join:
        before = kit.d.plan.joins[variant.join][0].split(",")
        kept = variant.pair[0].split(",")
        missing = [a.casefold() for a in before if a not in kept]
        if missing:
            # One main row keeps every other component but must miss the lookup on this component.
            key = missing[0]
            for k in range(3):
                yield {key: kit.value((main, key), n + k)}, "关联"
        else:
            a, b = (v.casefold() for v in before[:2])
            yield {a: base[b], b: base[a]}, "关联"
        return
    if variant.field < 0:
        return
    f = kit.d.plan.fields[variant.field]
    main = f.origin.casefold()
    if not f.source:
        return
    name = f.source.casefold()
    address = main, name
    if variant.group in ("校验", "空值"):
        yield {name: None}, "空值"
        if f.op != "DICT" or variant.group != "空值":
            return
    if f.op == "COALESCE":
        if variant.changes.get("source"):
            yield {name: kit.value(address, n)}, "关联"
        else:
            yield {name: None}, "关联"
        return
    if variant.group == "来源":
        yield {name: kit.value(address, n)}, "正常"
        # Sometimes the alternate source column can be changed without altering the key.
        other = variant.changes.get("source", "").casefold()
        if other and (main, other) not in kit.bound:
            yield {other: kit.value((main, other), n)}, "正常"
        return
    if f.op == "DICT" and variant.changes.get("codes"):
        for key, c in f.codes.items():
            if variant.changes["codes"].get(key) != c:
                yield {name: key}, "码值"
    for probe in kit.field_probes(f):
        if probe.at == address:
            yield {name: probe.value}, probe.focus


def matrix(kit, index, ident, ref, before, after, triggers):
    """Show business changes and any additional key needed to isolate the new sample."""
    src = kit.d.sources[index]
    table = src["key"]
    names = [name.casefold() for name in src["fields"]]
    changes = []
    for pos, key in enumerate(names):
        if before[key] != after[key]:
            col = (sheet.LOOKUP if index else sheet.CASES).index(ident) + 5
            label = kit.meta[table, key]
            changes.append(
                dict(
                    name=label[0],
                    label=label[1],
                    before=before[key],
                    after=after[key],
                    position=mapping_excel._label(col) + str(pos + 3),
                    key=(table, key) in kit.keys,
                    trigger=key in triggers,
                )
            )
    if not changes or any(not seed.safe(c["after"]) for c in changes):
        return
    return dict(
        id=ident,
        index=index,
        table=src["table"],
        basedOn=ref,
        changes=changes,
        row=dict(id=ident, values=[after[k] for k in names]),
    )


def populated(kit, packet, index, ref):
    src = kit.d.sources[index]
    names = [name.casefold() for name in src["fields"]]
    row = next(r for r in packet["data"]["inputs"][index] if r["id"] == ref)
    return dict(zip(names, row["values"], strict=True))


def related(kit, variant, packet, data, old, n):
    """Clone one actually matched B row and re-key the pair without touching any original lookup."""
    table = kit.d.plan.fields[variant.field].origin.casefold()
    idx = next(i for i, s in enumerate(kit.d.sources) if s["key"] == table)
    source = kit.d.sources[idx]
    ref = old["joins"][idx - 1]
    used = {r["id"] for r in data["inputs"][idx]}
    bid = next((k for k in sheet.LOOKUP if k not in used), None)
    if not ref or not bid:
        return
    raw = populated(kit, packet, idx, ref)
    key_cols = seed.join_key(source)
    prefer = sorted(key_cols, key=lambda pair: (kit.main, pair[0]) in kit.keys)
    for edit, focus in edits(kit, variant, raw, n):
        if any(b in edit for _, b in key_cols) or all(raw[k] == v for k, v in edit.items()):
            continue
        for a, b in prefer:
            if a in kit.terms:
                continue
            code = kit.value((kit.main, a), n)
            if code == raw[b] or code is None:
                continue
            clone = matrix(kit, idx, bid, ref, raw, raw | edit | {b: code}, edit)
            if clone:
                yield {a: code}, focus, clone


def candidates(kit, variant, packet, data, new_id):
    table = kit.main
    keys = [
        f.source.casefold() for f in kit.d.plan.fields if f.key and f.source and f.origin.casefold() == table
    ]
    joins = {a for child in kit.d.sources[1:] for a, _ in seed.join_key(child)}
    n = sheet.CASES.index(new_id) + 1
    field = kit.d.plan.fields[variant.field] if variant.field >= 0 else None
    for old in packet["result"]["items"]:
        if old["actual"] != "纳入":
            continue
        orig = old["id"]
        before = populated(kit, packet, 0, orig)
        if field and field.origin and field.origin.casefold() != table:
            items = related(kit, variant, packet, data, old, n)
        else:
            items = ((changes, focus, None) for changes, focus in edits(kit, variant, before, n))
        for edit, focus, lookup in items:
            if all(before[k] == v for k, v in edit.items()):
                continue
            if variant.where is None and any(k in kit.terms for k in edit):
                continue
            after = before | edit
            if not any(key in edit for key in keys):
                free = next((key for key in keys if key not in joins and key not in kit.terms), None)
                if free:
                    after[free] = kit.value((table, free), n)
            main = matrix(kit, 0, new_id, orig, before, after, edit if not lookup else {})
            if main:
                yield [main, lookup] if lookup else [main], focus


def signature(item):
    return (item["actual"], item["values"], item["issues"], item["joins"], item["fallback"])


def observed(root, design, data):
    rows, faults, errors, _ = trial_compute.execute(root, design, data)
    if errors:
        return {}
    results = {}
    for c in data["cases"]:
        ident = c["id"]
        line = sheet.CASES.index(ident) + 1
        errors = faults.get(line, [])
        row = rows.get(line)
        status = "排除" if not row else "拦截" if errors else "纳入"
        results[ident] = dict(actual=status, issues=errors, **(row or dict(values=[], joins=[], fallback=[])))
    return results


def difference(design, left, right):
    if left["actual"] != right["actual"] or left["issues"] != right["issues"]:
        return "记录处置"
    if left["actual"] == "纳入" and any(
        not trial_compute.same(f, a, b)
        for f, a, b in zip(design.plan.fields, left["values"], right["values"], strict=True)
    ):
        return "字段取值"


def discriminates(root, design, variant, sample, new_id, current, prior):
    keep = observed(root, design, sample)
    if not keep or any(signature(keep[k]) != signature(old) for k, old in current.items()):
        return
    left = keep[new_id]
    if len(left["issues"]) > 1 or any(x["reason"] in ("主键重复", "主键缺失") for x in left["issues"]):
        return
    if left["issues"] and variant.field >= 0 and left["issues"][0]["field"] != variant.target:
        return
    other = observed(root, variant.apply(design), sample)
    kind = difference(design, left, other[new_id]) if other else None
    if not kind:
        return
    if variant.where is not None and any(p["reason"] == "主键重复" for p in other[new_id]["issues"]):
        return
    # New lookup rows can create non-unique keys under earlier weakened joins. Do not lose
    # the ability to distinguish an earlier addition while preparing a later one.
    for ident, earlier in prior:
        again = observed(root, earlier.apply(design), sample)
        if not again or not difference(design, keep[ident], again[ident]):
            return
    return keep, kind


def prepare(root, design, packet, body, choices, result):
    wanted = body.get("numbers")
    if (
        not isinstance(wanted, list)
        or not 1 <= len(wanted) <= LIMIT
        or any(type(n) is not int for n in wanted)
        or len(set(wanted)) != len(wanted)
    ):
        raise ValueError("请在本页选择 1 至 6 项未检出情形")
    gaps = {v["number"]: v for v in result["items"] if v["state"] == "未检出"}
    if set(wanted) - set(gaps):
        raise ValueError("只能补充本页未检出的情形，请重新查看清单")
    data = deepcopy(packet["data"])
    data.update(owner="", basis="")
    used = {c["id"] for c in data["cases"]}
    left = [key for key in sheet.CASES if key not in used]
    schema = packet["schema"]
    kit = seed.Inputs(design, schema, data["date"])
    current = {item["id"]: item for item in packet["result"]["items"]}
    rows = []
    skipped = []
    room = MAX_ATTEMPTS
    prior = []
    for no in sorted(wanted):
        v = choices[no - 1]
        entry = dict(number=no, title=v.title, subject=v.subject, refs=v.refs, action=v.action)
        if not left:
            skipped.append(entry | dict(reason="本轮已满 20 笔，可在新的独立样例文件中补充。"))
            continue
        new_id = left[0]
        tried = set()
        for changes, focus in islice(candidates(kit, v, packet, data, new_id), 60):
            key = tuple((e["index"], tuple(e["row"]["values"])) for e in changes)
            if key in tried:
                continue
            if room <= 0 or len(tried) >= 8:
                break
            tried.add(key)
            room -= 1
            orig = changes[0]["basedOn"]
            note = f"补测 · 参考 {orig} 更换输入。请核实 {v.subject}，关注“{v.title}”，补充独立依据。"
            case = dict(id=new_id, focus=focus, note=note[:240], field="", reason="", expect="")
            inputs = data["inputs"][:]
            for matrix in changes:
                idx = matrix["index"]
                inputs[idx] = inputs[idx] + [matrix["row"]]
            sample = data | dict(inputs=inputs, cases=data["cases"] + [case])
            if len(spec.dump(sample).encode()) > 1_400_000:
                break
            verdict = discriminates(root, design, v, sample, new_id, current, prior)
            if not verdict:
                continue
            current, kind = verdict
            data = sample
            prior.append((new_id, v))
            sections = [{k: v for k, v in line.items() if k != "row"} for line in changes]
            rows.append(entry | dict(id=new_id, sections=sections, kind=kind))
            left.pop(0)
            break
        if new_id in left:
            reason = "当前样例缺少可直接复用的主记录，或改动后仍无法区分。请单独核实并手填。"
            if not room:
                reason = "本批尝试次数已用完，请单独选取该项重试。"
            if v.field >= 0 and design.plan.fields[v.field].origin.casefold() != kit.main:
                reason = "需另行组织关联表数据，请按建议手填，核实是否会影响原有样例。"
            skipped.append(entry | dict(reason=reason))
    token = spec.digest(["trial-supplement-1", result["token"], sorted(wanted), data, skipped])
    if body["op"] == "trialSupplementFile":
        if body.get("token") != token or not rows:
            raise ValueError("补测方案发生变化或没有可追加的样例，请重新预览")
        raw = mapping_excel.write_workbook(sheet.sheets(schema, data))
        return standards.download(raw, "RegPilot-Supplement-" + token[:10])
    return dict(
        rows=rows,
        skipped=skipped,
        base=len(used),
        token=token,
        free=len(left),
        table=schema["sources"][0]["table"],
        numbers=sorted(wanted),
    )
