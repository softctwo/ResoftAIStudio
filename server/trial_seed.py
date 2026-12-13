"""Build a reviewable source-only workbook. Expectations, approvals and exception decisions stay empty."""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from contextlib import closing
import sqlite3

from . import (
    etl_design,
    local_model,
    meeting_boundary,
    mapping_excel,
    standard_spec as spec,
    standards,
    trial_sheet,
)
from .trial_seed_data import Inputs, Probe, join_key, safe

OPS = {"trialSeed", "trialSeedFile"}
BASE = Probe("正常", "基准样例", "确认业务范围、输出粒度、业务键和各项独立应报值。", kind="base")


def scenarios(kit, target, analysis):
    probes = list(kit.differences(analysis)) + list(kit.exclusions()) + list(kit.associations())
    fields = kit.d.plan.fields
    if target and target not in {f.target for f in fields}:
        raise ValueError("请在待审字段中选择重点")
    # A field filter and an explicit example budget keep the draft practical on wide tables.
    ordered = sorted(fields, key=lambda f: (f.target != target, not f.required))
    for field in ordered:
        probes.extend(kit.field_probes(field))
    return list(dict.fromkeys(probes))


def priorities(items, first, target):
    groups = defaultdict(deque)
    for p in items:
        groups[p.focus].append(p)
    options = list(groups)
    if first and first not in groups:
        raise ValueError("样例方向已变化，请重新查看")
    # Always reserve one crossing of the selection boundary, if possible.
    ranked = sorted(options, key=lambda v: v != first)
    pending = [*(p for p in items if p.filters), next((p for p in items if p.kind == "exclude"), None)]
    if target:
        pending.extend(p for p in items if p.field == target)
    while any(groups.values()):
        for label in ranked:
            if groups[label]:
                pending.append(groups[label].popleft())
    return [BASE, *dict.fromkeys(v for v in pending if v)]


def priority(kit, items):
    counts = dict(Counter(p.focus for p in items))
    if len(counts) < 2:
        return "", "本地规划"
    safe = dict(
        可选场景=counts,
        字段总数=len(kit.d.plan.fields),
        关联表数=len(kit.tables) - 1,
        复合关联=sum(len(join_key(s)) > 1 for s in kit.d.sources[1:]),
        范围列=len(kit.terms),
        必填=sum(bool(f.required) for f in kit.d.plan.fields),
    )
    try:
        suggestion = local_model._generate(
            "选择一类优先独立验证的业务场景。考虑关联、单位、跨期和缺失数据风险。不要生成数据或预期。",
            safe,
            {"first": dict(type="string", enum=list(counts))},
            80,
        )
        if suggestion["first"] in counts:
            return suggestion["first"], local_model.status()["model"] + " · 本地排序"
    except (KeyError, TypeError, ValueError):
        pass
    return "", "本地规划 · 模型未给出有效优先级"


class Batch:
    def __init__(self, kit, schema, impact, analysis):
        self.kit = kit
        self.schema = schema
        self.references = {d["field"]: d["refs"] for d in impact["decisions"]}
        self.links = {x["origin"]["table"].casefold(): x.get("refs", []) for x in impact.get("joins", [])}
        self.filters = [s["line"] for s in meeting_boundary.statements(analysis) if s["fromText"]][:10]
        self.keys = set()
        self.rows = []
        self.lookups = defaultdict(dict)
        self.missing = defaultdict(set)
        self.data = dict(date=kit.day, owner="", basis="", cases=[], inputs=[[] for _ in kit.tables])
        self.notes = Counter()
        self.sizes = 0

    def add(self, probe, db):
        kit = self.kit
        n = len(self.rows) + 1
        ident = trial_sheet.CASES[n - 1]
        main = kit.input(kit.main, n)
        main.update(probe.filters)
        addr = probe.at
        if addr and addr[0] == kit.main:
            if probe.kind != "exclude" and (addr in kit.bound or addr[1] in kit.terms):
                return "受主键、关联键或过滤列约束"
            if main[addr[1]] == probe.value:
                return "与默认输入重复"
            main[addr[1]] = probe.value
        if probe.kind == "cross":
            previous = kit.input(kit.main, 1)
            names = [k for k, _ in join_key(kit.tables[probe.relation])]
            different = next((k for k in names if main[k] != previous[k]), None)
            if not different:
                return "联合键没有可独立变化的分量"
            for k in names:
                if k != different:
                    main[k] = previous[k]
        included = kit.filter.execute(db, main, kit.day)
        if included == (probe.kind in ("exclude", "driftOut")):
            return "条件与计划样例不符"
        identity = tuple(main[k] for t, k in sorted(kit.keys) if t == kit.main)
        if included and identity and identity in self.keys:
            return "主键来源组合不足，避免出现非预期重键"
        links = []
        inputs = [(0, ident, main)]
        join_updates = []
        for i, s in enumerate(kit.d.sources[1:], 1):
            key = s["key"]
            pairs = join_key(s)
            parts = tuple(main[k] for k, _ in pairs)
            previous = self.lookups[key].get(parts)
            if None in parts or probe.kind == "miss" and key == probe.relation:
                if previous:
                    return "关联键固定，不能单独构造未命中"
                links.append("")
                if None not in parts:
                    join_updates.append((key, parts, ""))
                continue
            if parts in self.missing[key]:
                return "该关联键已单独用于未命中样例"
            if previous:
                if addr and addr[0] == key:
                    return "关联键固定，不能独立修改命中行"
                links.append(previous)
                continue
            lookup = kit.input(key, n)
            for a, b in pairs:
                lookup[b] = main[a]
            if addr and addr[0] == key:
                if addr in kit.bound:
                    return "关联键为固定输入"
                if lookup[addr[1]] == probe.value:
                    return "与默认输入重复"
                lookup[addr[1]] = probe.value
            bid = trial_sheet.LOOKUP[len(self.data["inputs"][i])]
            inputs.append((i, bid, lookup))
            links.append(bid)
            join_updates.append((key, parts, bid))
        if probe.kind == "cross" and (not links or any(not v for v in links)):
            return "联合键分量缺失"
        values = []
        for i, label, row in inputs:
            ordered = [row[c.casefold()] for c in kit.d.sources[i]["fields"]]
            if not all(safe(v) for v in ordered):
                return "存在需要手动填写的源值"
            values.append((i, dict(id=label, values=ordered)))
        size = sum(len(spec.dump(row).encode()) for _, row in values)
        if self.sizes + size > 1_180_000:
            return "样例文件过大，请分批核实"
        self.sizes += size
        for i, value in values:
            self.data["inputs"][i].append(value)
        for key, parts, bid in join_updates:
            if bid:
                self.lookups[key][parts] = bid
            else:
                self.missing[key].add(parts)
        if included:
            self.keys.add(identity)
        field = probe.field
        title = probe.title
        refs = self.references.get(field, [])[:]
        if probe.kind == "exclude":
            refs += self.filters
        if probe.anchor:
            refs.append(probe.anchor)
        if probe.relation:
            refs += self.links.get(probe.relation, [])
        refs = sorted(set(refs))
        quotes = "、".join("P" + str(i) for i in refs)
        note = "合成输入 · " + title + "。" + probe.note + (" 复核 " + quotes if quotes else "")
        self.data["cases"].append(
            dict(id=ident, note=note[:240], focus=probe.focus, expect="", field="", reason="")
        )
        changed = [(kit.main, k) for k, _ in probe.filters]
        if probe.at:
            changed.append(probe.at)
        if probe.relation:
            changed.extend((kit.main, k) for k, _ in join_key(kit.tables[probe.relation]))
        self.rows.append(
            dict(
                id=ident,
                title=title,
                focus=probe.focus,
                note=probe.note,
                field=field,
                links=links,
                refs=refs,
                changes=[kit.tables[t]["table"] + "." + kit.meta[t, k][0] for t, k in changed],
            )
        )
        return ""


