"""Reproduce discrepancies with one protected input set and one or two real sandbox ETL plans."""

from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import Decimal, localcontext
import json
from pathlib import Path
import tempfile
import threading

from . import compose_replay, batch_queries, batches, delta_fields, delta_mapping as lineage, delta_scan
from . import etl_runtime, extracts, materials, mapping_excel, meta_lineage, reconciliation as rec
from . import standard_spec as spec, wire_engine
from .reconciliation import required
from .workbench import checked

OPS = {"replayPlan", "replayCheck", "replayApply", "replayDetach", "replayTemplate", "replayParts"}
LIMIT = 1200
_active = ContextVar("delta_replay", default=None)
_slots = threading.BoundedSemaphore(2)


@contextmanager
def session(person):
    token = _active.set(dict(person=person, prior=None))
    try:
        yield
    finally:
        _active.reset(token)


def remember(proof):
    # Only a digest-checked revision can populate this slot. Never take saved results from the request.
    if _active.get() is not None:
        _active.get()["prior"] = proof.get("replayTrace")
        _active.get()["trial"] = proof.get("trialTrace")


def require_trial(project, scope, ref):
    access = _active.get() or {}
    prior = access.get("trial")
    if prior and prior["scope"] == scope and prior["config"] == ref:
        return
    if access.get("person"):
        access["person"].require(project, "batch")


@dataclass
class Plan:
    scene: str
    editions: list
    design: list
    sources: list
    keys: list
    targets: list
    rules: list
    eligible: dict
    by_key: dict
    skipped: int
    currency: bool
    amount: bool
    route_keys: list


def sources(book, design, scene):
    if design.composition:
        yield from design.sources
        return
    systems = lineage.source_systems(book, scene)
    for s in design.sources:
        names = systems.get(s["key"], set())
        if len(names) > 1:
            raise ValueError("同名物理表存在多个来源系统，请先核对取数场景")
        yield dict(s, system=next(iter(names), ""))


