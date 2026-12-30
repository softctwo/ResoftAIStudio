"""Preflight and execute a report-cell comparison using the regular batch ledger."""

from __future__ import annotations

from contextlib import contextmanager
import io
import json
import re

from . import batch_filing, batches, grid_example, grid_sheet, materials, reconciliation as rec
from .standard_spec import digest
from .workbench import checked

GROUPS = ["机构号", "报表号", "行码", "列码", "币种"]
MARKERS = {"org": "机构号", "report": "报表号", "currency": "币种", "date": "报送日期", "unit": "金额单位"}


def _object(v):
    if not isinstance(v, dict):
        raise ValueError("请配置两侧表样")
    return v


def inspect(service, project, body):
    source = _object(body.get("source"))
    with service.db() as db:
        doc = materials.get(db, project, source.get("id"))
    data = grid_sheet.load(service, project, doc, source)
    rows = data["rows"]
    options = grid_sheet.suggest(data)
    top = grid_sheet.excel._position(options[0]["layout"]["area"].split(":")[0])[0] if options else 20
    markers = grid_sheet.markers(data, top)
    a = body.get("start", 1)
    c = body.get("col", 1)
    if type(a) is not int or type(c) is not int or not (1 <= a <= len(rows) and 1 <= c <= len(rows[0])):
        raise ValueError("预览区域超出当前表样")
    return dict(
        id=doc["id"],
        sheet=data["name"],
        sha=doc["sha"],
        height=len(rows),
        width=len(rows[0]),
        markers=markers,
        options=options,
        merges=len(data["merges"]),
        start=a,
        col=c,
        rows=[[cell[:180] for cell in row[c - 1 : c + 19]] for row in rows[a - 1 : a + 39]],
    )


def _prepare(db, project, body):
    parent = checked(body.get("parent", ""), 40)
    if parent:
        prior = batches._run(db, project, parent, True)
        batches._latest(db, prior)
        base = json.loads(prior["config"])
        grid = base.get("grid")
        if not grid:
            raise ValueError("请选择报表表样批次复测")
        cfg = rec.configure(db, project, base | {"left": _object(body.get("left"))})
        batch_filing.inherit(cfg, base)
        if cfg["left"]["sheet"] != base["left"]["sheet"]:
            raise ValueError("复测已锁定工作表名称")
        defs = {k: grid[k] for k in ("report", "org", "currency", "layouts")}
        submit = dict(parent=parent, left=cfg["left"])
    else:
        raw = _object(body.get("plan"))
        defs = {
            k: rec.required(raw.get(k, ""), 64, f"请填写{MARKERS[k]}") for k in ("org", "report", "currency")
        }
        defs["currency"] = defs["currency"].upper()
        if not re.fullmatch(r"[A-Z]{3}", defs["currency"]):
            raise ValueError("请输入三位币种代码，如 CNY")
        defs["layouts"] = _object(raw.get("layouts"))

        def pair(field):
            return dict.fromkeys(rec.SIDES, field)

        cfg = rec.configure(
            db,
            project,
            dict(
                name=raw.get("name"),
                scheme=raw.get("scheme"),
                date=raw.get("date"),
                units=raw.get("units"),
                mode="total",
                groups=[pair(f) for f in GROUPS],
                value=pair("金额"),
                left=raw.get("left"),
                right=raw.get("right"),
                tolerance=raw.get("tolerance", "0"),
                groupTolerance=raw.get("tolerance", "0"),
            ),
        )
        batch_filing.copy_fields(cfg, raw)
        submit = dict(config=cfg)
    if cfg["sameSource"]:
        raise ValueError("请使用独立的两份表样或不同工作表")
    docs = batches._docs(db, project, cfg)
    if parent and materials.get(db, project, base["left"]["id"])["sha"] == docs["left"]["sha"]:
        raise ValueError("复测文件内容与上一版相同")
    demo = [materials.is_exercise(db, project, docs[s]["sha"]) for s in rec.SIDES]
    if demo[0] != demo[1] or (parent and bool(prior["demo"]) != demo[0]):
        raise ValueError("请分开处理演练材料和项目材料")
    return cfg, defs, docs, submit, grid if parent else None, demo[0]


def _quality(data, cells):
    counts = dict(invalid=0, empty=0)
    for i, j, _, _ in cells.values():
        if data["percent"].get(i, 0) & (1 << j):
            raise ValueError(f"{grid_sheet.ref(i, j)} 是百分比格式，不能作为金额取值")
        val = checked(data["rows"][i - 1][j - 1], 512)
        if rec.numeric(val) is None:
            counts["invalid"] += 1
            if not val:
                counts["empty"] += 1
    return counts


