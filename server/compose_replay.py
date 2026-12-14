"""Explain changes in an assembled output without joining raw detail rows across systems."""

from __future__ import annotations

from decimal import Decimal
from . import compose_contract as cc, compose_proof, etl_runtime, standard_spec as spec


def origin(s):
    """Use a physical, system-qualified identity across aliases and editions."""
    return "route_" + spec.digest([s["system"].casefold(), s["physical"].casefold()])[:32]


def layout(book, scene, fid, direct):
    """Resolve just the lanes and operands used by this output. Notes and row positions are not logic."""
    raw = book.combinations[scene]
    declared = {r[1].casefold(): r for _, r in raw[cc.LANES]}
    base = next((r for r in declared.values() if r[4] == "主表"), None)
    terms = []
    shape = []
    aliases = {base[1].casefold()} if base else set()
    if all(direct[:2]):
        aliases.update(
            k
            for k, v in declared.items()
            if [x.casefold() for x in v[2:4]] == [x.casefold() for x in direct[:2]]
        )
    definitions = set()

    def add(lane, c):
        if lane and c.strip():
            definitions.add((lane[2].casefold(), lane[3].casefold(), c.strip().casefold()))

    for _, v in raw[cc.TERMS]:
        if v[1] != fid:
            continue
        k = v[2].casefold()
        aliases.add(k)
        lane = declared.get(k)
        system, physical = lane[2:4] if lane else ("未登记", v[2])
        add(lane, v[3])
        terms.append([system, physical, *v[3:8]])
    for alias in sorted(aliases):
        lane = declared.get(alias)
        if not lane:
            continue
        shape.append(lane[2:12])
        for col in lane[5].split(","):
            add(base, col)
        for col in (lane[6] + "," + lane[7]).split(","):
            add(lane, col)
        try:
            _, cols = etl_runtime.predicate(lane[8], lane[3], "2000-01-01")
            for col in cols:
                add(lane, col)
        except ValueError:
            # The scene compiler, not the lineage view, is responsible for rejecting incomplete designs.
            pass
    return (
        sorted(terms),
        sorted(shape),
        [[k, book.sources.get(k), bool(book.invalid.get((4, k)))] for k in sorted(definitions)],
    )


def signals(book, scene, target, item, parts, record):
    terms, shape, refs = layout(book, scene, target, record[2:5])
    parts["字段组成"] = terms
    parts["来源约束"] = shape
    parts["源字段定义"].extend(refs)
    item["fingerprint"] = spec.digest(parts)
    from .delta_mapping import short

    item["formula"] = short(
        " / ".join(
            f"{way} {system} {table}.{col or '唯一流水'} {op}（{unit}→{dest}）"
            for system, table, col, op, way, unit, dest in terms
        )
    )
    item["constraints"] = short(
        " / ".join(
            " ".join(
                filter(
                    None,
                    (
                        sys + " " + tab,
                        role,
                        (left + "=" + right) if left else "",
                        ("唯一 " + key) if key else "",
                        where,
                        missing,
                        extra,
                        group,
                    ),
                )
            )
            for sys, tab, role, left, right, key, where, missing, extra, group in shape
        )
    )
    if terms:
        item["source"] = item["formula"]
        item["system"] = short("、".join(dict.fromkeys(row[0] for row in terms)))


def details(design, field):
    if not design.composition or not field.parts:
        return {}
    rules = []
    for term in field.parts:
        s = design.sources[term["lane"]]
        rules.append(
            dict(
                ref=origin(s),
                system=s["system"],
                physical=s["physical"],
                alias=s["table"],
                field=term["column"],
                way="加" if term["sign"] == 1 else "减",
                op=term["op"],
                unit=term["unit"],
                dest=term["targetUnit"],
                line=term["row"],
                sourceLine=s["row"],
                predicate=s["condition"],
                identity=s["identity"],
                join=s["join"],
                missing=s["missing"],
                group=s["group"],
                extra=s["extra"],
                role=s["role"],
                evidence=term["evidence"],
            )
        )
    return dict(terms=rules)


