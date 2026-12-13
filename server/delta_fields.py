"""Trace a discrepancy through two separate processing histories against an independent expected value.

All records use the original business key, reporting date and comparison rule. Only physically
paired rows qualify. Monetary amounts remain under the separate unit-aware reconciliation.
"""

from __future__ import annotations

from collections import Counter
from decimal import localcontext
import json

from . import batch_queries, batches, delta_lookup, delta_scan, mapping_excel, materials
from . import standard_spec as spec, wire_engine, wire_plan
from .reconciliation import required
from .workbench import checked

OPS = {"fieldMenu", "fieldSheet", "fieldBundle", "fieldScan", "fieldApply", "fieldDetach"}
ROLES = {
    "base": ("独立应报", "独立复算"),
    "source": ("源系统", "源账或明细"),
    "built": ("加工产出", "加工依据"),
    "before": ("历史调前", "调整记录"),
    "ledger": ("手工台账", "手工台账"),
}
MAX_FIELDS = 12
MAX_CELLS = 1200
EMPTY = "【空串】"
BLOCK = {"币种不符", "币种缺失", "主键重复", "主键缺失", "分组缺失", "已移除"}
ORDER = ["本次偏离", "基准偏离", "两侧偏离", "无法核实"]


def applicable(r):
    if r["lc"] != 1 or r["rc"] != 1 or not all(k.strip() for k in r["key"]):
        return False
    if {r["reason"], *r["tags"]} & BLOCK or " / " in r["currency"]:
        return False
    return True


def investigate(item):
    fields = [v["field"] for v in item["changes"]]
    return list(dict.fromkeys(fields + item.get("qualityFields", []))) if "quality" in item else fields


def menu(db, project, facts):
    run = facts["run"]
    if run["grain"] != "明细" or not run["fields"]:
        raise ValueError("请选择按业务键比对的报文明细或普通明细")
    cfg = json.loads(batches._run(db, project, run["id"], True)["config"])
    columns = {}
    if run.get("wire"):
        for _, r, i in wire_engine.spec(cfg):
            if i >= 0:
                columns[r["left"]] = dict(
                    left=r["left"],
                    right=r["right"],
                    index=i,
                    kind=r["kind"],
                    label=wire_plan.KINDS[r["kind"]],
                    required=r["required"],
                )
    else:
        for i, r in enumerate(cfg["fields"]):
            columns[r["left"]] = dict(
                left=r["left"], right=r["right"], index=i, kind="trim", label="去首尾空白", required=False
            )
    counts = Counter()
    skipped = 0
    currencies = set()
    for item in facts["items"]:
        if not applicable(item):
            skipped += 1
            continue
        different = [v for v in investigate(item) if v in columns]
        counts.update(different)
        if item["currency"]:
            currencies.update(different)
    choices = [columns[k] | dict(count=v, currency=k in currencies) for k, v in counts.most_common()]
    roles = [
        dict(id=k, name=v[0], kind=v[1])
        for k, v in ROLES.items()
        if k != "before" or run["scheme"] == "历史报送"
    ]
    return dict(
        choices=choices, roles=roles, skipped=skipped, limit=MAX_FIELDS, maxCells=MAX_CELLS, empty=EMPTY
    )


def selection(db, project, facts, fields):
    guide = menu(db, project, facts)
    available = {c["left"]: c for c in guide["choices"]}
    if (
        not isinstance(fields, list)
        or not 1 <= len(fields) <= MAX_FIELDS
        or any(not isinstance(k, str) or k not in available for k in fields)
        or len(set(fields)) != len(fields)
    ):
        raise ValueError(f"请选择 1 至 {MAX_FIELDS} 个有成对差异或质量命中的非金额字段")
    if sum(available[k]["count"] for k in fields) > MAX_CELLS:
        raise ValueError(f"本次超过 {MAX_CELLS} 个待查单元格，请拆分字段或调查项")
    mapped = {}
    for r in facts["items"]:
        if applicable(r):
            names = set(investigate(r))
            want = [k for k in fields if k in names]
            if want:
                mapped[r["ref"]] = want
    return guide, {k: available[k] for k in fields}, mapped


