"""Compile a proposed multi-source selection without recording an adoption or inventing pending fields."""

from __future__ import annotations

from . import (
    agent_adopt,
    agent_blend,
    blueprint,
    etl_design,
    mapping_store,
    probe_design,
    standard_spec as spec,
    volume_limits,
)


def scene_for(data, scene):
    part = next((v for v in data["branches"] if v["id"] == scene and v.get("blend")), None)
    if not part:
        raise ValueError("本场没有组合取数候选")
    return part


def material_scope(data, scene, edits):
    """Only signed scalar choices and the selections being tested enter this isolated projection."""
    scope = data["review"]["scopes"].get(scene)
    if not scope or scope["decision"] != "纳入":
        raise ValueError("请先评审并纳入本场范围")
    fields = {k: v for k, v in scope["fields"].items() if v["decision"] == "采纳" and not v.get("assembly")}
    fields.update({v["field"]: v for v in edits})
    return scope | dict(fields=fields, layout=edits[0]["layout"] | dict(evidence="样本试算", note="预验"))


def fingerprint(data, scene, scope):
    """Unrelated comments do not change a calculation. The scope signoff itself is a new boundary."""
    known = {
        k: v.get("assembly") or v["option"] for k, v in scope["fields"].items() if v["decision"] == "采纳"
    }
    contract = {k: scope["layout"][k] for k in ("lanes", "dependencies", "duplicates", "fields")}
    return spec.digest(
        ["assembly-proof-v1", data["digest"], scene, scope["where"], scope["revision"], known, contract]
    )


def compile_projection(db, project, data, branch, scope, day):
    from . import interviews

    original, _ = interviews._load(db, project)
    if original.digest != data["pins"]["digest"] or original.version != data["base"]:
        raise ValueError("工作簿已变化，需重新分析")
    target = data["target"]
    sid = branch["id"]
    keep = scope["fields"]
    pairs = [(r, t) for r, t in zip(branch["rows"], data["targets"], strict=True) if t["id"] in keep]
    selected = branch | dict(rows=[r for r, _ in pairs])
    entries = {}
    cols = blueprint.empty()
    cols["目标表目录"].append(original.tables[target])
    cols["目标字段"].extend(original.fields[target][t["id"]][1] for _, t in pairs)
    cols["取数场景"].append([sid, target, "组合预验", scope["where"], ""])
    rows, missing = agent_adopt.build_rows(
        sid, selected, scope, data | dict(targets=[t for _, t in pairs]), [], entries, set()
    )
    if missing:
        raise ValueError("核验范围包含未确认字段")
    cols["字段映射"].extend(rows.values())
    raw = dict(name="组合预验.xlsx", sheets=blueprint.sheets(cols))
    sheets = {s["name"]: s["rows"] for s in raw["sheets"]}
    agent_blend.write(db, branch, scope, raw, sheets, entries, sid)
    # Preserve the registered physical names and refuse conflicts, just like the eventual transfer.
    agent_adopt.register(original, sheets, entries)
    origins = {tuple(v.casefold() for v in entry[:3]) for entry in entries.values()}
    sheets["源字段目录"][1:] = [original.sources[k] for k in sorted(origins)]
    core = etl_design.Workbook(mapping_store._validate(raw), original.version, day).scene(sid).require()
    if not core.composition:
        raise ValueError("未生成可核验的字段组成")
    return core


def describe(design, data, branch, scope, day):
    sources = [
        dict(
            alias=s["table"],
            system=s["system"],
            physical=s["physical"],
            role=s["role"],
            fields=s["fields"],
            where=s["condition"],
            keys=s["right"],
            identity=s["identity"],
            missing=s["missing"],
            extra=s["extra"],
        )
        for s in design.sources
    ]
    keys = [f.target for f in design.plan.fields if f.key]
    currencies = [
        v["field"]
        for v in data["targets"]
        if v["field"] in keys
        and (probe_design.CURRENCY.search(v["field"]) or probe_design.CURRENCY.search(v["name"]))
    ]
    if len(currencies) > 1:
        raise ValueError("主键含多个币种，需要先明确金额口径")
    metrics = []
    for f in design.plan.fields:
        if not f.parts:
            continue
        parts = []
        for term in f.parts:
            source = sources[term["lane"]]
            col = f.target + "__" + source["alias"]
            parts.append(
                dict(
                    key=col,
                    alias=source["alias"],
                    system=source["system"],
                    column=term["column"],
                    unit=term["unit"],
                    direction="加" if term["sign"] > 0 else "减",
                    op=term["op"],
                )
            )
        metrics.append(dict(field=f.target, unit=f.parts[0]["targetUnit"], parts=parts))
    headings = keys + [m["field"] for m in metrics] + [t["key"] for m in metrics for t in m["parts"]]
    if (
        len(headings) > volume_limits.material_cols()
        or len({h.casefold() for h in headings}) != len(headings)
        or any(len(h) > 128 for h in headings)
    ):
        raise ValueError("分路凭据表头过长或存在同名列，请调整场景、目标命名或拆分核验")
    return dict(
        scene=branch["id"],
        day=day,
        keys=keys,
        currency=currencies[0] if currencies else "",
        metrics=metrics,
        sources=sources,
        included=[f.target for f in design.plan.fields],
        pending=len(data["targets"]) - len(design.plan.fields),
        duplicates=scope["layout"]["duplicates"],
        revision=data["review"]["revision"],
        token=fingerprint(data, branch["id"], scope),
    )


def prepare(db, project, data, body):
    if not data["current"] or data["review"]["applied"]:
        raise ValueError("本稿仅供回看，请重新分析")
    if type(body.get("revision")) is not int or body["revision"] != data["review"]["revision"]:
        raise ValueError("评审意见有更新，请重新核实")
    branch = scene_for(data, body.get("scene"))
    scope = data["review"]["scopes"].get(branch["id"])
    if not scope or scope["decision"] != "纳入":
        raise ValueError("请先评审并纳入本场范围")
    day = etl_design.date_text(body.get("day"))
    selection = body.get("assembly")
    if not isinstance(selection, dict):
        raise ValueError("请选择需要核验的字段组成和来源策略")
    edits = agent_blend.actions(
        db,
        branch,
        scope,
        dict(assembly=selection | dict(confirm=True, replace=True)),
        dict(actor="试算", evidence="本次核验", note="待独立评审"),
    )
    scope = material_scope(data, branch["id"], edits)
    design = compile_projection(db, project, data, branch, scope, day)
    layout = describe(design, data, branch, scope, day)
    proposal = dict(
        duplicates=layout["duplicates"],
        lanes=scope["layout"]["lanes"],
        layout={k: scope["layout"][k] for k in ("dependencies", "duplicates", "fields", "lanes")},
        fields={v["field"]: v["assembly"] for v in edits},
    )
    return layout, design, proposal