def compile_plan(db, project, facts, trace, dual):
    if not trace:
        raise ValueError("请先反查并确认 Mapping 取数依据")
    run = facts["run"]
    if run["grain"] != "明细" or run.get("matrix"):
        raise ValueError("回放按明细业务键核实，汇总与表样需先下钻到明细")
    ref = trace["config"]
    scene = ref["scene"]
    versions = [ref["version"]]
    if dual:
        if ref["against"] <= versions[0]:
            raise ValueError("本次取数依据没有第二个已核对版本")
        versions.append(ref["against"])
    fields = [i for i in trace["items"] if i["column"]["count"] and i["column"]["kind"] in ("金额", "字段")]
    if not fields:
        raise ValueError("请先关联有数值差异的金额列或异常属性列")
    p = lineage.Project(db, project, facts)
    qualified = any(scene in p.book(v).combinations for v in versions)
    group = {}
    route_keys = []
    editions = []
    plans = []
    keys = []
    targets = []
    for n, version in enumerate(versions):
        book = p.book(version)
        digest = trace["againstDigest"] if n else trace["digest"]
        if book.digest != digest:
            raise ValueError("回放工作簿与取数快照不一致，请重新核实")
        meta_lineage.attach(db, project, book)
        design = book.scene(scene).require()
        data = design.plan.fields
        target = book.scenes[scene][1][1]
        if n and target != editions[0]["tableId"]:
            raise ValueError("两版场景的目标表标识已改变，请先核对版本")
        ordered = [f.target for f in data if f.key]
        if len(ordered) != len(run["fields"]) or n and set(ordered) != set(keys):
            raise ValueError("取数主键与比对业务键的数量或两版主键定义不一致")
        if not n:
            keys = ordered
            targets = [f.target for f in data]
        else:
            current_names = {f.target for f in data}
            targets = [t for t in targets if t in current_names]
        route_keys.append({})
        for source in sources(book, design, scene):
            key = source["key"]
            if qualified:
                if not source["system"]:
                    raise ValueError("组合回放需逐路声明来源系统，请先核实同名表")
                source = dict(source, physical=source.get("physical", source["table"]))
                actual = compose_replay.origin(source)
                source = {k: source[k] for k in ("system", "table", "role", "fields", "physical")} | dict(
                    key=actual, aliases=[]
                )
            route_keys[-1][key] = source["key"]
            prior = group.setdefault(source["key"], dict(source, fields=[], versions=[]))
            if qualified:
                prior["aliases"].append(source["table"])
            if prior["system"].casefold() != source["system"].casefold():
                raise ValueError(f"{source['table']} 的来源系统已改变，不能当作同一份底稿")
            prior["versions"].append(version)
            for field in source["fields"]:
                if field.casefold() not in {v.casefold() for v in prior["fields"]}:
                    prior["fields"].append(field)
        columns = []
        for chosen in fields:
            fid = chosen["mapping"]["id"]
            definition = lineage.definition(book, scene, fid)
            if not definition:
                raise ValueError(f"V{version} 未定位到唯一的对应字段，请先核对取数版本")
            r = definition[0]
            idx = next((i for i, f in enumerate(data) if f.target == r["field"]), None)
            if idx is None:
                raise ValueError("取数目标未进入该版执行计划")
            columns.append(
                dict(
                    id=fid,
                    index=idx,
                    target=r["field"],
                    source=r["source"],
                    system=r["system"],
                    rule=r["rule"],
                    row=r["row"],
                    **compose_replay.details(design, data[idx]),
                )
            )
        editions.append(
            dict(
                version=version,
                tableId=target,
                table=design.info["target"],
                digest=digest,
                where=design.where,
                sqlStamp=spec.digest(design.sql),
                keys=ordered,
                columns=columns,
            )
        )
        plans.append(design)
    if len(group) > 33:
        raise ValueError("一次回放最多 33 张源表，请先缩小核对范围")
    menu = delta_fields.menu(db, project, facts)
    attrs = {c["left"]: c for c in menu["choices"]}
    rules = []
    for f in fields:
        c = f["column"]
        if c["kind"] == "金额":
            rules.append(
                dict(
                    left=c["left"], right=c["right"], kind="money", label="金额 · 元", required=True, index=-1
                )
            )
        else:
            if c["left"] not in attrs:
                raise ValueError(c["left"] + " 无成对取值可供回放")
            rules.append(attrs[c["left"]])
    eligible = {}
    by_key = {}
    currency = False
    for item in facts["items"]:
        if not delta_fields.applicable(item):
            continue
        names = set(delta_fields.investigate(item))
        positions = [
            j
            for j, rule in enumerate(rules)
            if (
                rule["kind"] == "money"
                and not item.get("amountBlocked")
                and (item["delta"] not in ("0", None, "") or rule["left"] in item.get("qualityFields", []))
            )
            or (rule["kind"] != "money" and rule["left"] in names)
        ]
        if positions:
            eligible[item["ref"]] = positions
            by_key[item["ref"]] = item
            currency |= bool(item["currency"])
    if not eligible:
        raise ValueError("没有可按业务键一一核实的明细差异")
    if sum(map(len, eligible.values())) > LIMIT:
        raise ValueError(f"回放超过 {LIMIT} 处差异，请按键或字段缩小范围")
    return Plan(
        scene,
        editions,
        plans,
        list(group.values()),
        keys,
        targets,
        rules,
        eligible,
        by_key,
        len(facts["items"]) - len(eligible),
        currency,
        any(r["kind"] == "money" for r in rules),
        route_keys,
    )


def guide(plan, trace, reason=""):
    return dict(
        sources=plan.sources,
        keys=plan.keys,
        targets=plan.targets,
        rules=plan.rules,
        editions=plan.editions,
        currency=plan.currency,
        money=plan.amount,
        pairs=len(plan.eligible),
        cells=sum(map(len, plan.eligible.values())),
        skipped=plan.skipped,
        canCompare=trace["config"]["version"] < trace["config"]["against"] and not reason,
        reason=reason,
        units=list(rec.UNITS),
    )


