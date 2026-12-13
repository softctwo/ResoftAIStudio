"""Classify each raw detail value once and reconcile disjoint indicators in one column."""

from collections import Counter, defaultdict
from decimal import Decimal, localcontext
from functools import lru_cache
import json
from . import (
    batches,
    batch_queries,
    grid_breakdown as single,
    grid_members as groups,
    grid_history,
    mapping_excel,
    standards,
    reconciliation as rec,
)
from .standard_spec import digest
from .workbench import checked

MAX_ROWS = 512
MAX_CODES = 1000
TOTAL = ("小计", "合计", "总计", "总额", "其中", "汇总")


def metrics(service, project, row, cell):
    path = batches.result(service, project, row["id"])
    items = []
    with batch_queries.reader(path) as db:
        for r in db.execute("""SELECT t.k,t.lv,t.rv,l.title lt,r.title rt,l.addr la,r.addr ra
        FROM results t LEFT JOIN grid_refs l ON l.side=0 AND l.k=t.k LEFT JOIN grid_refs r ON r.side=1 AND r.k=t.k
        WHERE t.reason<>'已移除' ORDER BY t.k"""):
            key = json.loads(r["k"])
            if key[3] != cell["key"][3]:
                continue
            if key[:2] != cell["key"][:2] or key[-1] != cell["key"][-1]:
                raise ValueError("所选列含有其他机构、报表或币种")
            if len(items) >= MAX_ROWS:
                raise ValueError("本列超过 512 个指标，请分区后核对或使用逐格复算")
            names = [(r[k] or "").split(" / ")[0] for k in ("lt", "rt")]
            reason = ""
            if r["lv"] is None or r["rv"] is None:
                reason = "缺项或金额无效"
            elif any(s in name for name in names for s in TOTAL):
                reason = "合计或交叉口径，另行核对"
            items.append(
                dict(
                    code=key[2],
                    k=r["k"],
                    titles=names,
                    captions=[r["lt"], r["rt"]],
                    addresses=[r["la"], r["ra"]],
                    left=r["lv"],
                    right=r["rv"],
                    hold=reason,
                )
            )
    return items


def proposal(value, cells):
    norm = value.strip().casefold()
    if norm != value.casefold():
        return "", "原值含首尾空白，请核实"
    found = {}
    for m in cells:
        if m["hold"] or m["titles"][0] != m["titles"][1]:
            continue
        title = m["titles"][0].casefold()
        if m["code"] == value:
            found[m["code"]] = "与行编码一致"
        elif title == norm:
            found[m["code"]] = "与指标名称一致"
        elif len(norm) >= 2 and norm in title and not norm.isdigit():
            found[m["code"]] = "名称含该原值"
    if len(found) == 1:
        return next(iter(found.items()))
    return "", "命中多行，需核定" if found else "手工指定"