def _side(service, project, doc, cfg, defs, side):
    data = grid_sheet.load(service, project, doc, cfg[side])
    spec, cells, top = grid_sheet.extract(data, defs["layouts"].get(side))
    markers = grid_sheet.markers(data, top)
    for key, marker in markers.items():
        if marker["multiple"]:
            raise ValueError(f"表头出现多个{MARKERS[key]}，请拆分后核对")
        value = cfg["date"] if key == "date" else cfg["units"][side] if key == "unit" else defs[key]
        if marker["value"] != value:
            raise ValueError(
                f"{marker['cell']} 标明{MARKERS[key]}为 {marker['value']}，与声明的 {value} 不符"
            )
    info = dict(
        sha=doc["sha"],
        count=len(cells),
        markers=markers,
        outside=grid_sheet.adjacent(data, spec),
        **_quality(data, cells),
        scope=digest(sorted(cells)),
        titles=digest(sorted([list(k) + list(v[2:]) for k, v in cells.items()])),
    )
    return spec, info, cells, data


def _sample(cells, data, key):
    if key not in cells:
        return None
    i, j, a, b = cells[key]
    raw = data["rows"][i - 1][j - 1].strip()
    return dict(
        addr=grid_sheet.ref(i, j),
        label=" / ".join(s for s in (a, b) if s),
        raw=raw,
        valid=rec.numeric(raw) is not None,
    )


def _preflight(service, project, body):
    with service.db() as db:
        cfg, defs, docs, submit, prior, demo = _prepare(db, project, body)
    roles = {}
    tables = {}
    layouts = {}
    sources = {}
    for side in rec.SIDES:
        try:
            layouts[side], sources[side], roles[side], tables[side] = _side(
                service, project, docs[side], cfg, defs, side
            )
        except ValueError as exc:
            raise ValueError(rec.NAMES[side] + "表样 · " + str(exc)) from None
    if prior:
        if any(prior["sources"]["left"][k] != sources["left"][k] for k in ("scope", "titles")):
            raise ValueError("本次报表指标编码或名称范围已变化，请恢复原口径或复用表样新建批次")
        if prior["sources"]["right"] != sources["right"]:
            raise ValueError("原基准表样取值范围已变化")
    left, right = roles["left"], roles["right"]
    common = left.keys() & right.keys()
    if not common:
        raise ValueError("没有共同的行列编码，请核对两侧轴向和前导零，或改用逐格定位")

    def point(k):
        return dict(row=k[0], col=k[1], **{s: _sample(roles[s], tables[s], k) for s in rec.SIDES})

    def mismatch(key):
        return key in common and left[key][2:] != right[key][2:]

    only = [len(x) - len(common) for x in (left, right)]
    changed = sum(mismatch(k) for k in common)
    blankTitle = sum(
        not all(v[2:]) if layouts[s]["kind"] == "area" else not v[2]
        for s in rec.SIDES
        for v in roles[s].values()
    )
    review = bool(
        changed
        or any(only)
        or blankTitle
        or any(layouts[s]["kind"] == "pins" or sources[s]["outside"] for s in rec.SIDES)
    )
    summary = dict(
        matched=len(common),
        leftOnly=only[0],
        rightOnly=only[1],
        renamed=changed,
        untitled=blankTitle,
        moved=sum(left[k][:2] != right[k][:2] for k in common),
        needsNote=review,
    )
    grid = defs | dict(layouts=layouts, sources=sources, summary=summary)
    stamp = digest([project, body.get("parent", ""), cfg, grid, demo])
    # Sort cases that require human inspection ahead of the normal spot checks.
    ranked = [[], [], [], []]
    for k in sorted(left.keys() | right.keys()):
        p = point(k)
        problem = (
            0
            if not p["left"] or not p["right"]
            else 1
            if mismatch(k)
            else 2
            if not p["left"]["valid"] or not p["right"]["valid"]
            else 3
        )
        if len(ranked[problem]) < 16:
            ranked[problem].append(p | dict(status=["单侧", "名称不同", "金额无效", "已对齐"][problem]))
    preview = dict(
        stamp=stamp,
        demo=demo,
        summary=summary,
        sources=sources,
        sample=[p for group in ranked for p in group][:40],
    )
    return preview, grid, submit


