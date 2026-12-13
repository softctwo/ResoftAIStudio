"""Match independent evidence by exact key, period and currency. No fuzzy joins, implicit zeroes or overwrites."""

from __future__ import annotations
from collections import Counter
from copy import deepcopy
import datetime as dt
from decimal import localcontext
import re

from . import delta_math, mapping_excel, materials, reconciliation as rec, standard_spec as spec
from .reconciliation import required, text
from .workbench import checked

BUNDLE_OPS = {"proofSetScan", "proofSetApply"}
OPS = {"proofScan", "proofApply", "proofDetach"} | BUNDLE_OPS
KINDS = {"base": "独立复算", "ledger": "手工台账", "scope": "制度口径", "before": "调整记录"}
CURRENCY = re.compile(r"^[A-Za-z0-9\u4e00-\u9fff]{1,20}$")


def kind(v):
    if not isinstance(v, str) or v not in KINDS:
        raise ValueError("请选择要核实的复算项目")
    return v


def options(service, db, project, facts, raw):
    if not isinstance(raw, dict) or not isinstance(raw.get("source"), dict):
        raise ValueError("请选择项目内复算底稿")
    run = facts["run"]
    target = kind(raw.get("kind"))
    if target == "before" and run["scheme"] != "历史报送":
        raise ValueError("历史调前数仅适用历史报送基准")
    if not run["fields"]:
        raise ValueError("本次只含整体汇总数，缺少业务键，请手工核实")
    doc = materials.get(db, project, raw["source"].get("id"))
    if doc["sha"] in {a["sha"] for a in run["docs"].values()}:
        raise ValueError("原始比对文件或其副本不能用作另行核对的底稿")
    if not run["demo"] and materials.is_exercise(db, project, doc["sha"]):
        raise ValueError("请使用本项目确认的底稿，不可引用演练材料")
    if set(doc["warnings"]) - {mapping_excel._WARNING_VALUES}:
        raise ValueError("底稿含公式或外部链接等风险，请核实后另存为纯值表")
    selection = materials.select(doc, raw["source"])
    materials.require_current(db, project, selection, run["date"])
    unit = required(raw.get("unit"), 8)
    if unit not in rec.UNITS:
        raise ValueError("请明确原始单位")
    keys = raw.get("keys")
    if not isinstance(keys, list) or len(keys) != len(run["fields"]):
        raise ValueError("请按原调查粒度逐列对齐业务键")
    keys = [required(k, 128, "请为每个键选择底稿列") for k in keys]
    amount = required(raw.get("amount"), 128, "请指定金额列")
    day = checked(raw.get("day", ""), 128)
    currency = checked(raw.get("currency", ""), 128)
    fixed = checked(raw.get("fixed", ""), 20)
    basis = checked(raw.get("basis", ""), 180)
    filter_day = raw.get("onlyDay", False)
    if type(filter_day) is not bool or filter_day and not day:
        raise ValueError("按日期筛选需指定日期列")
    if (
        len(set(keys)) != len(keys)
        or amount in keys
        or amount in (day, currency)
        or (day and day == currency)
    ):
        raise ValueError("键列不得重复。金额、币种、日期应分别核对")
    needs_code = not currency or any(not r["currency"] for r in facts["items"])
    if needs_code and not CURRENCY.fullmatch(fixed):
        raise ValueError("原批次或底稿未分币种，请明确同一币种代码")
    if not needs_code:
        fixed = ""
    if any(" / " in r["currency"] for r in facts["items"]):
        raise ValueError("原批次含复合币种，请按币种拆分调查")
    if fixed and any(r["currency"] and r["currency"] != fixed for r in facts["items"]):
        raise ValueError("声明币种与调查记录不一致，请按币种拆分")
    if len(basis) < 4 or not basis.isprintable():
        raise ValueError("请记录底稿来源、核对日期和币种的凭据，至少 4 字")
    if raw.get("reportDay") != run["date"]:
        raise ValueError("底稿核实日期与原批次不同")
    cfg = dict(
        source=selection,
        kind=target,
        unit=unit,
        keys=keys,
        amount=amount,
        day=day,
        currency=currency,
        fixed=fixed,
        reportDay=run["date"],
        onlyDay=filter_day,
        basis=basis,
    )

    if "aggregate" in raw:
        from .delta_rollup import options as rollup_options

        cfg["aggregate"] = rollup_options(raw, cfg)
    return doc, cfg