def observe(db, design, bindings, refs, payload, targets):
    """The same signed subtotals must regenerate the projected value before becoming evidence."""
    if not targets:
        return {}
    rows = compose_proof.breakdown(
        db, design, dict(bindings=bindings), dict(refs=refs, payload=payload), only=targets
    )
    result = {}
    for cell in rows:
        groups = []
        for term in cell["parts"]:
            examples = compose_proof.lines(db, term, 3, 0) if term["count"] else []
            if any(not isinstance(c, str) or len(c) > 512 for row in examples for c in row["keys"]):
                raise ValueError("流水唯一键过长，请缩小回放范围或核实原始标识")
            groups.append(
                dict(subtotal=term["subtotal"], count=term["count"], status=term["status"], examples=examples)
            )
        result[cell["target"]] = groups
    return result


def number(n):
    if not n:
        return "0"
    value = format(n, "f")
    return value.rstrip("0").rstrip(".") if "." in value else value


def movement(points, columns):
    """Reconcile V2 minus V1 in the actual output unit. No substitution for a NULL output."""
    if len(points) != 2 or not all(
        v.get("parts") and not v.get("error") and v.get("raw") is not None for v in points
    ):
        return {}
    before, after = points
    units = {t["dest"] for c in columns for t in c["terms"]}
    if len(units) != 1:
        return {}
    groups = {}
    rules = {}
    for side, (p, c) in enumerate(zip(points, columns, strict=True)):
        for term, observed in zip(c["terms"], p["parts"], strict=True):
            if observed["subtotal"] is None:
                return {}
            key = term["ref"]
            item = groups.setdefault(
                key,
                dict(
                    ref=key,
                    system=term["system"],
                    physical=term["physical"],
                    amounts=[Decimal(0), Decimal(0)],
                    rows=[0, 0],
                ),
            )
            item["amounts"][side] += Decimal(observed["subtotal"])
            item["rows"][side] = observed["count"]
            rules.setdefault(key, [[], []])[side].append(
                spec.dump(
                    {k: t for k, t in term.items() if k not in ("line", "sourceLine", "evidence", "alias")}
                )
            )
    diff = Decimal(after["raw"]) - Decimal(before["raw"])
    if any(sum(v["amounts"][i] for v in groups.values()) != Decimal(points[i]["raw"]) for i in range(2)):
        raise ValueError("来源贡献合计与版本输出不一致，停止认定本次回放")
    for k, x in groups.items():
        old, new = rules[k]
        x["change"] = (
            "新增来源"
            if not old
            else "移除来源"
            if not new
            else "取法变化"
            if sorted(old) != sorted(new)
            else "取法相同"
        )
        x["delta"] = number(x["amounts"][1] - x["amounts"][0])
        x["amounts"] = [number(n) for n in x["amounts"]]
    return dict(
        movement=dict(
            total=number(diff),
            unit=units.pop(),
            sources=sorted(groups.values(), key=lambda x: -abs(Decimal(x["delta"]))),
        )
    )


def residual(points, reported, orientation, tolerance):
    """State a conditional reconciliation only when the user assigned both versions to sides."""
    if not orientation or len(points) != 2 or any(p.get("error") or p.get("value") is None for p in points):
        return {}
    current, prior = points if orientation == "本次" else reversed(points)
    live, base = (Decimal(r["value"]) for r in reported)
    now, was = Decimal(current["value"]), Decimal(prior["value"])
    left = live - now
    right = base - was
    rest = left - right
    if live - base != (now - was) + rest:
        raise ValueError("版本差额未能勾稽")
    sides = []
    if abs(left) > Decimal(tolerance):
        sides.append("本次")
    if abs(right) > Decimal(tolerance):
        sides.append("基准")
    return dict(
        reconciliation=dict(
            reported=number(live - base),
            computed=number(now - was),
            current=number(left),
            baseline=number(right),
            residual=number(rest),
            unresolved=sides,
        )
    )


