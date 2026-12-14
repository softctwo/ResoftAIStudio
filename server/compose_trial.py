"""Single-hypothesis trial for one term of an approved composition.

A failed experiment never creates an extract or changes the Mapping. The selected term is
addressed by both its workbook row and its compiled lane in the exact original program.
"""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
import json
from itertools import zip_longest

from . import agent_blend, agent_discover, compose_contract as contract, compose_sql as sql
from . import mapping_engine as engine, reconciliation as rec

LIMIT = 12000


def legs(book, design, f):
    """Offer hypotheses resolved only from this version. Never infer an unstated unit."""
    lanes = design.sources
    terms = design.composition["terms"]
    result = []
    for term in f.parts or []:
        if term["op"] not in ("求和", "单值"):
            continue
        i = term["lane"]
        s = lanes[i]
        old = term["column"]
        address = (s["system"].casefold(), s["physical"].casefold())
        entry = address + (old.casefold(),)
        origin = book.sources[entry]
        active = {v["column"].casefold() for v in f.parts if v["lane"] == i}
        keys = {k.casefold() for k in [*s["identity"], *s["right"], *s["filters"]]}
        if not i:
            keys.update(k.casefold() for r in lanes for k in r["left"])
        rejected = Counter()
        choices = []
        for col in book.by_table[address]:
            name = col[2]
            key = address + (name.casefold(),)
            if key == entry:
                continue
            dtype = engine._parse_type(col[4])
            if not dtype or dtype.family not in ("int", "decimal"):
                continue
            unit = agent_discover.unit(name, col[3])
            if (
                book.invalid.get((4, key))
                or not engine._IDENT.fullmatch(name)
                or name.casefold().startswith("__rp_")
            ):
                rejected["定义待核"] += 1
            elif name.casefold() in keys | active:
                rejected["已计入或属于定位字段"] += 1
            elif unit and unit != term["unit"]:
                rejected["单位不同或冲突"] += 1
            elif agent_blend.NON_ADDITIVE.search(name + "_" + col[3]):
                rejected["非可加金额"] += 1
            else:
                choices.append(
                    dict(
                        field=name,
                        type=col[4],
                        name=col[3],
                        line=book.source_lines[key],
                        action="column",
                        unit=unit,
                    )
                )
        choices.sort(key=lambda v: (not v["unit"], v["line"]))
        # The direction option has the original column name. It cannot be combined with a new column.
        choices.append(
            dict(
                field=old,
                type=origin[4],
                name=origin[3],
                line=book.source_lines[entry],
                action="direction",
                unit=term["unit"],
            )
        )
        direction = "加" if term["sign"] == 1 else "减"
        result.append(
            dict(
                part=term["row"],
                lane=i,
                slot=[x["index"] for x in terms if x["lane"] == i].index(term["index"]),
                alias=s["table"],
                key=s["key"],
                source=old,
                system=s["system"],
                table=s["physical"],
                where=s["condition"] if i else design.where,
                identity=s["identity"],
                missing=s["missing"],
                direction=direction,
                unit=term["unit"],
                targetUnit=term["targetUnit"],
                op=term["op"],
                rule=f"{direction} · {term['op']} · {term['unit']}"
                + (f"转{term['targetUnit']}" if term["targetUnit"] != term["unit"] else ""),
                candidates=choices,
                rejected=dict(rejected),
            )
        )
    return result


def resolve(group, body, unit):
    parts = group.get("components")
    if not parts:
        if body.get("part") is not None:
            raise ValueError("单表试算不能指定字段组成行")
        return group
    part = body.get("part")
    item = next((v for v in parts if type(part) is int and v["part"] == part), None)
    if not item:
        raise ValueError("请核实本次场景及拟试算的字段组成行")
    if item["targetUnit"] != unit:
        raise ValueError("送测金额单位与映射目标不符，请核对批次配置")
    if body.get("unit") != item["unit"]:
        raise ValueError("请按字段组成核实该路原单位")
    return group | item


def recompile(book, scene, original, group, field):
    data = book.combinations[scene]
    before = original.plan
    slot = next((i for i, (row, _) in enumerate(data[contract.TERMS]) if row == group["part"]), None)
    if slot is None:
        raise ValueError("未找到原工作簿字段组成行")
    row, stored = data[contract.TERMS][slot]
    cells = stored.copy()
    if cells[2].casefold() != group["key"] or cells[3] != group["source"]:
        raise ValueError("取数来源或列已变化")
    if field == group["source"]:
        cells[5] = "减" if cells[5] == "加" else "加"
    else:
        cells[3] = field
    data[contract.TERMS][slot] = (row, cells)
    updated = book.scene(scene).require()
    after = updated.plan
    old = original.composition["terms"]
    new = updated.composition["terms"]
    expected = deepcopy(old)
    idx = next(t["index"] for t in old if t["row"] == row)
    if field == group["source"]:
        expected[idx]["sign"] *= -1
    else:
        expected[idx].update(column=field, **{k: new[idx][k] for k in ("family", "size", "scale")})

    def layout(d):
        return [{k: v for k, v in s.items() if k != "fields"} for s in d.sources]

    possible = [
        replace(f, parts=[expected[t["index"]] for t in f.parts])
        if f.parts and f.target == group["target"]
        else f
        for f in before.fields
    ]
    if (
        layout(original) != layout(updated)
        or expected != new
        or possible != after.fields
        or before.joins != after.joins
        or before.names != after.names
        or before.base != after.base
        or expected[idx]["lane"] != group["lane"]
    ):
        raise ValueError("除指定金额列或方向外的组成、范围或键发生变化，已停止试算")
    return updated