def positions(cfg, headers):
    pos = {key: i for i, key in enumerate(headers)}
    for field, known, label in (("day", rec.DATES, "日期"), ("currency", rec.CURRENCY, "币种")):
        marked = {h for h in headers if rec._canonical(h) in known}
        if marked and cfg[field] not in marked:
            raise ValueError(f"底稿含{label}列，请指定对应的{label}字段")
    if not all(v in pos for v in (*cfg["keys"], cfg["amount"], cfg["day"], cfg["currency"]) if v):
        raise ValueError("匹配列不在该工作表中，请重新选择")
    return pos


def day_value(raw):
    if len(raw) == 19 and raw.endswith(" 00:00:00"):
        raw = raw[:10]
    if re.fullmatch(r"\d{8}", raw):
        raw = raw[:4] + "-" + raw[4:6] + "-" + raw[6:]
    raw = raw.replace("/", "-")
    try:
        if dt.date.fromisoformat(raw).isoformat() == raw:
            return raw
    except ValueError:
        pass
    return ""


def assign(x, cfg, values, pos, n, day, currency):
    x["hits"] += 1
    if len(x["lines"]) < 6:
        x["lines"].append(n)
    if x["hits"] != 1:
        x["error"] = "重复键"
        x.pop("value", None)
        x.pop("observed", None)
        return
    original = values[pos[cfg["amount"]]].strip()
    num = rec.numeric(original)
    if day != cfg["reportDay"]:
        x["error"] = "日期不符" if day else "日期无效"
        x["observed"] = (values[pos[cfg["day"]]].strip()[:40] or "日期为空") if cfg["day"] else ""
    elif not currency or currency != x["currency"]:
        x["error"] = "币种不符"
        x["observed"] = currency[:40] or "币种为空"
    elif num is None:
        x["error"] = "金额无效"
        x["observed"] = original[:40] or "金额为空"
    else:
        x.update(line=n, raw=original, value=text(num * rec.UNITS[cfg["unit"]]))


def scan_columns(data, configs, pos, stats, index, targets):
    cfg = configs[0]
    key_pos = [pos[k] for k in cfg["keys"]]
    c = pos.get(cfg["currency"])
    t = pos.get(cfg["day"])
    for n, values in data:
        stats["read"] += 1
        key = tuple(values[i].strip() for i in key_pos)
        if not all(key):
            stats["empty"] += 1
            continue
        r = index.get(key)
        if not r:
            stats["outside"] += 1
            continue
        day = day_value(values[t].strip()) if t is not None else cfg["reportDay"]
        if cfg["onlyDay"] and day and day != cfg["reportDay"]:
            stats["filtered"] += 1
            for rows in targets:
                rows[r["ref"]]["filtered"] += 1
            continue
        currency = values[c].strip() if c is not None else cfg["fixed"]
        for opt, rows in zip(configs, targets, strict=True):
            assign(rows[r["ref"]], opt, values, pos, n, day, currency)


def compare(service, db, project, facts, raw):
    doc, cfg = options(service, db, project, facts, raw)
    if "aggregate" not in cfg and doc["size"] < 1_048_576:
        return scan_material(service, project, facts, doc, cfg)
    from . import delta_scan

    key = spec.digest([project, doc["id"], doc["name"], doc["sha"], cfg, facts["stamp"]])
    return delta_scan.get(
        service,
        key,
        lambda: scan_material(service, project, facts, doc, cfg),
        lambda: materials.verify(service, project, doc),
    )