def profile(path, filters, column, cells, summary):
    idx = int(column[1:])
    col = {"k": "k", "f": "fields", "g": "g"}[column[0]]
    match = groups.matcher(filters)
    read = lru_cache(maxsize=256)(json.loads)
    codes = {}
    counts = [Counter(), Counter()]
    # A duplicated business key on either side blocks all matching records for that key,
    # even if its other appearances have a different classification.
    with batch_queries.reader(path) as db:
        for r in db.execute("""SELECT a.k,a.g,a.fields,a.miss,a.side,a.amount,b.lc,b.rc
        FROM raw a INDEXED BY raw_key CROSS JOIN results b ON a.k=b.k ORDER BY a.k,a.side,a.line"""):
            side = r["side"]
            tally = counts[side]
            tally["rows"] += 1
            ok = match(r)
            if ok is False:
                tally["excluded"] += 1
                continue
            value = read(r[col])[idx]
            if ok is None or not value.strip():
                tally["unknown"] += 1
                continue
            if len(value) > 512 or not value.isprintable():
                raise ValueError("归类原值含不可见字符或超过 512 字，请核对报文原件")
            tally["included"] += 1
            if value not in codes:
                if len(codes) >= MAX_CODES:
                    raise ValueError("归类列超过 1,000 个不同原值，请改选分类字段或缩小范围")
                codes[value] = [Counter(), Counter()]
            item = codes[value][side]
            item["rows"] += 1
            if r["miss"] or r["lc"] > 1 or r["rc"] > 1 or r["amount"] is None:
                item["blocked"] += 1
            else:
                item["amount"] += Decimal(r["amount"])
    sides = []
    for side, c in zip(rec.SIDES, counts, strict=True):
        if c["rows"] != summary["profiles"][side]["rows"]:
            raise ValueError("明细笔数与原批次不符")
        sides.append({k: c[k] for k in ("rows", "included", "excluded", "unknown")})
    rows = []
    for value, items in sorted(codes.items()):
        proposed, hint = proposal(value, cells)
        rows.append(
            dict(
                value=value,
                proposed=proposed,
                hint=hint,
                counts=[x["rows"] for x in items],
                blocked=[x["blocked"] for x in items],
                amounts=[rec.text(x["amount"]) if x["rows"] and not x["blocked"] else None for x in items],
            )
        )
    return rows, sides


def inspect(service, project, body):
    row, cfg = single.sources(service, project, body)
    run, d, _, detail = single.inputs(service, project, row, cfg, body)
    detail["wireSignature"] = grid_history.wire_signature(d)
    plan, filters = groups.criteria(body, d, cfg["grid"])
    if len(plan["filters"]) >= 8:
        raise ValueError("分项归类需保留一列，公共筛选最多七列")
    ident = checked(body.get("axis"), 24)
    column = next((c for c in detail["columns"] if c["id"] == ident), None)
    if not column or ident in filters or column["currency"]:
        raise ValueError("请选择未被公共条件占用的明细分类列")
    cell = single.cell(service, project, body, row, cfg)
    cells = metrics(service, project, row, cell)
    path = batches.verify_result(service, project, run)
    codes, sides = profile(path, filters, ident, cells, json.loads(run["summary"]))
    header = dict(cell=cell, detail=detail, plan=plan, column=column, targets=cells, codes=codes, sides=sides)
    return header | dict(stamp=digest([project, header]))


def allocation(body, view):
    if body.get("stamp") != view["stamp"]:
        raise ValueError("报表、明细或公共条件与上次读取不一致，请重新取值")
    if any(s["unknown"] for s in view["sides"]):
        raise ValueError("存在未能确定机构、币种、公共范围或分类的记录，请补齐后再核算")
    rows = body.get("assign")
    codes = {r["value"] for r in view["codes"]}
    if not isinstance(rows, list) or not rows or len(rows) != len(codes):
        raise ValueError("每个原值都要指定一项或说明排除原因")
    targets = {m["code"] for m in view["targets"] if not m["hold"]}
    seen = set()
    selected = defaultdict(list)
    skipped = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"value", "code", "reason"}:
            raise ValueError("请逐项核实归类")
        value = row["value"]
        code = row["code"]
        if not isinstance(value, str) or value not in codes or value in seen:
            raise ValueError("原值重复或已变化")
        seen.add(value)
        if code == "":
            why = rec.required(row["reason"], 200, "请填写排除原因")
            if len(why) < 4:
                raise ValueError("请逐项填写至少 4 字排除原因")
            skipped[value] = why
        elif not isinstance(code, str) or code not in targets or row["reason"] != "":
            raise ValueError("只能选择本列金额完整、可独立归类的行码")
        else:
            selected[code].append(value)
    if not selected:
        raise ValueError("至少需要核算一项")
    for code, values in selected.items():
        if len(values) > 100 or sum(map(len, values)) > 8192:
            raise ValueError(f"{code} 涉及超过 100 个原值或 8192 字，请先整理分类口径")
    return selected, skipped