def recent_sources(db, project, facts, plan):
    """Offer only eligible same-date bindings. Never choose a historical snapshot automatically."""
    result = []
    wanted = {v["version"] for v in plan.editions}
    for r in db.execute(
        """SELECT id,created,actor,config FROM extract_runs WHERE project=?
         AND state='ready' AND json_extract(config,'$.scene')=? AND json_extract(config,'$.date')=?
         ORDER BY created DESC,rowid DESC LIMIT 50""",
        (project, plan.scene, facts["run"]["date"]),
    ):
        c = json.loads(r["config"])
        if c["version"] not in wanted or c["demo"] != facts["run"]["demo"]:
            continue
        routes = plan.route_keys[next(i for i, e in enumerate(plan.editions) if e["version"] == c["version"])]
        if any(b["key"] not in routes for b in c["bindings"]):
            continue
        paired = [dict(b, key=routes[b["key"]]) for b in c["bindings"]]
        if {b["key"] for b in paired} != {s["key"] for s in plan.sources}:
            continue
        result.append(
            dict(
                id=r["id"],
                version=c["version"],
                created=r["created"],
                actor=r["actor"],
                bindings=paired,
            )
        )
        if len(result) >= 8:
            break
    return result


def validate_options(db, project, facts, ref, plan, raw):
    if (
        not isinstance(raw, dict)
        or raw.get("mapping") != ref["stamp"]
        or raw.get("date") != facts["run"]["date"]
    ):
        raise ValueError("请核对原调查、Mapping 版本与报告日")
    keys = raw.get("keys")
    if (
        not isinstance(keys, list)
        or not all(isinstance(v, str) for v in keys)
        or len(keys) != len(plan.keys)
        or set(keys) != set(plan.keys)
    ):
        raise ValueError("请按原业务键顺序一一对应全部目标主键")
    mapped = {
        v["column"]["left"]: v["mapping"]["field"] for v in ref["items"] if v["column"]["kind"] == "业务键"
    }
    if any(
        c["left"] in mapped and mapped[c["left"]] != keys[i] for i, c in enumerate(facts["run"]["fields"])
    ):
        raise ValueError("回放业务键与取数反查中已核实的对应关系不一致")
    currency = checked(raw.get("currency", ""), 128)
    if plan.currency and currency not in plan.targets or not plan.currency and currency:
        raise ValueError("币种范围不匹配，请核对原批次和两版目标列")
    unit = checked(raw.get("unit", ""), 8)
    if plan.amount and unit not in rec.UNITS or not plan.amount and unit:
        raise ValueError("请核实两版加工输出的金额单位")
    for ed in plan.editions:
        for rule, col in zip(plan.rules, ed["columns"], strict=True):
            if rule["kind"] == "money" and any(t["dest"] != unit for t in col.get("terms", [])):
                raise ValueError("回放金额单位与字段组成声明不一致，计数字段请按属性比对")
    basis = required(raw.get("basis"), 300, "填写本次回放的源系统、时点及快照凭据")
    if len(basis) < 5 or not basis.isprintable():
        raise ValueError("请用单行文字记录来源，至少五个字")
    orientation = raw.get("linkedSide", "")
    if (
        orientation not in ("", "本次", "基准")
        or orientation
        and (len(plan.editions) != 2 or not plan.amount)
    ):
        raise ValueError("请核对关联版对应报送侧，仅支持两版金额回放")
    bindings = extracts.bind(db, project, plan, raw.get("bindings"))
    docs = {}
    pick = {}
    for b, s in zip(bindings, plan.sources, strict=True):
        if s.get("physical"):
            b.update(system=s["system"], physical=s["physical"], aliases=s["aliases"], versions=s["versions"])
        source = b["source"]
        doc = materials.get(db, project, source["id"])
        if doc["sha"] in {d["sha"] for d in facts["run"]["docs"].values()}:
            raise ValueError("原报文或其副本不能代替源系统快照")
        if not facts["run"]["demo"] and materials.is_exercise(db, project, doc["sha"]):
            raise ValueError("现场核查不可引用演练快照")
        if set(doc["warnings"]) - {mapping_excel._WARNING_VALUES}:
            raise ValueError("请使用纯值文件作为回放底稿")
        materials.require_current(db, project, source, raw["date"])
        pointer = (doc["sha"], source["sheet"])
        if pointer in pick:
            raise ValueError("请为不同源表分别提供材料或工作表")
        pick[pointer] = b["key"]
        docs[b["key"]] = doc
    return dict(
        mapping=ref["stamp"],
        date=raw["date"],
        dual=len(plan.editions) > 1,
        keys=keys,
        unit=unit,
        currency=currency,
        basis=basis,
        bindings=bindings,
        **(dict(linkedSide=orientation) if orientation else {}),
    ), docs