def summarize(rows):
    totals = {}
    for r in rows:
        calc = r.get("reconciliation")
        if not calc:
            continue
        v = totals.setdefault(
            r["currency"],
            dict(
                currency=r["currency"],
                count=0,
                reported=Decimal(0),
                computed=Decimal(0),
                residual=Decimal(0),
                gross=Decimal(0),
                current=0,
                baseline=0,
                unresolved=0,
            ),
        )
        v["count"] += 1
        for k in ("reported", "computed", "residual"):
            v[k] += Decimal(calc[k])
        v["gross"] += abs(Decimal(calc["residual"]))
        v["current"] += int("本次" in calc["unresolved"])
        v["baseline"] += int("基准" in calc["unresolved"])
        v["unresolved"] += int(bool(calc["unresolved"]))
    if not totals:
        return {}
    return dict(
        reconciliation=[
            {k: number(n) if isinstance(n, Decimal) else n for k, n in v.items()} for v in totals.values()
        ]
    )


def capture(conn, design, bindings, cfg, scene, edition, request):
    """Build the full exhibit before the throwaway replay databases are discarded."""
    import base64

    col = edition["columns"][request["index"]]
    t = col["target"]
    key = etl_runtime.dump([request["key"][cfg["keys"].index(k)] for k in edition["keys"]])
    records = conn.execute(
        "SELECT n,line,refs,payload FROM records WHERE business_key=? LIMIT 2", (key,)
    ).fetchall()
    if len(records) != 1:
        raise ValueError("指定回放业务键不存在或不唯一")
    n, main, refs, payload = records[0]
    result = observe(conn, design, bindings, refs, payload, {t})
    v = request["point"]
    if main != v.get("line") or result.get(t) != v.get("parts"):
        raise ValueError("分路回放证据已变化，请重新核实")
    cell = compose_proof.breakdown(
        conn, design, dict(bindings=bindings), dict(refs=refs, payload=payload), only={t}
    )[0]
    if cell["value"] != v["raw"]:
        raise ValueError("回放值已改变，请重新执行")
    meta = dict(
        version=edition["version"],
        table=edition["table"],
        scene=scene,
        digest=edition["digest"],
        date=cfg["date"],
        line=main,
        record=n,
        run=request["run"],
        demo=request["demo"],
        keyNames=cfg["keys"],
        key=request["key"],
        sha=request["stamp"],
        replay=True,
        basis=cfg["basis"],
        subject=request["ref"],
        linkedSide=cfg.get("linkedSide", ""),
    )
    doc = compose_proof.workbook(conn, meta, cell)
    with doc.stream as f:
        return base64.b64encode(f.read()).decode("ascii")


def export(service, db, project, facts, trace, body, data):
    import base64
    from . import delta_replay as replay, delta_scan, standards

    version = body.get("edition")
    i = body.get("index")
    if type(version) is not int or type(i) is not int or i < 0:
        raise ValueError("请选择有效的版本和回放字段")
    entry = next((r for r in data["results"] if r["ref"] == body.get("ref") and r["index"] == i), None)
    pos = next((j for j, e in enumerate(data["editions"]) if e["version"] == version), None)
    if entry is None or pos is None:
        raise ValueError("请选择已核实的回放项")
    point = entry["values"][pos]
    if not point.get("parts") or point.get("error"):
        raise ValueError("仅可下载唯一命中且可验证的组合取值")
    person = (replay._active.get() or {}).get("person")
    if person:
        person.require(project, "batch")
    plan = replay.compile_plan(db, project, facts, trace, data["config"]["dual"])
    cfg, docs = replay.validate_options(db, project, facts, trace, plan, data["config"])
    req = dict(
        version=version,
        index=i,
        point=point,
        key=entry["key"],
        ref=entry["ref"],
        stamp=data["stamp"],
        run=facts["run"]["id"],
        demo=facts["run"]["demo"],
    )
    key = spec.digest(["replay-parts-v1", project, req])
    encoded = delta_scan.get(
        service,
        key,
        lambda: replay.execute(service, project, plan, cfg, docs, audit=req),
        lambda: replay.verify_docs(service, project, docs),
    )
    return standards.download(
        base64.b64decode(encoded, validate=True),
        f"RegPilot-Replay-Parts-{data['stamp'][:10]}-V{version}-" + spec.digest([entry["ref"], i])[:8],
    )