def measure(project, view, body):
    selected, excluded = allocation(body, view)
    by_code = {r["value"]: r for r in view["codes"]}
    outcomes = []
    for m in view["targets"]:
        values = sorted(selected.get(m["code"], []))
        obj = m | dict(
            values=values,
            status="另核" if m["hold"] else "未建立对应",
            counts=[0, 0],
            blocked=[0, 0],
            amounts=[None, None],
            initialGap=None,
            priorGap=None,
            net=None,
        )
        outcomes.append(obj)
        if not values:
            continue
        records = [by_code[v] for v in values]
        for i in (0, 1):
            for key in ("counts", "blocked"):
                obj[key][i] = sum(r[key][i] for r in records)
        if any(obj["blocked"]):
            obj["status"] = "明细待核"
            continue
        if not all(obj["counts"]):
            obj["status"] = "单侧无明细"
            continue
        left, right = [sum(Decimal(r["amounts"][i]) for r in records if r["counts"][i]) for i in (0, 1)]
        first, last = Decimal(m["left"]) - left, right - Decimal(m["right"])
        status = "两侧偏离" if first and last else "本次偏离" if first else "基准偏离" if last else "两侧对平"
        obj.update(
            amounts=[rec.text(left), rec.text(right)],
            net=rec.text(left - right),
            initialGap=rec.text(first),
            priorGap=rec.text(last),
            status=status,
        )
    mapping = {v: k for k, vs in selected.items() for v in vs}
    stats = Counter(r["status"] for r in outcomes)
    data = dict(
        outcomes=outcomes,
        stats=dict(stats),
        selected=len(selected),
        excluded=excluded,
        mapping=mapping,
        stamp=view["stamp"],
    )
    return data | dict(token=digest([project, data]))


