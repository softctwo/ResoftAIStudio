"""Trace a physical output CSV line to a verified ETL record and its actual bound cells."""

from __future__ import annotations

import json

from . import etl_design, extracts, materials
from .reconciliation import required


def output_record(service, project, doc, line):
    # Some quoted output cells include line breaks. The physical line does not equal n+1.
    path = materials.verify(service, project, doc)
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = materials._csv_records(f, ",")
        _, headers = next(rows)
        for pos, (start, values) in enumerate(rows, 1):
            if start == line:
                return headers, pos, values
            if start > line:
                break
    raise ValueError("该行不是有效的输出记录起始行")


def source_row(service, project, binding, ref, entry, *, full=False, verify_only=False):
    with service.db() as db:
        doc = materials.get(db, project, binding["source"]["id"])
    if doc["sha"] != binding["sha"]:
        raise ValueError("联调输入材料登记不符")
    if verify_only:
        materials.verify(service, project, doc)
        return None
    columns = binding["columns"]
    values = {}
    if ref is not None:
        with materials.table(service, project, doc, binding["source"]) as (headers, rows):
            indices = {n.casefold(): i for i, n in enumerate(headers)}
            for line, raw in rows:
                if line == ref:
                    values = {field: raw[indices[col.casefold()]] for field, col in columns.items()}
                    break
                if line > ref:
                    break
            else:
                raise ValueError("原表缺少对应记录")
        if not values:
            raise ValueError("原表记录起始行与联调证据不一致")
    else:
        materials.verify(service, project, doc)

    def limit(v):
        if full:
            return v
        return v[:600] + ("…" if len(v) > 600 else "") if v is not None else None

    return dict(
        **({k: entry[k] for k in ("system", "physical", "group", "identity")} if "physical" in entry else {}),
        table=entry["table"],
        role=entry["role"],
        name=doc["name"],
        line=ref,
        sheet=binding["source"]["sheet"],
        sha=doc["sha"],
        columns=[dict(field=k, column=v, value=limit(values.get(k))) for k, v in columns.items()],
    )