def verify_docs(service, project, docs):
    for doc in docs.values():
        materials.verify(service, project, doc)


def observe(plan, design, ed, cfg, staging, db, line_field, summary, bindings):
    """Read only the original business keys. Keep raw source values and line coordinates."""
    snapshots = {}
    stats = Counter()
    keys = cfg["keys"]
    positions = [keys.index(k) for k in summary["keys"]]
    indexes = {s["key"]: i for i, s in enumerate(design.sources)}
    ccy = summary["headers"].index(cfg["currency"]) if plan.currency else -1
    note = Counter()
    for ref, wanted in plan.eligible.items():
        r = plan.by_key[ref]
        key = etl_runtime.dump([r["key"][i] for i in positions])
        rows = db.execute(
            "SELECT n,line,refs,payload,applied FROM records WHERE business_key=? LIMIT 2", (key,)
        ).fetchall()
        size = len(rows)
        if size != 1:
            reason = (
                "同键多条"
                if size
                else "源关联校验阻断"
                if summary["issues"] and not summary["rows"] and summary["excluded"] == 0
                else "未命中"
            )
            snapshots[ref] = dict(error=reason)
            stats[reason] += 1
            continue
        n, main, refs, payload, applied = rows[0]
        values = json.loads(payload)
        lines = json.loads(refs)
        if plan.currency and values[ccy] != r["currency"]:
            stats["币种不符"] += 1
            snapshots[ref] = dict(error="币种不符", line=main)
            continue
        cache = {}

        def source_point(table, field):
            index = indexes[table.casefold()]
            s = design.sources[index]
            at = lines[index]
            where = dict(table=s["table"], field=field, line=at)
            if at is None:
                return where | dict(absent=True)
            if index not in cache:
                # Table and column names come from the locally compiled, validated design.
                tab = s["table"].replace('"', '""')
                payload = staging.execute(f'SELECT * FROM "{tab}" WHERE "{line_field}"=?', (at,)).fetchone()
                cache[index] = {k.casefold(): v for k, v in zip(s["fields"], payload[1:], strict=True)}
            value = cache[index][field.casefold()]
            if value and len(value) > 2048:
                raise ValueError("回放所引源值超过 2048 字，请按长文另行核对")
            return where | dict(raw=value)

        issues = [
            dict(field=a, reason=b)
            for a, b in db.execute("SELECT field,reason FROM issues WHERE n=? ORDER BY rowid LIMIT 12", (n,))
        ]
        targets = {ed["columns"][j]["target"] for j in wanted if ed["columns"][j].get("terms")}
        parts = compose_replay.observe(db, design, bindings, refs, payload, targets)
        cells = {}
        for j in wanted:
            index = ed["columns"][j]["index"]
            f = design.plan.fields[index]
            out = values[index]
            if out and len(str(out)) > 2048:
                raise ValueError("回放结果超过 2048 字，请按长文另行核对")
            observed = []
            for table, col in [(f.origin, f.source), (f.related, f.fallback)]:
                if table and col:
                    observed.append(source_point(table, col))
            substitution = next(
                (
                    label
                    for value, label in (
                        ("empty", "空值替代"),
                        ("unknown", "码表默认"),
                        ("unmatched", "关联未命中替代"),
                    )
                    if f",{index}:{value}," in (applied or "")
                ),
                "",
            )
            if substitution:
                note[substitution] += 1
            cells[str(j)] = dict(raw=out, sources=observed, substitution=substitution)
            if f.target in parts:
                cells[str(j)]["parts"] = parts[f.target]
        snapshots[ref] = dict(line=main, issues=issues, cells=cells)
        stats["待核" if issues else "唯一命中"] += 1
    return dict(
        rows=snapshots,
        stats=dict(stats),
        substitutions=dict(note),
        projected=summary["rows"],
        excluded=summary["excluded"],
        issues=summary["issues"],
        issueTypes=[
            dict(field=i["field"], reason=i["reason"], count=i["count"]) for i in summary["groups"][:8]
        ],
        inputs=[dict(table=s["table"], rows=s["rows"]) for s in summary["sources"]],
    )