def files(view, out, record=None, parent=None):
    cell = view["cell"]
    detail = view["detail"]
    axis = view["column"]
    key = cell["key"]
    plan = view["plan"]
    fields = {x["id"]: x["left"] + " / " + x["right"] for x in detail["columns"]}
    intro = [
        ["分项复算 · 项目内部", "本列核对依据"],
        ["用途", "各类只归入一个明细分项，禁止将合计与分项重复相加。两侧均按元核实。"],
        ["方向", "本次表内外差为表减明细。基准表内外差为明细减表。明细净差为本次减基准。"],
        ["范围", "无依据时保留未建立对应。空白金额不代表零。明细不足、归属变化与填报差异均需核实。"],
        ["报送日", cell["date"]],
        ["机构、报表、列、币种", " / ".join([key[0], key[1], key[3], key[4]])],
        ["报表批次", cell["id"]],
        ["报表结果摘要", cell["sha"]],
        ["明细批次", detail["id"]],
        ["明细结果摘要", detail["sha"]],
        ["明细分类字段", axis["left"] + " / " + axis["right"]],
        ["机构", fields.get(plan["org"], "整份声明")],
        ["币种", fields.get(plan["currency"], "整份声明")],
        *[
            ["筛选 · " + fields[condition["id"]], json.dumps(condition["values"], ensure_ascii=False)]
            for condition in plan["filters"]
        ],
        ["口径与范围", plan["note"]],
        ["本次核算摘要", out["token"]],
    ]
    if record:
        intro.extend(
            [
                ["归档口径", record["title"]],
                ["归档经办", record["actor"]],
                ["归档摘要", record["digest"]],
                ["范围声明", "由原归档快照生成，未按当前数据重新核算。"],
            ]
        )
        if parent:
            origin = parent["source"]
            intro.extend(
                [
                    ["参考口径", origin["day"] + " · " + origin["title"]],
                    ["参考归档摘要", origin["digest"]],
                    ["可复用且归属一致的原值数", str(parent["same"])],
                ]
            )
    for i, s in enumerate(rec.SIDES):
        side = rec.NAMES[s]
        info = view["sides"][i]
        intro.extend(
            [
                [side + "表样", cell[s]["name"]],
                [side + "表样摘要", cell[s]["sha"]],
                [side + "明细", detail["materials"][s]["name"]],
                [side + "明细摘要", detail["materials"][s]["sha"]],
                [
                    side + "行数",
                    f"共 {info['rows']} · 公共范围排除 {info['excluded']} · 进入归类 {info['included']}",
                ],
            ]
        )
    rows = [
        [
            "行码",
            "列码",
            "本次名称",
            "基准名称",
            "本次原格",
            "基准原格",
            "本次报表",
            "本次明细",
            "基准明细",
            "基准报表",
            "本次表内外差",
            "明细净差",
            "基准表内外差",
            "本次行数",
            "基准行数",
            "本次待核行",
            "基准待核行",
            "结果",
            "另行核对依据",
        ]
    ]
    for item in out["outcomes"]:
        rows.append(
            [
                item["code"],
                key[3],
                *item["titles"],
                *item["addresses"],
                item["left"],
                *item["amounts"],
                item["right"],
                item["initialGap"],
                item["net"],
                item["priorGap"],
                *item["counts"],
                *item["blocked"],
                item["status"],
                item["hold"],
            ]
        )
    codes = [
        [
            "明细原值",
            "本次行数",
            "基准行数",
            "本次金额",
            "基准金额",
            "归入行码",
            "排除原因",
            "初选行码",
            "初选说明",
        ]
    ]
    for r in view["codes"]:
        v = r["value"]
        codes.append(
            [
                v,
                *r["counts"],
                *r["amounts"],
                out["mapping"].get(v, ""),
                out["excluded"].get(v, ""),
                r["proposed"],
                r["hint"],
            ]
        )

    def sheet(name, body, widths, freeze):
        return dict(
            name=name,
            rows=[["" if v is None else str(v) for v in row] for row in body],
            widths=widths,
            headerRow=1,
            freeze=freeze,
        )

    data = mapping_excel.write_workbook(
        [
            sheet("核对范围", intro, [30, 92], "B2"),
            sheet("逐项复算", rows, [14, 14, 30, 30, 24, 24] + [20] * 7 + [15] * 4 + [19, 34], "C2"),
            sheet("归类底稿", codes, [28, 15, 15, 22, 22, 16, 45, 16, 28], "B2"),
        ]
    )
    return standards.download(data, "RegPilot-Indicators-" + out["token"][:12])


def handle(service, project, body, op):
    with localcontext() as ctx:
        ctx.prec = 64
        if op == "gridAxisList":
            row, cfg = single.sources(service, project, body)
            cell = single.cell(service, project, body, row, cfg)
            return grid_history.records(service, project, cell, body.get("q", ""), body.get("offset", 0))
        if op in ("gridAxisRecord", "gridAxisArchiveFile"):
            with service.db() as db:
                record, data = grid_history.read(db, project, body.get("record"))
            if op == "gridAxisArchiveFile":
                standards.confirm(body, record["digest"])
                return files(data["view"], data["outcome"], record, data.get("source"))
            return data | dict(record=record)
        view = inspect(service, project, body)
        if op == "gridAxis":
            return view | dict(history=grid_history.records(service, project, view["cell"]))
        if op == "gridAxisRecall":
            if view["stamp"] != body.get("stamp"):
                raise ValueError("当期口径已改变，请重新读取分类")
            with service.db() as db:
                return grid_history.compare(db, project, body, view)
        if body.get("confirmed") is not True:
            raise ValueError("请确认本列各分项可以独立加总且范围没有重复")
        result = measure(project, view, body)
        if op == "gridAxisRun":
            return result
        if op == "gridAxisSave":
            return grid_history.save(service, project, body, view, result)
        standards.confirm(body, result["token"])
        return files(view, result)