def paired(original, trial, table, keys):
    query = {
        "members": "SELECT lane,anchor,line,identity,raw FROM rp_inputs ORDER BY lane,anchor,line",
        "totals": "SELECT lane,anchor,amounts FROM rp_totals ORDER BY lane,anchor",
    }[table]
    for old, new in zip_longest(original.execute(query), trial.execute(query)):
        if old is None or new is None or old[:keys] != new[:keys]:
            raise ValueError("试算改变了分组、流水键、成员原行或顺序")
        yield old, new


def term_delta(old, new, part, slot):
    before, after = json.loads(old[-1]), json.loads(new[-1])
    if old[0] != part:
        if before != after:
            raise ValueError("其他渠道出现变化，试算不成立")
        return None
    a = before.pop(slot)
    b = after.pop(slot)
    if before != after:
        raise ValueError("同一路其他组成项发生变化，试算不成立")
    return a, b


def compare(original, trial, group, field, design, result):
    i = group["lane"]
    slot = group["slot"]
    rule = next(v for v in design.composition["terms"] if v["row"] == group["part"])
    old_sign = 1 if group["direction"] == "加" else -1
    selected = {}
    totals = {}
    included = Counter()
    for r in result["rows"]:
        ref = original.execute("SELECT refs FROM records WHERE n=?", (r["seq"],)).fetchone()
        anchor = json.loads(ref[0])[i]
        r["contribution"] = dict(
            anchor=anchor, prior="0", trial="0", movement="0", members=[], offset="0", changed=0
        )
        r["raw"] = None
        if anchor is not None:
            selected.setdefault(anchor, []).append(r)
        elif group["missing"] != "按零" or Decimal(r["movement"]):
            raise ValueError("缺行策略无法解释当前试算值")
    for old, new in paired(original, trial, "totals", 2):
        if old[-1] == new[-1] and (old[0] != i or old[1] not in selected):
            continue
        values = term_delta(old, new, i, slot)
        if values and old[1] in selected:
            totals[old[1]] = tuple(map(int, values))
    samples = {anchor: [] for anchor in selected}
    aggregate = {k: Counter() for k in selected}
    seen = 0
    size = 0
    for old, new in paired(original, trial, "members", 4):
        if old[0] != i or old[1] not in selected:
            if old[-1] != new[-1] or (old[0] == i and old_sign != rule["sign"]):
                changed = term_delta(old, new, i, slot)
                if changed:
                    a, b = changed
                    included["otherMembersChanged"] += int(Decimal(a) * old_sign != Decimal(b) * rule["sign"])
            continue
        anchor = old[1]
        seen += 1
        a, b = term_delta(old, new, i, slot)
        size += len(old[3].encode()) + len(a) + len(b)
        if seen > LIMIT or size > 1500000:
            raise ValueError("选中项的原行证据超过 12000 行或 1.5 MB，请缩小调查范围")
        before = int(sql.amount(a, rule["shift"], old_sign))
        after = int(sql.amount(b, rule["shift"], rule["sign"]))
        delta = after - before
        sample = dict(
            line=old[2],
            keys=json.loads(old[3]),
            priorRaw=a,
            trialRaw=b,
            prior=sql.display(before),
            trial=sql.display(after),
            movement=sql.display(delta),
        )
        samples[anchor].append(sample)
        aggregate[anchor].update(
            before=before,
            after=after,
            positive=max(delta, 0),
            negative=max(-delta, 0),
            changed=int(bool(delta)),
        )
    covered = 0
    for anchor, targets in selected.items():
        v = aggregate[anchor]
        a, b = v["before"], v["after"]
        if not samples[anchor] or totals.get(anchor) != (a, b):
            raise ValueError("逐行贡献与分组小计不一致，试算不成立")
        offset = min(v["positive"], v["negative"])
        covered += len(samples[anchor]) * len(targets)
        if covered > LIMIT:
            raise ValueError("按选中项展开超过 12000 条贡献，请缩小调查范围")
        for r in targets:
            if Decimal(sql.display(b - a)) * rec.UNITS[rule["targetUnit"]] != Decimal(r["movement"]):
                raise ValueError("单项贡献无法解释输出变动，请核对取数关系")
            r["contribution"].update(
                prior=sql.display(a),
                trial=sql.display(b),
                movement=sql.display(b - a),
                members=samples[anchor],
                offset=sql.display(offset),
                changed=v["changed"],
            )
            r["raw"] = sql.display(b)
            included["offsetGroups"] += int(bool(offset))
    result["component"] = dict(
        row=group["part"],
        source=group["source"],
        alias=group["alias"],
        trial=field,
        unit=group["unit"],
        targetUnit=rule["targetUnit"],
        action="direction" if group["source"] == field else "column",
        priorDirection=group["direction"],
        trialDirection="加" if rule["sign"] == 1 else "减",
        memberCount=seen,
        offsetGroups=included["offsetGroups"],
        otherMembersChanged=included["otherMembersChanged"],
    )