def scan_material(service, project, facts, doc, cfg):
    return scan_columns_material(service, project, facts, doc, [cfg])[0]


def scan_columns_material(service, project, facts, doc, configs):
    cfg = configs[0]
    index = {tuple(r["key"]): r for r in facts["items"]}
    if len(index) != len(facts["items"]):
        raise ValueError("调查记录业务键不唯一，请回查原比对")
    targets = [
        {
            r["ref"]: dict(ref=r["ref"], currency=r["currency"] or opt["fixed"], hits=0, lines=[], filtered=0)
            for r in facts["items"]
        }
        for opt in configs
    ]
    stats = Counter(read=0, outside=0, empty=0, filtered=0)
    with materials.table(service, project, doc, cfg["source"]) as (headers, data), localcontext() as ctx:
        ctx.prec = 80
        pos = positions(cfg, headers)
        if "aggregate" in cfg:
            from .delta_rollup import scan

            scan(data, cfg, pos, stats, index, targets[0])
        else:
            for opt in configs[1:]:
                positions(opt, headers)
            scan_columns(data, configs, pos, stats, index, targets)
    return [finish(facts, doc, opt, rows, stats) for opt, rows in zip(configs, targets, strict=True)]


def finish(facts, doc, cfg, rows, stats):
    for r in facts["items"]:
        x = rows[r["ref"]]
        if r.get("amountBlocked") or not all(r["key"]) or {r["reason"], *r["tags"]} & delta_math.UNSAFE:
            x["error"] = "原项不可比"
        elif cfg["kind"] == "before" and r["rv"] is None:
            x["error"] = "无历史侧金额"
        elif not x["hits"]:
            x["error"] = "本期缺失" if x["filtered"] else "底稿缺失"
        if x.get("error"):
            for k in (
                "value",
                "line",
                "raw",
                "positive",
                "negative",
                "gross",
                "offset",
                "zeros",
                "fingerprint",
                "examples",
            ):
                x.pop(k, None)
    result = dict(
        config=cfg,
        name=doc["name"],
        material=doc["id"],
        sha=doc["sha"],
        stats=dict(stats),
        rows=list(rows.values()),
    )
    return result | dict(stamp=spec.digest([facts["stamp"], result]))


def resolve(service, db, project, facts, choices):
    """Use one exact join for compatible roles, retaining independently verifiable per-role stamps."""
    groups = {}
    results = {}
    for role, raw in sorted(choices.items()):
        doc, cfg = options(service, db, project, facts, raw)
        if role != cfg["kind"]:
            raise ValueError("复算项目与底稿类别不一致")
        grain = {k: v for k, v in cfg.items() if k not in ("kind", "amount", "basis", "unit")}
        k = spec.digest([grain, role if "aggregate" in cfg else ""])
        groups.setdefault(k, (doc, []))[1].append(cfg)

    for doc, configs in groups.values():
        if len(configs) == 1:
            cfg = configs[0]
            results[cfg["kind"]] = compare(service, db, project, facts, cfg)
            continue
        from . import delta_scan

        key = spec.digest(
            ["proofColumns", project, doc["id"], doc["name"], doc["sha"], configs, facts["stamp"]]
        )

        def scan(doc=doc, configs=configs):
            return scan_columns_material(service, project, facts, doc, configs)

        def verify(doc=doc):
            return materials.verify(service, project, doc)

        batch = delta_scan.get(service, key, scan, verify)
        results.update({p["config"]["kind"]: p for p in batch})
    return results


def current(result, answers):
    cfg = result["config"]
    target = cfg["kind"]
    stats = Counter()
    rows = []
    for row in result["rows"]:
        ref = row["ref"]
        latest = answers.get(ref, {})
        old = latest.get(target, "")
        if row.get("error"):
            state = row["error"]
        elif old and old != row["value"]:
            state = "金额冲突"
        elif target in ("ledger", "scope") and not latest.get("base"):
            state = "缺独立底数"
        elif old:
            state = "同值补证"
        else:
            state = "可带入"
        stats[state] += 1
        rows.append(row | dict(status=state, prior=old, ready=state in ("可带入", "同值补证")))
    return result | dict(states=dict(stats), rows=rows)