def plan(design, schema, impact, analysis, body):
    day = etl_design.date_text(body.get("day"))
    count = body.get("limit", 12)
    first = body.get("first", "")
    target = body.get("target", "")
    if (
        type(count) is not int
        or not 2 <= count <= 20
        or not isinstance(first, str)
        or not isinstance(target, str)
    ):
        raise ValueError("请核对重点字段并计划 2 至 20 条样例")
    kit = Inputs(design, schema, day)
    items = scenarios(kit, target, analysis)
    mode = "本地规划"
    if body.get("model") is True and body["op"] == "trialSeed":
        first, mode = priority(kit, items)
    order = priorities(items, first, target)
    pack = Batch(kit, schema, impact, analysis)
    pending = len(order)
    with closing(sqlite3.connect(":memory:")) as db:
        for p in order:
            if len(pack.rows) >= count or len(order) - pending >= max(80, count * 8):
                break
            pending -= 1
            skipped = pack.add(p, db)
            if skipped:
                pack.notes[skipped] += 1
    if not pack.rows or pack.rows[0]["focus"] != "正常":
        raise ValueError("无法生成基准样例，请根据业务资料填写空白模板")
    warnings = kit.warnings[:]
    warnings.extend(k + f"（{n} 项）" for k, n in pack.notes.items())
    if kit.terms and not any(p["focus"] in ("跨期", "例外") for p in pack.rows):
        warnings.append("未形成筛选反例，请手工核实并补充排除样例。")
    if target and not any(row["field"] == target for row in pack.rows):
        warnings.append("重点字段尚未形成独立变体，请检查主键依赖、常量或来源约束，必要时手工补例。")
    if pending:
        warnings.append(f"另有 {pending} 个候选场景未尝试。可调整上限或优先字段。")
    picks = Counter(p["focus"] for p in pack.rows)
    counts = Counter(p.focus for p in items)
    data = pack.data
    args = dict(day=day, limit=count, target=target, first=first)
    token = spec.digest(["source-scenarios-1", schema["stamp"], impact["proof"], args, data])
    if body["op"] == "trialSeedFile":
        if token != body.get("token"):
            raise ValueError("本次访谈或造数方案已变化，请重新预览")
        sheets = trial_sheet.sheets(schema, data)
        return standards.download(mapping_excel.write_workbook(sheets), "RegPilot-Trial-Inputs-" + token[:10])
    return dict(
        options=args,
        mode=mode,
        token=token,
        rows=pack.rows,
        inputs=data["inputs"],
        sources=schema["sources"],
        amount=sum(
            len(src["fields"]) * len(rows)
            for src, rows in zip(schema["sources"], data["inputs"], strict=True)
        ),
        targets=[dict(name=f[0], label=f[1]) for f in schema["target"]["fields"]],
        choices=[dict(focus=key, possible=n, selected=picks[key]) for key, n in counts.items()],
        warnings=warnings,
    )