def check_workbooks(service, project, plan, cfg, docs):
    """Numbered sheets in the source request must still refer to their original physical tables."""
    from . import delta_replay_files as forms

    seen = {}
    for i, binding in enumerate(cfg["bindings"], 1):
        doc = docs[binding["key"]]
        if doc["format"] != "xlsx" or forms.NOTES not in {s["name"] for s in doc["sheets"]}:
            continue
        if doc["sha"] not in seen:
            with materials.table(service, project, doc, dict(sheet=forms.NOTES, header=1)) as (headers, rows):
                notes = [r for _, r in rows]
            if (
                headers != ["项目", "核实要求"]
                or any(len(row) != 2 for row in notes)
                or len(dict(notes)) != len(notes)
            ):
                raise ValueError("请保留回放模板中的原始取数说明")
            info = dict(notes)
            if (
                info.get("取数关联") != cfg["mapping"]
                or info.get("报告日") != cfg["date"]
                or info.get("版本") != forms.versions(plan)
            ):
                raise ValueError("源表模板与本次取数依据、版本或报告日不一致")
            seen[doc["sha"]] = info
        expected = f"源表{i:02d}"
        if binding["source"]["sheet"] != expected or seen[doc["sha"]].get(expected) != forms.description(
            plan.sources[i - 1]
        ):
            raise ValueError("回放模板的源表与原始顺序不符，请核实取数说明及页签")


def execute(service, project, plan, cfg, docs, *, audit=None):
    if not _slots.acquire(blocking=False):
        raise ValueError("另有两组源数据回放正在处理，请稍后重试")
    try:
        check_workbooks(service, project, plan, cfg, docs)
        results = []
        saved = {b["key"]: b for b in cfg["bindings"]}

        def read(b):
            return materials.table(service, project, docs[b["key"]], b["source"])

        for design, ed, route_keys in zip(plan.design, plan.editions, plan.route_keys, strict=True):
            if audit and ed["version"] != audit["version"]:
                continue
            bindings = []
            for s in design.sources:
                b = saved[route_keys[s["key"]]]
                names = {k.casefold(): v for k, v in b["columns"].items()}
                bindings.append(dict(b, columns={field: names[field.casefold()] for field in s["fields"]}))
            with tempfile.TemporaryDirectory(dir=service.root, prefix=".replay-") as folder:

                def collect(staging, proof, line, summary):
                    if audit:
                        results.append(
                            compose_replay.capture(proof, design, bindings, cfg, plan.scene, ed, audit)
                        )
                        return
                    results.append(observe(plan, design, ed, cfg, staging, proof, line, summary, bindings))

                etl_runtime.run(
                    read,
                    design,
                    bindings,
                    Path(folder) / "proof.db",
                    Path(folder) / "result.csv",
                    lambda *_: None,
                    observe=collect,
                )
        verify_docs(service, project, docs)
        return results[0] if audit else results
    finally:
        _slots.release()