def options(db, project, facts, raw):
    if not isinstance(raw, dict) or raw.get("asof") != facts["run"]["date"]:
        raise ValueError("请先核对底稿和报送批次的报告日")
    guide, chosen, mapped = selection(db, project, facts, raw.get("fields"))
    inputs = raw.get("inputs")
    roles = {x["id"] for x in guide["roles"]}
    if not isinstance(inputs, dict) or "base" not in inputs or set(inputs) - roles:
        raise ValueError("请提供独立应报依据，历史调前仅适用于历史报送")
    run = facts["run"]
    currency = any(r["currency"] for r in facts["items"] if r["ref"] in mapped)
    normalized = {}
    used = set()
    layouts = {}
    docs = {}
    for stage in ROLES:
        if stage not in inputs:
            continue
        src = inputs[stage]
        if not isinstance(src, dict) or not isinstance(src.get("source"), dict):
            raise ValueError("请为每个核对环节选择项目底稿")
        doc = materials.get(db, project, src["source"].get("id"))
        if doc["sha"] in {d["sha"] for d in run["docs"].values()}:
            raise ValueError("原比对文件及其副本不能作为字段核查底稿")
        if not run["demo"] and materials.is_exercise(db, project, doc["sha"]):
            raise ValueError("现场调查不可引用演练底稿")
        if set(doc["warnings"]) - {mapping_excel._WARNING_VALUES}:
            raise ValueError("底稿含公式或外部链接，请核对并转为纯值")
        pick = materials.select(doc, src["source"])
        materials.require_current(db, project, pick, run["date"])
        basis = required(src.get("basis", ""), 200, "请记录每份底稿的来源、版本和对应口径")
        if len(basis) < 4 or "\n" in basis or "\r" in basis:
            raise ValueError("底稿依据请使用至少四个字的单行文字")
        keys = src.get("keys")
        if not isinstance(keys, list) or len(keys) != len(run["fields"]):
            raise ValueError("业务键数量与原批次不一致")
        keys = [required(k, 128, "请逐项对齐业务键") for k in keys]
        day = required(src.get("day"), 128, "请指定底稿报告日列")
        ccy = checked(src.get("currency", ""), 128)
        if currency != bool(ccy):
            raise ValueError("底稿与原调查的币种范围不一致，请核对币种列")
        values = src.get("columns")
        if not isinstance(values, list) or len(values) != len(chosen):
            raise ValueError("请按原字段顺序选择每个核查列")
        values = [required(k, 128, "请对齐核查列") for k in values]
        if (
            len(set(keys)) != len(keys)
            or day == ccy
            or set([*keys, day, ccy]).intersection(values)
            or len(set(values)) != len(values)
        ):
            raise ValueError("字段列不得与其他字段、日期、币种或业务键重复")
        # A second header over the same bytes must not disguise an already selected physical column.
        table = (doc["sha"], pick["sheet"])
        layout = (pick["header"], pick["delimiter"])
        if layouts.setdefault(table, layout) != layout:
            raise ValueError("同一底稿的表头和分隔符须一致，禁止重复解释同一列")
        for name in values:
            pointer = (*table, name)
            if pointer in used:
                raise ValueError("同一材料中的同一列不能同时充当多个环节的证据")
            used.add(pointer)
        docs[stage] = doc
        normalized[stage] = dict(source=pick, basis=basis, keys=keys, day=day, currency=ccy, columns=values)
    return dict(asof=run["date"], fields=list(chosen), inputs=normalized), chosen, mapped, docs