def pick(plan, selection):
    if (
        not isinstance(selection, list)
        or not 1 <= len(selection) <= len(plan["rows"])
        or any(not isinstance(k, str) for k in selection)
    ):
        raise ValueError("请选择本次要核实的记录")
    keys = set(selection)
    chosen = [x for x in plan["rows"] if x["ref"] in keys and x["ready"]]
    if len(chosen) != len(selection):
        raise ValueError("选中记录重复、金额有冲突或尚不能带入，请重新预检")
    return chosen


def receipt(plan, r):
    if "aggregate" in plan["config"]:
        return "流水汇总 " + plan["sha"][:12] + f" · {r['hits']} 笔 · " + r["fingerprint"][:12]
    return "匹配底稿 " + plan["sha"][:12] + " · 第 " + str(r["line"]) + " 行"


def reference(plan):
    cfg = plan["config"]
    return dict(
        kind=KINDS[cfg["kind"]],
        reference=delta_math.LABELS[cfg["kind"]] + "匹配 · " + plan["sha"][:16],
        note=cfg["basis"],
        material=plan["material"],
    )


def avoid_reuse(plan, rows, previous):
    """One physical set of amounts must not count twice in this calculation."""
    cfg = plan["config"]
    for old in previous:
        prior = old["config"]
        if plan["sha"] != old["sha"] or prior["source"]["sheet"] != cfg["source"]["sheet"]:
            continue
        if (
            prior["amount"] != cfg["amount"]
            and prior["source"]["header"] == cfg["source"]["header"]
            and prior["source"]["delimiter"] == cfg["source"]["delimiter"]
        ):
            continue
        if "aggregate" in cfg or "aggregate" in prior:
            if (
                cfg["keys"] == prior["keys"]
                and cfg["source"]["header"] == prior["source"]["header"]
                and cfg["source"]["delimiter"] == prior["source"]["delimiter"]
                and not ({r["ref"] for r in rows} & {r["ref"] for r in old["rows"]})
            ):
                continue
        elif not ({r["line"] for r in rows} & {r["line"] for r in old["rows"]}):
            continue
        raise ValueError("相同底稿金额已用于其他复算项目，请核实入账边界，避免重复计算")


def validate(service, db, project, facts, form):
    records = form.get("lookups")
    if not isinstance(records, dict) or set(records) - set(KINDS):
        raise ValueError("复算引用类型与底稿不符")
    links = []
    normalized = {}
    if any(not isinstance(r, dict) for r in records.values()):
        raise ValueError("请核实材料引用")
    resolved = resolve(service, db, project, facts, {role: r.get("config") for role, r in records.items()})
    for role, record in sorted(records.items()):
        result = resolved[role]
        if result["config"]["kind"] != role or result["stamp"] != record.get("stamp"):
            raise ValueError("匹配依据与调查原项不符，请重新核对")
        view = current(result, form["answers"])
        requested = record.get("selection")
        if isinstance(requested, list) and all(isinstance(k, str) for k in requested):
            selected_refs = set(requested)
            for item in view["rows"]:
                if item["ref"] in selected_refs and item["status"] != "同值补证":
                    raise ValueError(
                        f"{delta_math.LABELS[role]} · {item['ref']} 的关联值被替换或清除，请先解除相应底稿引用"
                    )
        chosen = pick(view, requested)
        pointer = reference(result)
        if not any(all(r.get(k) == v for k, v in pointer.items()) for r in form["references"]):
            raise ValueError("匹配底稿凭据发生变化，请先解除引用再调整来源")
        rows = [{k: v for k, v in row.items() if k not in ("prior", "status", "ready")} for row in chosen]
        keeps = record.get("retained", [])
        selected = {r["ref"] for r in chosen}
        if (
            not isinstance(keeps, list)
            or any(not isinstance(k, str) or k not in selected for k in keeps)
            or len(set(keeps)) != len(keeps)
        ):
            raise ValueError("匹配前已填金额不在本次核实范围")
        for row in rows:
            row["receipt"] = receipt(result, row)
        avoid_reuse(result, rows, links)
        links.append(result | dict(rows=rows, states=view["states"], retained=sorted(keeps), pointer=pointer))
        normalized[role] = dict(
            config=result["config"],
            selection=[r["ref"] for r in chosen],
            stamp=result["stamp"],
            retained=sorted(keeps),
        )
    return links, normalized