def trace(service, project, body, *, inspection=None):
    """Only server code can request the unabridged columns of an authorized quality row."""
    line = body.get("line")
    if type(line) is not int or not 2 <= line <= materials.MAX_INPUT:
        raise ValueError("请选择有效的输出文件原行")
    with service.db() as db:
        doc = materials.get(db, project, required(body.get("material"), 40))
        if not doc.get("extractId") and not doc.get("mergeId"):
            raise ValueError("仅支持本项目内联调直接产出的送测材料")
    headers, pos, output = output_record(service, project, doc, line)
    if inspection is not None and (
        headers != inspection["headers"]
        or doc["sha"] != inspection["sha"]
        or dict(zip(headers, output, strict=True)) != inspection["values"]
    ):
        raise ValueError("送测输出与该轮测试的表头、原始行或摘要不一致，请核实证据")
    info = None
    seq = pos
    run_id = doc.get("extractId")
    payload = None
    if doc.get("mergeId"):
        from . import extract_merge

        with service.db() as db:
            merge = extract_merge.get(db, project, doc["mergeId"])
        if merge["state"] != "ready" or merge["output"] != doc["id"]:
            raise ValueError("合并送测记录与材料不匹配")
        with extracts.evidence(service, project, merge) as db:
            piece = db.execute("SELECT part,seq,payload,line FROM pieces WHERE pos=?", (pos,)).fetchone()
            if not piece:
                raise ValueError("合并证据缺少此记录")
            seq = piece["seq"]
            payload = piece["payload"]
            part = json.loads(merge["config"])["parts"][piece["part"]]
            run_id = part["id"]
            info = dict(id=merge["id"], sha=merge["sha"], review=json.loads(merge["review"]))
    with service.db() as db:
        run = extracts._get(db, project, run_id)
    if (
        run["state"] != "ready"
        or (not info and run["output"] != doc["id"])
        or (info and part["sha"] != run["sha"])
    ):
        raise ValueError("送测输出与联调场景记录不符")
    cfg = json.loads(run["config"])
    summary = json.loads(run["summary"])
    book = etl_design.Workbook.load(service, project, cfg, hints=False)
    design = book.scene(cfg["scene"]).require()
    if book.digest != cfg["digest"] or extracts._sql(design) != cfg["sql"]:
        raise ValueError("工作簿或编译规则已发生变化，请按归档联调证据人工核对")
    composite = {}
    with extracts.evidence(service, project, run) as db:
        row = db.execute("SELECT * FROM records WHERE n=?", (seq,)).fetchone()
        if not row or (info and (payload != row["payload"] or piece["line"] != row["line"])):
            raise ValueError("联调场景原始记录与合并信息不符")
        expected = ["" if v is None else str(v) for v in json.loads(row["payload"])]
        if headers != summary["headers"] or expected != output:
            raise ValueError("送测文件与归档联调结果不匹配")
        refs = json.loads(row["refs"])
        applied = dict(item.split(":") for item in (row["applied"] or "").split(",") if item)
        business_key = json.loads(row["business_key"])
        if inspection is not None and design.composition:
            from . import compose_proof

            composite = {
                c["target"]: c
                for c in compose_proof.breakdown(db, design, cfg, row, only=inspection["fields"])
            }
    # A grouped detail anchor cannot explain an individual value. Verify every
    # original, but only scan for a specific input record for a scalar projection.
    needed = None
    if inspection is not None:
        needed = {
            table.casefold()
            for f in design.plan.fields
            if f.target in inspection["fields"] and not f.parts
            for table in (f.origin, f.related)
            if table
        }
    sources = []
    for binding, ref, entry in zip(cfg["bindings"], refs, design.sources, strict=True):
        omit = needed is not None and entry["table"].casefold() not in needed
        entry_data = source_row(
            service, project, binding, ref, entry, full=inspection is not None, verify_only=omit
        )
        if entry_data is not None:
            sources.append(entry_data)
    if design.composition:
        for s in sources:
            if s["role"] == "明细":
                # The group's anchor is not a single-row explanation for an aggregate.
                s["columns"] = []
                s["grouped"] = True
    details = design.detail()
    mappings = {m["targetField"].casefold(): m for m in details["mappings"]}
    systems = {n: values[2] for n, values in book.links[cfg["scene"]]} if inspection is not None else {}
    fields = []
    for i, (f, value) in enumerate(zip(design.plan.fields, output, strict=True)):
        if inspection is not None and f.target not in inspection["fields"]:
            continue
        m = mappings[f.target.casefold()]
        if design.composition and f.source:
            m = dict(m, sourceTable=f.origin)
        if inspection is not None:
            m = m | dict(
                composition=composite.get(f.target),
                sheet=f.sheet,
                parameters=[f.constant, f.codes, f.join_key, f.related_key],
                system=systems.get(f.row, ""),
            )
        fields.append(
            dict(
                m,
                value=value[:600] + ("…" if len(value) > 600 else ""),
                applied=applied.get(str(i), ""),
                operation=f.op,
                relatedTable=f.related,
                relatedField=f.fallback,
            )
        )
    return dict(
        **({"combined": [v.target for v in design.plan.fields if v.parts]} if design.composition else {}),
        id=run_id,
        scene=cfg["scene"],
        name=cfg["name"],
        where=cfg["where"],
        target=cfg["target"],
        version=cfg["version"],
        date=cfg["date"],
        digest=cfg["digest"],
        sha=run["sha"],
        demo=cfg["demo"],
        seq=seq,
        pos=pos,
        line=line,
        file=doc["name"],
        fileSha=doc["sha"],
        merge=info,
        businessKey=business_key,
        keys=summary["keys"],
        sources=sources,
        fields=fields,
    )
