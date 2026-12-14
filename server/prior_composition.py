"""Portable evidence for a whole accepted multi-system scene, reconstructed from receiving metadata only."""

from __future__ import annotations
import re

from . import agent_discover as discovery, agent_fields, customer, prior_contract as base
from . import compose_contract as cc, standard_spec as spec
from .reconciliation import required

MODEL = "assembly-v1"


def outline(book, scene):
    if scene not in book.combinations:
        return []
    return [
        dict(alias=r[1], system=r[2], table=r[3], role=r[4]) for _, r in book.combinations[scene][cc.LANES]
    ]


def products(db, project, main, tags, items):
    """Require a unique, authorized dictionary version for each named upstream system."""
    if not isinstance(items, list) or len(items) >= cc.LIMIT:
        raise ValueError("请逐个登记组合来源的产品与版本，同一系统只登记一次")
    by_system = {}
    for i, r in enumerate([dict(asset=main, **tags), *items]):
        if not isinstance(r, dict):
            raise ValueError("请核实每路字典及产品版本")
        k = required(r.get("asset", ""), 40, "缺少来源的字典版本")
        source = customer.version(db, project, k)
        key = source["system_key"]
        if key in by_system:
            raise ValueError("同一系统不能登记多次或混用字典版本")
        pin = (
            tags
            if not i
            else base.tags(
                db, dict(product=r.get("product", ""), edition=r.get("edition", ""), topic=tags["topic"])
            )
        )
        by_system[key] = dict(
            asset=k,
            system=source["system"],
            version=source["version"],
            digest=source["digest"],
            product=pin["product"],
            edition=pin["edition"],
        )
    return by_system


def dependencies(items, asset):
    return sorted(
        ({k: v[k] for k in ("asset", "product", "edition")} for v in items.values() if v["asset"] != asset),
        key=lambda x: x["asset"],
    )


def index(cols):
    if not cols or len(cols) > 4096 or len({c["field"].casefold() for c in cols}) != len(cols):
        raise ValueError("字典中缺少同名表、字段名不唯一或列数超限")
    if not 1 <= sum(c["key"] == "Y" for c in cols) <= 8:
        raise ValueError("每路字典需有 1 至 8 列可核实的主键")
    return {c["field"].casefold(): c for c in cols}


def token(col):
    return base.digest(col, False)


def mark(pin, table, cols):
    catalog = spec.digest([pin["product"], pin["edition"], table])
    keys = sorted(token(c) for c in cols if c["key"] == "Y")
    return dict(
        product=spec.digest(pin["product"]),
        edition=spec.digest([pin["product"], pin["edition"]]),
        catalog=catalog,
        grain=spec.digest([catalog, keys]),
    )


def day(where, cols):
    # Customer literals, lists of branches, abbreviations and arbitrary predicates are never shared.
    if not where:
        return {}
    m = re.fullmatch(r"\s*([\w$#]+)\s*=\s*:(date|day8)\s*", where, re.IGNORECASE)
    if not m or m[1].casefold() not in cols:
        raise ValueError(
            "含固定值或非标准条件。组合验收参考只接受全量、单列等于 :date 或 :day8，请保留原项目口径"
        )
    return dict(column=token(cols[m[1].casefold()]), period=m[2].lower())


