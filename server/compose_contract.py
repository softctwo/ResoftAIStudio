"""Resolve opt-in Mapping sheets without ever treating workbook text as SQL."""

from __future__ import annotations

from collections import defaultdict
import re
from types import SimpleNamespace

from . import etl_runtime, mapping_engine as engine, mapping_rules, volume_limits

LANES = "取数来源"
TERMS = "字段组成"
COMPOSE = "组合取值"
LAYOUT = {
    LANES: "场景ID 来源ID 源系统 源表 角色 主表关联键 来源关联键 流水唯一键 过滤条件 未命中处理 选外处理 跨源防重组 核实依据",
    TERMS: "场景ID 字段ID 来源ID 源字段 计算方式 加减方向 来源单位 目标单位 核实依据",
}
UNITS = {"分": -2, "元": 0, "千元": 3, "万元": 4, "亿元": 8, "笔": 0}
ALIAS = re.compile(r"[a-zA-Z][a-zA-Z0-9_]{0,39}")
LIMIT = 24


class Invalid(ValueError):
    def __init__(self, sheet, row, message):
        self.detail = dict(
            sheet=sheet,
            rowNo=row,
            message=message,
            severity="error",
            suggestion="按场景核对来源、业务键和确认依据。缺行按零需要明确约定，金额缺失必须处理。",
        )
        super().__init__(f"{sheet} 第 {row} 行，{message}")


def require(ok, sheet, row, message):
    if not ok:
        raise Invalid(sheet, row, message)


def catalog(book, scenes):
    by_scene = defaultdict(lambda: {name: [] for name in LAYOUT})
    for sheet in book["sheets"]:
        name = sheet["name"]
        if name not in LAYOUT:
            continue
        header = LAYOUT[name].split()
        raw = sheet["rows"]
        if not raw or raw[0][: len(header)] != header or any(v.strip() for v in raw[0][len(header) :]):
            raise ValueError(name + "表头与模板不符，请修复所有列及顺序后检查")
        for i, row in enumerate(raw[1:], 2):
            if not any(v.strip() for v in row):
                continue
            if any(v.strip() for v in row[len(header) :]):
                raise ValueError(f"{name} 第 {i} 行超出模板列数")
            values = [c.strip() for c in row] + [""] * (len(header) - len(row))
            if values[0] not in scenes:
                # A mistyped header/scene must never turn a scoped many-to-one plan into a direct copy.
                raise ValueError(f"{name} 第 {i} 行的场景ID不存在")
            by_scene[values[0]][name].append((i, values))
    return dict(by_scene)


def parse_keys(raw, n):
    try:
        return engine.join_columns(raw)
    except ValueError as e:
        raise Invalid(LANES, n, str(e)) from None