def read_input(service, project, facts, doc, config, stage, selection, mapped):
    """Read one worksheet once, retaining only the exact keys under investigation."""
    run = facts["run"]
    items = {tuple(r["key"]): r for r in facts["items"] if r["ref"] in mapped}
    stats = Counter(read=0, outside=0, blank=0, otherDay=0, otherCurrency=0, valid=0)
    records = {r["ref"]: dict(count=0, lines=[], values={}, filtered=0, mismatch=0) for r in items.values()}
    with materials.table(service, project, doc, config["source"]) as (header, rows):
        pos = {h: i for i, h in enumerate(header)}
        columns = [*config["keys"], config["day"], *config["columns"]]
        if config["currency"]:
            columns.append(config["currency"])
        if len(pos) != len(header) or not all(k in pos for k in columns):
            raise ValueError(ROLES[stage][0] + " · 列名不唯一或对应列不存在，请重新核对表头")
        from . import delta_field_files as files

        template = files.CHECK in pos
        if template:
            titles = files.header(facts, selection, bool(config["currency"]))
            if (
                header != titles
                or config["source"]["sheet"] != ROLES[stage][0]
                or config["keys"] != header[: len(config["keys"])]
                or config["day"] != "报告日"
                or config["currency"] not in ("", "币种")
                or config["columns"] != header[-2 - len(selection) : -2]
            ):
                raise ValueError("回填表的核查环节或字段顺序与选项不符")
        keypos = [pos[k] for k in config["keys"]]
        day = pos[config["day"]]
        currency = pos.get(config["currency"])
        target = {s: pos[v] for s, v in zip(selection, config["columns"], strict=True)}
        wire = run.get("wire")
        for line, row in rows:
            stats["read"] += 1
            key = tuple(row[i] if wire else row[i].strip() for i in keypos)
            if template and key not in items:
                raise ValueError(f"第 {line} 行不在原项范围内，请使用原回填表")
            if any(not k.strip() for k in key):
                stats["blank"] += 1
                continue
            item = items.get(key)
            if item is None:
                stats["outside"] += 1
                continue
            record = records[item["ref"]]
            if template and (
                row[pos[files.ITEM]] != item["ref"]
                or row[pos[files.CHECK]] != files.marker(facts, item, stage, selection)
            ):
                raise ValueError(f"第 {line} 行校验码或调查项不符，请使用本次导出的底稿")
            asof = delta_lookup.day_value(row[day].strip())
            if template and asof != run["date"]:
                raise ValueError(f"第 {line} 行报告日已改变，请保留原报告日")
            if template and currency is not None and row[currency] != item["currency"]:
                raise ValueError(f"第 {line} 行币种已改变，请保留原币种")
            if not asof:
                record["error"] = f"第 {line} 行日期无效"
                continue
            if asof != run["date"]:
                record["filtered"] += 1
                stats["otherDay"] += 1
                continue
            if (
                currency is not None
                and (row[currency] if wire else row[currency].strip()) != item["currency"]
            ):
                record["mismatch"] += 1
                stats["otherCurrency"] += 1
                continue
            record["count"] += 1
            if len(record["lines"]) < 4:
                record["lines"].append(line)
            if record["count"] > 1:
                record["error"] = "同键同日同币种重复"
                record["values"].clear()
                continue
            for field in mapped[item["ref"]]:
                raw = row[target[field]]
                if len(raw) > 2048:
                    raise ValueError(
                        f"{ROLES[stage][0]}第 {line} 行字段 {field} 超过 2048 字，请按长文另行核实"
                    )
                record["values"][field] = raw
    for rec in records.values():
        if not rec["count"]:
            if rec["mismatch"]:
                rec.setdefault("error", "币种不符")
            elif rec["filtered"]:
                rec.setdefault("error", "本期缺失")
            elif stage == "base":
                rec.setdefault("error", "独立底稿缺少该键")
        if not rec.get("error") and rec["count"] == 1:
            stats["valid"] += 1
    return dict(records=records, stats=dict(stats))