def original(item, rule, pair):
    if rule["kind"] == "money":
        return [
            dict(raw=item[k], value=wire_engine.normal(str(item[k]), "money"), invalid=False)
            for k in ("lv", "rv")
        ]
    return [delta_fields.normalize(row[rule["index"]], rule) for line, row in pair]


def match(value, observed, kind, tolerance):
    if value is None or observed["invalid"]:
        return False
    if kind == "money":
        return observed["value"] is not None and abs(Decimal(value) - Decimal(observed["value"])) <= Decimal(
            tolerance
        )
    return value == observed["value"]


def cell(r, index, rule, values, unit, tolerance):
    if "error" in r:
        return dict(error=r["error"], line=r.get("line"), state="待核")
    c = r["cells"][str(index)]
    v = "" if c["raw"] is None else str(c["raw"])
    normalized = wire_engine.normal(v, rule["kind"], unit)
    point = dict(c, line=r["line"], value=normalized)
    if r["issues"]:
        return point | dict(
            error="；".join(x["field"] + " · " + x["reason"] for x in r["issues"]), state="待核"
        )
    if normalized is None or wire_engine.problems(v, rule):
        return point | dict(error="回放输出不符合原比较规则", state="待核")
    left, right = [match(normalized, o, rule["kind"], tolerance) for o in values]
    state = "两侧均符" if left and right else "同本次" if left else "同基准" if right else "均不符"
    return point | dict(state=state)


def explain(points):
    if any(c["state"] == "待核" for c in points):
        return "待核"
    if len(points) == 1:
        return points[0]["state"]
    a, b = points
    if a["value"] == b["value"]:
        return "两版无变化"
    if (a["state"], b["state"]) == ("同本次", "同基准"):
        return "关联版本吻合本次"
    if (a["state"], b["state"]) == ("同基准", "同本次"):
        return "关联版本吻合基准"
    return "未完全重现"


def report(service, project, facts, trace, plan, cfg, results):
    path = batches.result(service, project, facts["run"]["id"])
    counts = Counter()
    rows = []
    tolerance = facts["run"]["tolerance"]
    with batch_queries.reader(path) as db, localcontext() as ctx:
        ctx.prec = 80
        for ref, indexes in plan.eligible.items():
            item = plan.by_key[ref]
            pair = delta_fields.paired(db, item)
            for j in indexes:
                rule = plan.rules[j]
                values = original(item, rule, pair)
                points = [cell(v["rows"][ref], j, rule, values, cfg["unit"], tolerance) for v in results]
                state = explain(points)
                counts[state] += 1
                rows.append(
                    dict(
                        ref=ref,
                        key=item["key"],
                        currency=item["currency"],
                        field=rule["left"],
                        kind=rule["kind"],
                        rule=rule["label"],
                        index=j,
                        original=values,
                        values=points,
                        state=state,
                        **(
                            compose_replay.residual(points, values, cfg.get("linkedSide"), tolerance)
                            if rule["kind"] == "money"
                            else {}
                        ),
                        **compose_replay.movement(points, [e["columns"][j] for e in plan.editions]),
                    )
                )
        reconciliations = compose_replay.summarize(rows)
    stages = [
        e | {k: v for k, v in r.items() if k != "rows"} for e, r in zip(plan.editions, results, strict=True)
    ]
    data = dict(
        config=cfg,
        editions=stages,
        results=rows,
        counts=dict(counts),
        skipped=plan.skipped,
        keys=len(plan.eligible),
        tolerance=tolerance,
        ready=len(rows) - counts["待核"],
        scope=facts["stamp"],
        linked=trace["stamp"],
        **reconciliations,
    )
    if len(spec.dump(data).encode()) > 5_000_000:
        raise ValueError("回放凭据超过 5 MB，请拆分业务键或核查列")
    return data | dict(stamp=spec.digest(data))


