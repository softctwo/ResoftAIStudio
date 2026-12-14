"""Read a single assembled target cell, with exact signed subtotals and paginated source evidence."""

from __future__ import annotations

import io
import json

from . import compose_sql as sql, etl_design, extracts, mapping_excel, materials
from .handover import Download

PAGE = 25
CAP = 12000


def breakdown(conn, design, cfg, row, *, only=None):
    """A missing group has no source line. It never stands in for a missing amount."""
    refs = json.loads(row["refs"])
    values = json.loads(row["payload"])
    entries = []
    cache = {}
    for field, value in zip(design.plan.fields, values, strict=True):
        if not field.parts or only is not None and field.target not in only:
            continue
        raw = []
        parts = []
        for t in field.parts:
            i = t["lane"]
            s = design.sources[i]
            binding = cfg["bindings"][i]
            pointer = refs[i]
            if pointer is None:
                n = 0
                scaled = "0" if t["zero"] else None
                position = None
            else:
                if i not in cache:
                    record = conn.execute(
                        "SELECT amounts FROM rp_totals WHERE lane=? AND anchor=?", (i, pointer)
                    ).fetchone()
                    size = conn.execute(
                        "SELECT COUNT(*) FROM rp_inputs WHERE lane=? AND anchor=?", (i, pointer)
                    ).fetchone()[0]
                    if not record or not size:
                        raise ValueError("组成证据缺少小计或原始行")
                    stash = json.loads(record[0])
                    terms = [a["index"] for a in design.composition["terms"] if a["lane"] == i]
                    cache[i] = {
                        key: (v, size, j) for j, (key, v) in enumerate(zip(terms, stash, strict=True))
                    }
                scaled, n, position = cache[i][t["index"]]
            raw.append(scaled)
            parts.append(
                dict(
                    **t,
                    system=s["system"],
                    physical=s["physical"],
                    alias=s["table"],
                    role=s["role"],
                    keys=s["left"],
                    foreign=s["right"],
                    identity=s["identity"],
                    group=s["group"],
                    where=s["condition"],
                    missing=s["missing"],
                    basis=s["evidence"],
                    name=binding["name"],
                    sha=binding["sha"],
                    columnHeader=next(
                        (v for k, v in binding["columns"].items() if k.casefold() == t["column"].casefold()),
                        "",
                    ),
                    sheet=binding["source"].get("sheet", ""),
                    count=n,
                    subtotal=sql.display(scaled),
                    status="已核算" if n else "无明细按零" if t["zero"] else "未命中留空",
                    offset=position,
                    anchor=pointer,
                )
            )
        calculated = sql.combine(field.target_type.scale or 0, *raw)
        if calculated != value:
            raise ValueError("各路小计未能还原联调结果，请核查版本和证据")
        entries.append(
            dict(
                target=field.target,
                row=field.row,
                unit=parts[0]["targetUnit"],
                value=value,
                parts=parts,
                count=sum(t["count"] for t in parts),
            )
        )
    return entries


def lines(conn, t, limit, offset):
    rows = []
    for line, identity, raw in conn.execute(
        "SELECT line,identity,raw FROM rp_inputs WHERE lane=? AND anchor=? ORDER BY line LIMIT ? OFFSET ?",
        (t["lane"], t["anchor"], limit, offset),
    ):
        v = json.loads(raw)[t["offset"]]
        scaled = sql.amount(v, t["shift"], t["sign"])
        rows.append(dict(line=line, keys=json.loads(identity), raw=v, amount=sql.display(scaled)))
    return rows