def read_stages(service, project, facts, cfg, chosen, mapped, docs):
    result = {}
    sources = []
    for stage, doc in docs.items():
        target = cfg["inputs"][stage]
        key = spec.digest(
            ["fields-v1", project, facts["stamp"], doc["sha"], doc["id"], stage, target, list(chosen)]
        )
        # The scan can happen outside the write transaction. Bind and verify the same bytes on re-entry.
        output = delta_scan.get(
            service,
            key,
            lambda doc=doc, target=target, stage=stage: read_input(
                service, project, facts, doc, target, stage, chosen, mapped
            ),
            lambda doc=doc: materials.verify(service, project, doc),
        )
        result[stage] = output["records"]
        name, kind = ROLES[stage]
        sources.append(
            dict(
                stage=stage,
                role=name,
                kind=kind,
                material=doc["id"],
                name=doc["name"],
                sha=doc["sha"],
                stats=output["stats"],
                config=target,
            )
        )
    return result, sources


def normalize(raw, rule):
    if len(raw) > 2048:
        raise ValueError("原值超过 2048 字，请按长文另行核实")
    value = wire_engine.normal(raw, rule["kind"])
    return dict(raw=raw, value=value, invalid=wire_engine.problems(raw, rule) or value is None)


def point(record, field, rule):
    if record.get("error"):
        return dict(error=record["error"], lines=record["lines"])
    if not record["count"]:
        return dict(absent=True, lines=[])
    raw = record["values"][field]
    line = record["lines"][0]
    if raw == "":
        return dict(absent=True, line=line, lines=[line])
    cell = normalize("" if raw == EMPTY else raw, rule)
    return dict(**cell, line=line, lines=[line])


def paired(db, record):
    rows = db.execute(
        "SELECT side,line,fields FROM raw WHERE k=? ORDER BY side LIMIT 3", (record["k"],)
    ).fetchall()
    if [r["side"] for r in rows] != [0, 1]:
        raise ValueError("原始比对不再是一对一，请核查业务键")
    return [(r["line"], json.loads(r["fields"])) for r in rows]


def same(a, b):
    return not (a["invalid"] or b["invalid"]) and a["value"] == b["value"]


def changed(a, b):
    return a["raw"] != b["raw"] and not same(a, b)


def classify(left, right, cells, *, quality=False):
    base = cells["base"]
    errors = [ROLES[k][0] + " · " + v["error"] for k, v in cells.items() if v.get("error")]
    if base.get("absent"):
        errors.append("未填独立应报值")
    elif base.get("invalid"):
        errors.append("应报值不符合原字段规则")
    if errors:
        return dict(state=ORDER[3], errors=errors, signals=[], steps=[])
    matched = {k: v for k, v in cells.items() if not v.get("absent")}
    source = matched.get("source")
    built = matched.get("built")
    before = matched.get("before")
    ledger = matched.get("ledger")
    current = not same(left, base)
    historical = not same(right, base)
    signals = []
    if not current and not historical:
        if not quality:
            raise ValueError("所选字段与原始异常口径不符，请重新选择")
        state = "两侧符合应报"
        signals.append("核实规则适用性")
    else:
        state = ORDER[2] if current and historical else ORDER[0] if current else ORDER[1]
    steps = []
    if source:
        if not same(source, base):
            signals.append("源值偏离")
        if built and changed(source, built):
            steps.append("源系统 → 加工产出")
            if same(source, base):
                signals.append("加工后偏离")
    if built:
        if changed(built, left):
            steps.append("加工产出 → 本次报文")
            if current and same(built, base):
                signals.append("装载后偏离")
        if not same(built, base) and not source:
            signals.append("加工产出偏离")
    if before:
        # Differing values justify a review of the submission process, not a claim about intent.
        if changed(before, right):
            steps.append("历史调前 → 历史报送")
            signals.append("调前与报送不一致")
        if not same(before, base):
            signals.append("调前已偏离")
    if ledger:
        if same(ledger, base) and current and not left["value"] and base["value"]:
            signals.append("台账有值而本次为空")
        elif not same(ledger, base):
            signals.append("台账与应报不一致")
    if left["invalid"] or right["invalid"] or any(v["invalid"] for v in matched.values()):
        signals.append("存在无效格式或必填缺失")
    return dict(state=state, errors=[], signals=signals, steps=steps, current=current, historical=historical)