def source_declarations(inputs, condition, date):
    lanes = {}
    physical = {}
    groups = defaultdict(list)
    require(1 <= len(inputs) <= LIMIT, LANES, 1, f"每场需登记 1 至 {LIMIT} 个来源")
    for n, r in inputs:
        _, alias, system, table, role, left, right, identity, clause, missing, extra, group, evidence = r
        name = alias.casefold()

        def check(ok, msg):
            require(ok, LANES, n, msg)

        check(
            ALIAS.fullmatch(alias) and not name.startswith(("sqlite_", "rp_")) and name not in lanes,
            "来源ID 需为未重复的字母开头短代号，不使用 rp_ 或 sqlite_ 前缀",
        )
        check(system and len(system) <= 120 and not re.search(r"[\x00-\x1f]", system), "请填写来源系统")
        check(
            1 <= len(table.split(".")) <= 3 and all(engine._IDENT.fullmatch(c) for c in table.split(".")),
            "源表物理名称无效",
        )
        address = system.casefold(), table.casefold()
        check(address not in physical, "同一系统的同表只登记一次，避免重复计入")
        check(role in ("主表", "属性", "明细"), "角色仅支持主表、属性、明细")
        check(1 <= len(evidence) <= 600, "需记录范围、键及空值处理的核实依据")
        main = role == "主表"
        detail = role == "明细"
        if main:
            check(not any(r[5:12]), "主表仅在取数场景填写过滤条件。主键由目标主键取法给出")
            clause = condition
        else:
            a, b = parse_keys(left, n), parse_keys(right, n)
            check(len(a) == len(b), "主表与来源的关联键应按同一顺序逐列对应")
            check(
                missing in (("拒绝", "留空", "按零") if detail else ("拒绝", "留空")),
                "请明确未命中处理。按零仅用于无明细",
            )
            check(extra in ("拒绝", "登记"), "未关联至主表的选外记录应拒绝或登记")
        if not detail:
            check(not identity and not group, "只有明细可以声明流水唯一键与跨源防重组")
        ids = parse_keys(identity, n) if detail else []
        if group:
            check(len(group) <= 64 and not re.search(r"[\x00-\x1f]", group), "跨源防重组名无效")
            groups[group.casefold()].append((n, len(ids)))
        try:
            where, filters = etl_runtime.predicate(clause, table, date)
        except ValueError as e:
            raise Invalid(LANES, n, str(e)) from None
        lanes[name] = dict(
            key=name,
            table=alias,
            system=system,
            physical=table,
            role=role,
            row=n,
            left=[] if main else a,
            right=[] if main else b,
            identity=ids,
            condition=clause,
            where=where,
            filters=filters,
            missing=missing,
            extra=extra,
            group=group,
            evidence=evidence,
        )
        physical[address] = name
    bases = [lane for lane in lanes.values() if lane["role"] == "主表"]
    require(len(bases) == 1, LANES, 1, "每场必须有且只有一张出数主表")
    for routes in groups.values():
        require(
            len(routes) > 1 and len({x[1] for x in routes}) == 1,
            LANES,
            routes[0][0],
            "跨源防重组至少两路，流水键列数必须一致",
        )
    return [bases[0]] + [s for s in lanes.values() if s["role"] != "主表"], physical