def workbook(conn, meta, cell):
    if cell["count"] > CAP:
        raise ValueError("当前字段超过 12,000 项贡献，请分页核实或按业务范围拆分")
    cover = [
        ["项目内部核实", "证据"],
        ["工作簿版本", str(meta["version"])],
        ["报送日", meta["date"]],
        ["目标表", meta["table"]],
        ["场景", meta["scene"]],
        ["比对批次" if meta.get("replay") else "联调编号", meta["run"]],
        ["演练", "是" if meta["demo"] else "未识别为演练"],
        ["主表原行", str(meta["line"])],
        *[[name, value] for name, value in zip(meta["keyNames"], meta["key"], strict=True)],
        ["目标字段", cell["target"]],
        ["字段映射行", str(cell["row"])],
        ["目标单位", cell["unit"]],
        ["计算结果", cell["value"] if cell["value"] is not None else "留空"],
        ["工作簿摘要", meta["digest"]],
        ["回放摘要" if meta.get("replay") else "联调证据摘要", meta["sha"]],
    ]
    if meta.get("replay"):
        cover.extend(
            [
                ["调查项", meta["subject"]],
                ["取数凭据", meta["basis"]],
                ["关联版对应", meta["linkedSide"] or "未指定"],
                ["用途", "仅说明指定快照与版本的模拟结果，需独立核对实际运行记录。"],
            ]
        )
    roll = [
        [
            "字段组成行",
            "系统",
            "源表",
            "来源ID",
            "计算方式",
            "源字段",
            "源单位",
            "方向",
            "目标单位",
            "行数",
            "小计",
            "处理",
            "主表关联键",
            "来源关联键",
            "流水唯一键",
            "跨源防重组",
            "条件",
            "来源依据",
            "分项依据",
            "原件",
            "工作表",
            "绑定列",
            "原件摘要",
        ]
    ]
    key_headers = list(dict.fromkeys(k for t in cell["parts"] for k in (t["identity"] or t["foreign"])))
    receipts = [
        [
            "来源ID",
            "原件行号",
            "原始取值或计数",
            "来源单位",
            "折算及方向后",
            "目标单位",
            "字段组成行",
            *key_headers,
        ]
    ]
    for t in cell["parts"]:
        roll.append(
            [
                str(t["row"]),
                t["system"],
                t["physical"],
                t["alias"],
                t["op"],
                t["column"],
                t["unit"],
                "加" if t["sign"] > 0 else "减",
                t["targetUnit"],
                str(t["count"]),
                t["subtotal"] or "",
                t["status"],
                ",".join(t["keys"]),
                ",".join(t["foreign"]),
                ",".join(t["identity"]),
                t["group"],
                t["where"],
                t["basis"],
                t["evidence"],
                t["name"],
                str(t["sheet"] or ""),
                t["columnHeader"],
                t["sha"],
            ]
        )
        rows = lines(conn, t, CAP, 0)
        if len(rows) != t["count"]:
            raise ValueError("分项条数与已登记记录不符")
        total = 0
        for v in rows:
            total += int(sql.amount(v["raw"], t["shift"], t["sign"]))
            keys = dict(zip(t["identity"] or t["foreign"], v["keys"], strict=True))
            receipts.append(
                [
                    t["alias"],
                    str(v["line"]),
                    v["raw"],
                    t["unit"],
                    v["amount"],
                    t["targetUnit"],
                    str(t["row"]),
                    *[keys.get(k, "") for k in key_headers],
                ]
            )
        if rows and sql.display(total) != t["subtotal"]:
            raise ValueError("逐笔计算与小计不符")
    data = mapping_excel.write_workbook(
        [
            dict(name=k, rows=v, headerRow=1, freeze="B2")
            for k, v in (("复算范围", cover), ("来源小计", roll), ("逐笔贡献", receipts))
        ]
    )
    return Download(
        io.BytesIO(data),
        len(data),
        f"RegPilot-Parts-{meta['run'][:10]}-{meta['record']}-{cell['row']}.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def handle(service, project, body, op):
    n = body.get("record")
    page = body.get("page", 1)
    if not all(type(x) is int and 1 <= x <= 1000000 for x in (n, page)):
        raise ValueError("请选择有效的输出序号与页码")
    with service.db() as db:
        run = extracts._get(db, project, body.get("id"))
        cfg = json.loads(run["config"])
        if run["state"] != "ready" or not cfg.get("combined"):
            raise ValueError("仅可读取本项目已通过的组合联调证据")
        docs = [materials.get(db, project, b["source"]["id"]) for b in cfg["bindings"]]
    book = etl_design.Workbook.load(service, project, cfg, hints=False)
    design = book.scene(cfg["scene"]).require()
    if not design.composition or book.digest != cfg["digest"] or extracts._sql(design) != cfg["sql"]:
        raise ValueError("请核实联调工作簿、目标字段及版本")
    with extracts.evidence(service, project, run) as conn:
        row = conn.execute("SELECT * FROM records WHERE n=?", (n,)).fetchone()
        if not row:
            raise ValueError("联调结果不存在所选行")
        cells = breakdown(conn, design, cfg, row)
        match = body.get("target")
        cell = (
            next((c for c in cells if c["target"] == match), None) if match else (cells[0] if cells else None)
        )
        if not cell:
            raise ValueError("请选择有效的组合目标字段")
        meta = dict(
            run=run["id"],
            version=book.version,
            date=cfg["date"],
            scene=cfg["scene"],
            digest=book.digest,
            table=cfg["target"],
            sha=run["sha"],
            demo=cfg["demo"],
            keyNames=[f.target for f in design.plan.fields if f.key],
            record=n,
            line=row["line"],
            key=json.loads(row["business_key"]),
        )
        for doc, b in zip(docs, cfg["bindings"], strict=True):
            if doc["sha"] != b["sha"]:
                raise ValueError("组成原件登记不符")
            materials.verify(service, project, doc)
        if op == "composeFile":
            return workbook(conn, meta, cell)
        part = body.get("part", 0)
        if type(part) is not int or not 0 <= part < len(cell["parts"]):
            raise ValueError("请选择有效的组成项")
        t = cell["parts"][part]
        size = t["count"]
        if page > max(1, (size + PAGE - 1) // PAGE):
            raise ValueError("当前分项页码无效")
        return dict(
            **meta,
            cell=cell,
            targets=[c["target"] for c in cells],
            part=part,
            page=page,
            size=PAGE,
            rows=lines(conn, t, PAGE, (page - 1) * PAGE),
        )