def trace(service, db, project, facts, raw):
    cfg, chosen, mapped, docs = options(db, project, facts, raw)
    stages, sources = read_stages(service, project, facts, cfg, chosen, mapped, docs)
    run = facts["run"]
    records = []
    counts = Counter()
    signals = Counter()
    steps = Counter()
    blockers = []
    seen = Counter()
    with batch_queries.reader(batches.result(service, project, run["id"])) as source, localcontext() as ctx:
        ctx.prec = 80
        for r in facts["items"]:
            ref = r["ref"]
            if ref not in mapped:
                continue
            (ll, a), (rl, b) = paired(source, r)
            for field in mapped[ref]:
                rule = chosen[field]
                col = rule["index"]
                left = normalize(a[col], rule)
                right = normalize(b[col], rule)
                cells = {stage: point(values[ref], field, rule) for stage, values in stages.items()}
                for stage, c in cells.items():
                    if not c.get("error") and not c.get("absent"):
                        seen[stage] += 1
                result = classify(left, right, cells, quality=field in r.get("qualityFields", []))
                counts[result["state"]] += 1
                signals.update(result["signals"])
                steps.update(result["steps"])
                if result["errors"]:
                    blockers.append(ref + " · " + field + " · " + "，".join(result["errors"]))
                records.append(
                    dict(ref=ref, field=field, ll=ll, rl=rl, left=left, right=right, cells=cells, **result)
                )
    if not records:
        raise ValueError("没有可核实的成对字段")
    for source in sources:
        stage = source["stage"]
        source["filled"] = seen[stage]
        if not seen[stage]:
            blockers.append(ROLES[stage][0] + "没有可引用的值，请检查列或取消该来源")
    shared = len({d["sha"] for d in docs.values()}) < len(docs)
    changes = sum(len(investigate(r)) for r in facts["items"])
    unpaired = len(facts["items"]) - len(mapped)
    other = any(r["delta"] not in (None, "", "0") or r["checks"] for r in facts["items"])
    plan = dict(
        coverage=dict(
            changes=changes,
            uncoveredKeys=unpaired,
            other=other,
            full=not unpaired and len(records) == changes and not other,
        ),
        config=cfg,
        columns=list(chosen.values()),
        records=records,
        sources=sources,
        counts=dict(counts),
        signals=dict(signals),
        steps=dict(steps),
        blocked=len(blockers),
        issues=blockers[:12],
        shared=shared,
        keys=len(mapped),
    )
    if len(spec.dump(plan).encode()) > 6_000_000:
        raise ValueError("字段核查明细超过 6 MB，请拆分字段或调查项")
    return plan | dict(stamp=spec.digest([facts["stamp"], plan]))


def normalized(result):
    if result["blocked"]:
        raise ValueError("字段底稿尚有冲突或缺失，请先核查原始行")
    return result["config"] | dict(stamp=result["stamp"])


def validate(service, db, project, facts, raw):
    result = trace(service, db, project, facts, raw)
    value = normalized(result)
    if value["stamp"] != raw.get("stamp"):
        raise ValueError("字段底稿或选择已变化，请重新匹配并确认")
    return result, value


