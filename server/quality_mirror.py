"""Build an all-or-nothing test plan from a completed test and the opposite side of its comparison."""

from __future__ import annotations

import json

from . import (
    materials,
    quality_core,
    quality_evidence,
    quality_pairing,
    quality_twins,
    quality_wire,
    rulebooks,
    standard_spec,
)


def translate(batch, side, plan, headers):
    """Translate only validated field positions. A literal that happens to be a column name stays literal."""
    mapper = quality_pairing.Names(batch, side)
    back = quality_pairing.Names(batch, "left" if side == "right" else "right")
    roles = {}
    errors = []

    def collect(use):
        for source in mapper.inputs:
            bucket = roles.setdefault(source, [])
            if use not in bucket:
                bucket.append(use)
        mapper.inputs = []

    keys = []
    population = None
    rules = []
    try:
        keys = [mapper.name(k) for k in plan["keys"]]
        collect("业务键")
        population = mapper.population(plan.get("population"))
        collect("送测范围")
    except ValueError as error:
        errors.append(dict(id="业务键与范围", why=str(error)))
    for rule in plan["rules"]:
        try:
            converted = mapper.rule(rule)
            if back.rule(converted) != rule:
                raise ValueError("对侧列名与参数分隔符冲突")
            parsed = quality_core.normalize([converted], headers)[0]
            if parsed != converted:
                raise ValueError("转换后参数不完整")
            rules.append(parsed)
            collect(rule["id"])
        except ValueError as error:
            errors.append(dict(id=rule["id"], why=str(error)))
    if errors:
        return None, [], errors
    target = plan | dict(keys=keys, rules=rules)
    if population:
        target["population"] = population
    if quality_core.prepare(target, headers) != target:
        raise ValueError("对侧不能保留原计划的全部检查口径")
    fields = [dict(source=k, target=mapper.map[k], roles=v) for k, v in roles.items()]
    return target, fields, []


def derive(db, project, origin):
    row, cfg, batch, _ = quality_twins.basis(db, project, origin)
    side = cfg["wire"]["side"]
    peer = "right" if side == "left" else "left"
    wire = json.loads(batch["config"])
    source, _ = quality_wire._binding(batch, wire, peer)
    other, _, _, _ = quality_wire.resolve(db, project, source)
    if other["demo"] != cfg["demo"]:
        raise ValueError("演练材料和项目原件不能互用测试计划")
    materials.require_current(db, project, source, cfg["wire"]["date"])
    plan, fields, errors = translate(wire, side, cfg["plan"], other["headers"])
    book = cfg.get("book")
    if book:
        # A live release is a complete signed plan. Translation is not authority to change it.
        current, template = rulebooks.execution(db, project, book)
        if current != book or quality_core.prepare(template, cfg["headers"]) != cfg["plan"]:
            raise ValueError("发文依据与原测试记录不同，请重新选择生效版本")
        if plan and plan != cfg["plan"]:
            errors.append(
                dict(
                    id="已发布规则",
                    why="对侧字段不同，不能直接改写已发布的规则版本。请核实对侧字段并按原发文另行评审。",
                )
            )
    if errors:
        return row, dict(holds=errors)
    mapped = other | dict(plan=plan, book=book)
    left, right = (cfg, mapped) if side == "left" else (mapped, cfg)
    equivalent, pending = quality_pairing.match(wire, left, right)
    if pending or len(equivalent) != len(cfg["plan"]["rules"]):
        raise ValueError("转换结果无法与本轮逐条双向核对，请重新核实字段对应")
    token = standard_spec.digest(
        ["quality-mirror.v1", project, row["id"], row["sha"], cfg, other, plan, fields]
    )
    meta = dict(
        id=row["id"],
        sha=row["sha"],
        revision=row["revision"],
        run=batch["id"],
        side=side,
        file=cfg["name"],
        fileSha=cfg["sha"],
        token=token,
        fields=fields,
    )
    return row, dict(holds=[], plan=plan, source=source, book=book, mirror=meta, wire=other["wire"])


def draft(service, project, body):
    with service.db() as db:
        db.execute("BEGIN")
        row, result = derive(db, project, body.get("id"))
    if result["holds"]:
        return result
    quality_evidence.path_for(service, row)
    preview = quality_wire.read(service, project, result["source"], preview=True)
    if result["wire"] != preview["wire"]:
        raise ValueError("对侧报文已变化，请重新生成")
    return result | dict(preview=preview)


def bind(db, project, body, cfg):
    pin = body.get("mirror")
    if not isinstance(pin, dict) or set(pin) != {"id", "token"}:
        raise ValueError("请从已完成的测试生成对侧计划")
    _, result = derive(db, project, pin["id"])
    if result["holds"] or result["mirror"]["token"] != pin["token"]:
        raise ValueError("对侧计划或原件依据已变化，请重新生成")
    if "scopeRetry" in body:
        if not quality_wire.compatible(
            {"wire": result["wire"], "sha": materials.get(db, project, result["source"]["id"])["sha"]}, cfg
        ):
            raise ValueError("请按已退回的对侧报文口径重送材料")
    elif cfg["source"] != result["source"] or cfg.get("wire") != result["wire"]:
        raise ValueError("须保留同一批次的对侧报文原件及解析设置")
    if "book" in body or quality_core.prepare(body.get("plan"), cfg["headers"]) != result["plan"]:
        raise ValueError("按对侧计划测试时须保留原规则、范围、业务键和发文版本")
    cfg["plan"] = result["plan"]
    cfg["mirror"] = result["mirror"]
    if result["book"]:
        cfg["book"] = result["book"]