def detach(form, role, records):
    if role not in form.get("lookups", {}):
        raise ValueError("找不到对应的匹配底稿")
    plan = next(x for x in records if x["config"]["kind"] == role)
    for r in plan["rows"]:
        ref = r["ref"]
        raw = form["answers"][ref]
        if ref not in plan["retained"] and role == "base" and (raw.get("ledger") or raw.get("scope")):
            raise ValueError("请先核实并移除依赖该独立底数的台账净额或口径增减")
        if ref not in plan["retained"]:
            raw[role] = ""
        if raw.get("receipt") == receipt(plan, r):
            raw["receipt"] = next(
                (receipt(p, v) for p in records if p is not plan for v in p["rows"] if v["ref"] == ref), ""
            )
        if not any(raw.values()):
            del form["answers"][ref]
    del form["lookups"][role]
    pointer = reference(plan)
    form["references"] = [
        v for v in form["references"] if not all(v.get(k) == item for k, item in pointer.items())
    ]
    return form


def handle(service, db, project, facts, body, proof):
    op = body["op"]
    form = deepcopy(proof["form"])
    if op in BUNDLE_OPS:
        from . import delta_bundle

        return delta_bundle.handle(service, db, project, facts, body, proof)
    if op == "proofDetach":
        if body.get("confirmed") is not True or body.get("proof") != proof["digest"]:
            raise ValueError("解除引用前，请核对并确认当前编制内容")
        role = kind(body.get("kind"))
        return dict(form=detach(form, role, proof.get("matches", [])))
    result = compare(service, db, project, facts, body.get("config"))
    role = result["config"]["kind"]
    if role in form.get("lookups", {}):
        raise ValueError("本栏已经关联底稿，如需更换请先解除原引用")
    view = current(result, form["answers"])
    token = spec.digest([proof["digest"], result["stamp"]])
    if op == "proofScan":
        return view | dict(token=token)
    if body.get("confirmed") is not True or body.get("token") != token:
        raise ValueError("填写内容或匹配依据变化，请重新预检并确认")
    selection = pick(view, body.get("selection"))
    if "aggregate" in result["config"] and body.get("aggregateConfirmed") is not True:
        raise ValueError("请核实流水唯一性、取数范围和冲销方向")
    bind(form, result, selection, proof.get("matches", []))
    return dict(form=form, count=len(selection))


def bind(form, result, selection, previous):
    role = result["config"]["kind"]
    if role in form.get("lookups", {}):
        raise ValueError("本栏已经关联底稿，如需更换请先解除原引用")
    avoid_reuse(result, selection, previous)
    pointer = reference(result)
    if len(form["references"]) >= 20:
        raise ValueError("调查凭据已满，请先核实已有引用")
    if any(all(r.get(k) == v for k, v in pointer.items()) for r in form["references"]):
        raise ValueError("引用凭据重复，请先核对同一底稿的手工引用")
    form["references"].append(pointer)
    form.setdefault("lookups", {})[role] = dict(
        config=result["config"],
        stamp=result["stamp"],
        selection=[x["ref"] for x in selection],
        retained=sorted(x["ref"] for x in selection if x["prior"]),
    )
    for r in selection:
        data = form["answers"].setdefault(r["ref"], {})
        data[role] = r["value"]
        if not data.get("receipt"):
            data["receipt"] = receipt(result, r)