def requirements(facts, proof, trace_data):
    form = proof["form"]
    causes = form["causes"]
    route = form["route"]
    alerts = proof["alerts"]
    missing = proof["missing"]
    signals = trace_data["signals"]
    current = any(r["current"] for r in trace_data["records"])
    baseline = any(r["historical"] for r in trace_data["records"])
    history = facts["run"]["scheme"] == "历史报送"
    if not trace_data["coverage"]["full"]:
        alerts.append("字段核查只覆盖部分调查事项，其他字段、未配对项、金额或规则异常需另补依据。")
    if signals.get("核实规则适用性"):
        alerts.append(
            "有质量命中字段与独立应报相符，请再核发文、触发条件、码值表及规则版本，勿直接要求改数。"
        )
    if trace_data["shared"]:
        alerts.append("有多个环节引用同一文件，请核实各列独立来源和同一代码域。")
    if any(s["filled"] < len(trace_data["records"]) for s in trace_data["sources"]):
        alerts.append("部分辅助底稿仅覆盖个别记录或字段，缺失处不推断环节。")
    if signals.get("调前与报送不一致"):
        alerts.append("历史调前与报送字段不同，请调阅审批与操作记录。仅凭差异不能认定人为干预。")
        if "人工调整" not in causes:
            missing.append("历史调前与报送字段不一致，请纳入人工调整核查")
    if current:
        if causes == ["历史报送差错"]:
            missing.append("本次字段也偏离独立应报，不能仅归因历史报送")
        if route == "历史更正回执":
            missing.append("本次字段仍需整改，不能仅凭历史更正回执验证")
    if baseline and history and causes == ["系统加工逻辑"]:
        missing.append("历史报送字段也偏离独立应报，请核实历史处理")
    if history and route == "同批复测" and baseline:
        missing.append("已确认历史基准字段偏离应报，同批复测会沿用错误基准。请核实验证方式")
    if route == "核实例外" and current and baseline:
        missing.append("两侧字段均偏离独立应报，需核实整改后再验收")
    reasons = {}
    if current:
        reasons["系统加工逻辑"] = "应报依据与本次字段存在差异，请沿映射、加工及装载记录反查"
    if history and baseline:
        reasons["历史报送差错"] = "历史原值与应报依据不符，请核对当时适用口径及报送回执"
    if signals.get("源值偏离"):
        reasons["源数据质量"] = "源字段已与独立应报值不同，先检查时点和代码域"
    if signals.get("台账有值而本次为空"):
        reasons["手工台账缺口"] = "台账与应报值相符，本次为空，请核实采集范围和补录"
    if signals.get("调前与报送不一致"):
        reasons["人工调整"] = "历史调前至报送发生变化，需调阅审批和原始操作记录"
    for name, reason in reasons.items():
        prior = next((s for s in proof["suggestions"] if s["name"] == name), None)
        if prior:
            prior["reasons"].append(reason)
        else:
            proof["suggestions"].append(dict(name=name, reasons=[reason]))


def handle(service, db, project, facts, body, proof):
    from . import delta_review

    op = body["op"]
    form = dict(proof["form"])
    if op == "fieldMenu":
        return menu(db, project, facts)
    if op == "fieldSheet":
        from .delta_field_files import template

        return template(facts, *selection(db, project, facts, body.get("fields")))
    if op == "fieldBundle":
        from .delta_field_files import recognize

        doc = materials.get(db, project, body.get("material"))
        return recognize(service, project, doc, facts, *selection(db, project, facts, body.get("fields")))
    if op == "fieldDetach":
        return proof
    else:
        result = trace(service, db, project, facts, body.get("config"))
        token = spec.digest([result["stamp"], proof["digest"]])
        if op == "fieldScan":
            return result | dict(token=token)
        if body.get("confirmed") is not True or body.get("token") != token:
            raise ValueError("请核实数据口径、环节独立性与原行，再确认带入")
        form["fieldProof"] = normalized(result)
    return delta_review.inspect(service, db, project, facts, form, prior_alert=proof["high"])


def retest(db, target, trace):
    """Even a green paired retest can agree on the wrong value."""
    rows = [v for v in trace["records"] if v["ref"] == target["ref"]]
    if not rows:
        return []
    columns = {c["left"]: c for c in trace["columns"]}
    (_, left), (_, right) = paired(db, target)
    comparisons = []
    with localcontext() as ctx:
        ctx.prec = 80
        for item in rows:
            rule = columns[item["field"]]
            i = rule["index"]
            a, b = normalize(left[i], rule), normalize(right[i], rule)
            expected = item["cells"]["base"]
            comparisons.append(
                dict(
                    field=item["field"],
                    expected=expected["value"],
                    left=a["value"],
                    right=b["value"],
                    ok=same(a, expected) and same(b, expected),
                )
            )
    return comparisons