def compile_scene(data, fields, mappings, definitions, scene, day):
    """Compile exclusively from saved workbook cells. Offline runs use the same bounded grammar."""
    lanes, addresses = source_declarations(data[LANES], scene[3], day)
    by_key = {s["key"]: i for i, s in enumerate(lanes)}
    origins = {k: by_key[v] for k, v in addresses.items()}
    needed = [{} for _ in lanes]
    used = set()
    by_target = defaultdict(list)
    metadata = {tuple(v.casefold() for v in definition[:3]): definition for definition in definitions}
    require(len(metadata) == len(definitions), "源字段目录", 1, "同一来源字段有多份定义")

    def need(i, field, tab, n):
        s = lanes[i]
        address = (s["system"].casefold(), s["physical"].casefold(), field.casefold())
        row = metadata.get(address)
        require(
            engine._IDENT.fullmatch(field)
            and row
            and engine._IDENT.fullmatch(row[2])
            and not field.casefold().startswith("__rp_"),
            tab,
            n,
            f"{s['system']} / {s['physical']} 缺少有效字段 {field[:72]}，保留 __rp_ 前缀",
        )
        kind = engine._parse_type(row[4])
        require(kind, tab, n, f"{s['table']}.{field} 缺少支持的源字段类型")
        needed[i].setdefault(field.casefold(), row[2])
        return kind

    for i, s in enumerate(lanes):
        for f in s["left"]:
            need(0, f, LANES, s["row"])
        for f in s["right"] + s["identity"] + s["filters"]:
            need(i, f, LANES, s["row"])
    ids = {fid: t for fid, t in fields}
    terms = []
    seen = set()
    units = {}
    source_units = {}
    require(len(data[TERMS]) <= 256, TERMS, 1, "每场最多 256 项字段组成")
    for n, v in data[TERMS]:
        _, fid, alias, col, op, direction, unit, dest, evidence = v

        def check(ok, msg):
            require(ok, TERMS, n, msg)

        check(fid in ids, "字段ID 未指向当前目标")
        i = by_key.get(alias.casefold())
        check(i is not None, "来源ID 未登记于本场景")
        s = lanes[i]
        check(
            op in (("求和", "计数") if s["role"] == "明细" else ("单值",)),
            "主表与属性按单值取数，明细先求和或计数",
        )
        check(direction in ("加", "减"), "加减方向请填加或减")
        check(evidence and len(evidence) <= 600, "需填写金额口径与单位的确认依据")
        check(
            unit in UNITS and dest in UNITS and (unit == "笔") == (dest == "笔") == (op == "计数"),
            "金额单位仅支持分、元、千元、万元、亿元，计数须用笔",
        )
        check(units.setdefault(fid, dest) == dest, "同一目标字段只能有一种目标单位")
        addr = (i, col.casefold())
        check(source_units.setdefault(addr, unit) == unit, "同一路源字段的单位发生冲突")
        check((fid, addr) not in seen, "同一来源字段不能重复计入同一目标")
        seen.add((fid, addr))
        if op == "计数":
            check(not col, "按唯一流水行计数，无需填写源字段")
            kind = engine._Type("int")
        else:
            kind = need(i, col, TERMS, n)
            check(kind.family in ("int", "decimal"), "请使用已定义数值类型的组成字段")
        check(len(by_target[fid]) < 16, "每个目标字段最多组合 16 项")
        used.add(i)
        term = dict(
            index=len(terms),
            row=n,
            fid=fid,
            lane=i,
            column=col,
            op=op,
            zero=s["missing"] == "按零",
            sign=-1 if direction == "减" else 1,
            unit=unit,
            targetUnit=dest,
            shift=UNITS[unit] - UNITS[dest],
            family=kind.family,
            size=kind.size,
            scale=kind.scale,
            evidence=evidence,
        )
        by_target[fid].append(term)
        terms.append(term)

    # Validate scalar transforms with the established compiler. The temporary placeholder
    # only normalizes source addresses, and is never used as a query or a real source.
    synthetic = []
    origins_by_row = {}
    confirmed = set()
    for fid, system, r in mappings:
        n = r["rowNo"]

        def check(ok, msg):
            require(ok, "字段映射", n, msg)

        check(
            not any(r[k] for k in ("relatedTable", "relatedField", "joinKey", "relatedKey")),
            "组合场景请统一在取数来源声明关联，不能混用行内关联",
        )
        table, col = r["sourceTable"], r["sourceField"]
        t = engine._parse_type(r["targetType"])
        check(t, "请先确认目标字段类型")
        item = r.copy()
        key = f"rp_c{n}"
        if r["rule"] == COMPOSE:
            check(fid in by_target, "组合取值尚无字段组成")
            check(
                not any((system, table, col, r["defaultValue"], r["dictionary"])),
                "组合字段的来源、单位和缺失策略由两张附表控制，请清空单一来源、默认值和字典",
            )
            check(t.family in ("int", "decimal"), "组合金额或笔数的目标必须为数值")
            for term in by_target[fid]:
                term.update(target=r["targetField"], mapping=n)
            item.update(sourceTable="rp_preview", sourceField=key, sourceType=r["targetType"], rule="直取")
            origins_by_row[n] = (None, by_target[fid])
            confirmed.add(fid)
        elif fid in by_target:
            raise Invalid("字段映射", n, "已登记组成项，请将加工逻辑明确设为组合取值")
        elif any((system, table, col)):
            i = origins.get((system.casefold(), table.casefold()))
            check(i is not None, "取数来源未登记该系统和物理表")
            check(lanes[i]["role"] != "明细", "明细必须先汇总，禁止逐行关联")
            need(i, col, "字段映射", n)
            used.add(i)
            item.update(sourceTable="rp_preview", sourceField=key)
            origins_by_row[n] = (i, col)
        synthetic.append(item)
    require(confirmed == set(by_target), TERMS, 1, "有组成项缺少字段映射")
    for i, s in enumerate(lanes):
        require(i in used, LANES, s["row"], "存在未使用的来源。请核对关联角色和取法")
        col_limit = volume_limits.material_cols()
        require(len(needed[i]) <= col_limit, LANES, s["row"], f"每张源表最多 {col_limit} 列")
        s["fields"] = list(needed[i].values())
        s["join"] = [",".join(s["left"]), ",".join(s["right"])] if i else []
    scene_limit = volume_limits.scene_fields()
    require(2 <= len(synthetic) <= scene_limit, LANES, 1, f"每场需映射 2 至 {scene_limit} 项")
    issues, plans = engine._compile(mapping_rules.normalize(synthetic))
    if len(plans) != 1 or issues["summary"]["errorCount"]:
        return None, issues["issues"]
    plan = plans[0]
    names = {}
    joins = {}
    for i, s in enumerate(lanes):
        names[s["key"]] = f"__rp_grain_{i}"
        if i:
            joins[s["key"]] = tuple(s["join"])
    declared = set()
    for f in plan.fields:
        idx, source = origins_by_row.get(f.row, (-1, ""))
        if f.key:
            require(
                idx == 0 and f.op in ("COPY", "DATE8") and not engine.uses_default(f),
                "字段映射",
                f.row,
                "组合场景的主键应来自主表直取或日期转换，不能用汇总或默认值",
            )
            declared.add(source.casefold())
        if idx is None:
            f.op = "COMPOSE"
            f.source = f.origin = ""
            f.parts = source
        elif idx != -1:
            require(
                f.op not in ("CONST", "NULL", "PERIOD", "COALESCE"),
                "字段映射",
                f.row,
                "请清空多余来源或明确受支持的单源规则",
            )
            f.source = source
            f.origin = lanes[idx]["table"]
            f.alias = f"j{idx}" if idx else "s"
    require(declared, LANES, 1, "请声明来自出数主表的目标主键")
    for i, s in enumerate(lanes):
        if s["role"] == "明细":
            require(
                declared.issubset({k.casefold() for k in s["left"]}),
                LANES,
                s["row"],
                "明细汇总粒度必须覆盖全部目标主键对应的主表字段，防止同额分摊至多行",
            )
    plan.base = lanes[0]["key"]
    plan.names = names
    plan.joins = joins
    from . import compose_sql

    spec = dict(lanes=lanes, terms=terms)
    plan.sql = compose_sql.render(plan, spec)
    return SimpleNamespace(
        plan=plan, sources=lanes, where=lanes[0]["where"], sql=plan.sql, composition=spec
    ), issues["issues"]


def for_workbook(book, key, rows):
    data = book.combinations.get(key, {LANES: [], TERMS: []})
    scene = book.scenes[key][1]
    fields = list(book.fields[scene[1]])
    mapped = {i: (row[1], row[2]) for i, row in book.links[key]}
    mappings = [(*mapped[r["rowNo"]], r) for r in rows]
    addresses = {(v[2].casefold(), v[3].casefold()) for _, v in data[LANES]}
    definitions = []
    for addr in sorted(addresses):
        for source in book.by_table.get(addr, []):
            require(
                not book.invalid.get((4, tuple(c.casefold() for c in source[:3]))),
                "源字段目录",
                1,
                "来源字段定义有重复项",
            )
            definitions.append(source)
    contracts = dict(
        data=data,
        fields=[(k, book.fields[scene[1]][k][1][2]) for k in fields],
        mappings=mappings,
        definitions=definitions,
        scene=scene,
        day=book.date,
    )
    result, issues = compile_scene(**contracts)
    if result:
        result.composition["inputs"] = contracts
    return result, issues