def payload(db, project, book, tid, scene, asset, tags, system_tags):
    design = book.scene(scene).require()
    if book.scenes[scene][1][1] != tid or not design.composition:
        raise ValueError("请选取已验收的目标表和完整组合场景")
    pins = products(db, project, asset, tags, system_tags)
    main = design.sources[0]
    if (
        main["role"] != "主表"
        or main["system"].casefold() not in pins
        or pins[main["system"].casefold()]["asset"] != asset
    ):
        raise ValueError("主表字典与场景的出数系统不符")
    if set(pins) != {s["system"].casefold() for s in design.sources}:
        raise ValueError("需且仅需为全部取数系统登记产品代号、版本和字典")
    targets = discovery.inputs(book, tid)
    if len({t["field"].casefold() for t in targets}) != len(targets):
        raise ValueError("目标物理列不唯一")
    if not any(t["key"] == "Y" for t in targets):
        raise ValueError("缺少目标主键")
    labels = {t["id"]: t for t in targets}
    catalogs = []
    look = []
    private = []
    details = [s for s in design.sources if s["role"] == "明细"]
    groups = {s["group"].casefold() for s in details}
    if not details or len(groups) != 1:
        raise ValueError("组合验收参考需要至少一路明细，流水采用同一跨源防重组或各自编号")
    unique = "单路" if len(details) == 1 else "独立编号" if "" in groups else "全局唯一"
    for i, s in enumerate(design.sources):
        pin = pins[s["system"].casefold()]
        table = s["physical"]
        cols = agent_fields.metadata(db, {"asset": pin["asset"], "table": table})
        lookup = index(cols)
        look.append(lookup)

        def column(key, at=i):
            c = look[at].get(key.casefold())
            if not c:
                raise ValueError(f"{s['system']} {table} 字典中未找到 {key}")
            return c

        def hashed(names, at=i):
            return [token(column(k, at)) for k in names]

        for name in s["fields"]:
            c = column(name)
            declared = book.sources.get((s["system"].casefold(), table.casefold(), name.casefold()))
            if not declared or [declared[2], declared[3], declared[4], declared[8]] != [
                c["field"],
                c["name"],
                c["type"],
                c["nullable"],
            ]:
                raise ValueError(
                    f"{s['system']} {table}.{name} 的目录与验收字典不符，请核对列名、含义、类型和可空性"
                )
        identity = hashed(s["identity"])
        left, right = hashed(s["left"], 0), hashed(s["right"])
        if s["role"] == "明细":
            if set(identity) != {token(c) for c in cols if c["key"] == "Y"} or set(left) != {
                token(c) for c in look[0].values() if c["key"] == "Y"
            }:
                raise ValueError("明细唯一键或汇总粒度与验收字典的完整主键不符")
        if s["role"] == "属性" and set(right) != {token(c) for c in cols if c["key"] == "Y"}:
            raise ValueError("属性关联需要按来源字典的完整主键匹配")
        entry = mark(pin, table, cols) | dict(
            role=s["role"],
            join=sorted([a, b] for a, b in zip(left, right, strict=True)),
            identity=identity,
            day=day(s["condition"], lookup),
            missing=s["missing"],
            extra=s["extra"],
        )
        if any(c["grain"] == entry["grain"] for c in catalogs):
            raise ValueError("同一产品版本下存在无法区分的同名表和主键，不能跨项目共享")
        catalogs.append(entry)
        private.append(
            dict(
                **pin,
                role=s["role"],
                table=table,
                alias=s["table"],
                join=s["join"],
                identity=s["identity"],
                condition=s["condition"],
                missing=s["missing"],
                extra=s["extra"],
            )
        )
    by_source = {(s["system"].casefold(), s["physical"].casefold()): i for i, s in enumerate(design.sources)}
    fields = []
    uses = []
    plans = []
    for n, r in book.links[scene]:
        fid = r[1]
        t = labels[fid]
        f = next(v for v in design.plan.fields if v.target.casefold() == t["field"].casefold())
        goal = base.digest(t, True)
        if not f.parts:
            i = by_source.get((r[2].casefold(), r[3].casefold()))
            c = look[i].get(r[4].casefold()) if i is not None else None
            if not c or any(r[6:8]) or not base.compatible(t, c, r[5]):
                if t["key"] == "Y":
                    raise ValueError("复用要求所有目标主键均有可核实的取法")
                continue
            uses.append(dict(goal=goal, lane=i, origin=token(c), rule=r[5]))
            fields.append(
                dict(
                    row=n,
                    field=t["field"],
                    label=t["name"],
                    line=c["line"],
                    source=private[i]["alias"] + "." + c["field"],
                    rule=r[5],
                )
            )
            continue
        terms = []
        summary = []
        for part in f.parts:
            i = part["lane"]
            if (
                catalogs[i]["role"] != "明细"
                or part["op"] not in ("求和", "计数")
                or any(v["lane"] == i for v in terms)
                or len(terms) >= 16
            ):
                raise ValueError("只可复用每个目标每路一项、至多 16 路独立明细的求和或计数")
            c = look[i].get(part["column"].casefold())
            origin = token(c) if c else ""
            way = "加" if part["sign"] == 1 else "减"
            if part["op"] == "求和" and (
                not c
                or discovery.unit(c["field"], c["name"]) != part["unit"]
                or discovery.unit(t["field"], t["name"]) != part["targetUnit"]
            ):
                raise ValueError("金额单位需同时得到字典定义和字段组成支持")
            terms.append(
                dict(
                    lane=i,
                    origin=origin,
                    op=part["op"],
                    direction=way,
                    unit=part["unit"],
                    dest=part["targetUnit"],
                )
            )
            summary.append(
                f"{way} {private[i]['alias']}.{part['column'] or '唯一流水'} {part['unit']}→{part['targetUnit']}"
            )
        plans.append(dict(goal=goal, terms=terms))
        fields.append(
            dict(
                row=n, field=t["field"], label=t["name"], line=0, source=" / ".join(summary), rule="组合取值"
            )
        )
    if not plans or sum(len(p["terms"]) for p in plans) > 256:
        raise ValueError("请核对字段组成，验收参考限 256 个组成项")
    shape = base.capture(main["physical"], look[0].values(), targets, book.tables[tid][1])
    shared = dict(kind=MODEL, shape=shape, items=uses, lanes=catalogs, plans=plans, duplicates=unique)
    info = dict(
        system=main["system"],
        origin=main["physical"],
        table=book.tables[tid][1],
        label=book.tables[tid][2],
        fields=fields,
        total=len(targets),
        excluded=len(targets) - len(fields),
        condition=any(s["condition"] for s in design.sources),
        version=private[0]["version"],
        digest=private[0]["digest"],
        lanes=private,
        duplicates=unique,
    )
    return shared, info, dependencies(pins, asset)