@contextmanager
def table(dest, service, project, doc, cfg, side):
    """Re-read bytes, projection and location evidence together inside the batch worker."""
    grid = cfg["grid"]
    layout, info, cells, data = _side(service, project, doc, cfg, grid, side)
    if grid["sources"][side] != info or grid["layouts"][side] != layout:
        raise ValueError("报表取值口径或文件变化，请重新预检")
    name = data["name"]
    index = int(side == "right")
    dest.execute(
        "CREATE TABLE IF NOT EXISTS grid_refs (side INTEGER,k TEXT,addr TEXT,title TEXT,PRIMARY KEY(side,k)) WITHOUT ROWID"
    )

    def business(k):
        return [grid["org"], grid["report"], *k, grid["currency"]]

    def refs():
        for k, (i, j, ln, cn) in cells.items():
            yield (
                index,
                rec.dump(business(k)),
                name + "!" + grid_sheet.ref(i, j),
                " / ".join(t for t in (ln, cn) if t),
            )

    dest.executemany("INSERT INTO grid_refs VALUES(?,?,?,?)", refs())

    def records():
        for idx, (k, (i, j, _, _)) in enumerate(cells.items(), 1):
            yield idx, [*business(k), data["rows"][i - 1][j - 1]]

    yield [*GROUPS, "金额"], records()


def handle(service, project, body, op):
    if op in (
        "gridAxis",
        "gridAxisRun",
        "gridAxisFile",
        "gridAxisArchiveFile",
        "gridAxisList",
        "gridAxisRecord",
        "gridAxisSave",
        "gridAxisRecall",
    ):
        from . import grid_axis

        return grid_axis.handle(service, project, body, op)
    if op in ("gridMembers", "gridSample", "gridExplain", "gridContributions"):
        from . import grid_breakdown

        return grid_breakdown.handle(service, project, body, op)
    if op == "gridTrace":
        return trace(service, project, body)
    if op == "gridInspect":
        return inspect(service, project, body)
    if op == "gridDemo":

        def save(stage):
            content = grid_example.example(stage)
            name = ["历史留档", "初始化", "整改后"][stage]
            return materials.store(
                service, project, f"表样演练-{name}.xlsx", len(content), io.BytesIO(content)
            )

        if body.get("repair") is True:
            return dict(left=save(2))
        return dict(left=save(1), right=save(0))
    if op not in {"gridCheck", "gridSubmit"}:
        raise ValueError("未知表样操作")
    preview, grid, submit = _preflight(service, project, body)
    if op == "gridCheck":
        return preview
    if body.get("confirmed") is not True or body.get("stamp") != preview["stamp"]:
        raise ValueError("请重新预检并确认实际取值范围与金额单位")
    note = checked(body.get("note", ""), 600)
    if grid["summary"]["needsNote"] and len(note) < 8:
        raise ValueError(
            "存在单侧指标、名称变化、无标题、逐格取值或范围外相邻编码，请补充至少 8 字的核对依据"
        )
    return batches.submit(
        service,
        project,
        submit | dict(actor=body.get("actor")),
        grid=grid | dict(stamp=preview["stamp"], note=note),
    )


def trace(service, project, body):
    from . import batch_queries

    k = checked(body.get("k"), 4000)
    with service.db() as db:
        run = batches._run(db, project, body.get("id"), True)
        cfg = json.loads(run["config"])
        grid = cfg.get("grid")
        if not grid:
            raise ValueError("请选择表样比对批次")
        docs = batches._docs(db, project, cfg)
    path = batches.verify_result(service, project, run)
    with batch_queries.reader(path) as db:
        facts = {
            r["side"]: dict(r)
            for r in db.execute(
                "SELECT side,raw,addr,amount FROM raw JOIN grid_refs USING(side,k) WHERE k=?", (k,)
            )
        }
    if not facts:
        raise ValueError("本版找不到所选指标")
    out = {}
    key = tuple(json.loads(k)[2:4])
    for i, side in enumerate(rec.SIDES):
        if i not in facts:
            out[side] = None
            continue
        doc = docs[side]
        spec, info, cells, data = _side(service, project, doc, cfg, grid, side)
        if info != grid["sources"][side] or key not in cells:
            raise ValueError("工作表或编码已变化")
        view = grid_sheet.excerpt(data, spec, cells[key])
        r, c, _, _ = cells[key]
        value = data["rows"][r - 1][c - 1].strip()
        if facts[i]["addr"] != data["name"] + "!" + view["addr"] or value != facts[i]["raw"]:
            raise ValueError("取值位置或原始金额与核对证据不符")
        out[side] = view | dict(
            sha=doc["sha"], name=doc["name"], raw=value, unit=cfg["units"][side], amount=facts[i]["amount"]
        )
    return out