def replay(service, db, project, facts, trace, raw):
    if not isinstance(raw, dict) or type(raw.get("dual")) is not bool:
        raise ValueError("请指定回放版本范围")
    plan = compile_plan(db, project, facts, trace, raw["dual"])
    cfg, docs = validate_options(db, project, facts, trace, plan, raw)
    session_data = _active.get() or {}
    previous = session_data.get("prior")
    if previous and previous["scope"] == facts["stamp"] and previous["config"] == cfg:
        verify_docs(service, project, docs)
        return previous
    if session_data.get("person"):
        session_data["person"].require(project, "batch")
    key = spec.digest(["replay-v1", project, facts["stamp"], cfg, plan.editions])
    outputs = delta_scan.get(
        service,
        key,
        lambda: execute(service, project, plan, cfg, docs),
        lambda: verify_docs(service, project, docs),
    )
    return report(service, project, facts, trace, plan, cfg, outputs)


def validate(service, db, project, facts, trace, raw):
    if not trace:
        raise ValueError("回放需要原始 Mapping 关联依据")
    data = replay(service, db, project, facts, trace, raw)
    if data["stamp"] != raw.get("stamp") or not data["ready"]:
        raise ValueError("回放条件或结果已变化，请重新执行并核对")
    return data, data["config"] | dict(stamp=data["stamp"])


def enrich(proof, data):
    totals = data["counts"]
    if data["skipped"] or totals.get("待核"):
        proof["alerts"].append("回放有未覆盖或待核事项，不可用已定位的记录推断其他业务键。")
    if any(e["issues"] for e in data["editions"]):
        proof["alerts"].append("源快照执行有异常，本次只保留可核实的回放线索，不作为整批通过依据。")
    if totals.get("关联版本吻合本次") or totals.get("关联版本吻合基准"):
        text = "相同源快照的两个取数版本分别复现了两侧部分取值，请核实实际作业与版本生效日期"
        tip = next((v for v in proof["suggestions"] if v["name"] == "日期或版本差异"), None)
        if tip:
            tip["reasons"].append(text)
        else:
            proof["suggestions"].append(dict(name="日期或版本差异", reasons=[text]))
    for v in data.get("reconciliation", []):
        if v["unresolved"]:
            proof["alerts"].append(
                f"{v['currency'] or '未分币种'} 按指定版本关系核实，{v['current']} 笔本次、{v['baseline']} 笔基准与回放不符。应查原作业、调前底稿和手工台账，不能据此推定调整原因。"
            )
    proof["replayTrace"] = data


def handle(service, db, project, facts, body, proof):
    op = body["op"]
    if op == "replayDetach":
        return proof
    trace = proof.get("mapTrace")
    if op in ("replayPlan", "replayTemplate"):
        dual = body.get("dual") is True
        reason = ""
        try:
            plan = compile_plan(db, project, facts, trace, dual)
        except ValueError as exc:
            if not dual or op == "replayTemplate":
                raise
            plan = compile_plan(db, project, facts, trace, False)
            reason = str(exc)
        if op == "replayTemplate":
            from .delta_replay_files import template

            return template(plan, trace, facts)
        return guide(plan, trace, reason) | dict(recent=recent_sources(db, project, facts, plan))
    data = replay(service, db, project, facts, trace, body.get("config"))
    token = spec.digest([data["stamp"], proof["digest"]])
    if op == "replayCheck":
        return data | dict(token=token)
    if body.get("confirmed") is not True or token != body.get("token"):
        raise ValueError("请先核实源表快照、币种、时点与版本回放结果")
    if not data["ready"]:
        raise ValueError("尚无可核实的取数结果，请先核对实际业务键与源表")
    if op == "replayParts":
        return compose_replay.export(service, db, project, facts, trace, body, data)
    from . import delta_review

    form = proof["form"] | dict(replayRef=data["config"] | dict(stamp=data["stamp"]))
    return delta_review.inspect(service, db, project, facts, form, prior_alert=proof["high"])
