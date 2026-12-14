"""Test one proposed amount source against a frozen run and independent business evidence."""

from __future__ import annotations

from collections import Counter
from contextlib import nullcontext
from decimal import Decimal, localcontext
import json

from . import compose_trial, batches, delta_math, delta_scan, etl_design, extract_merge, extracts
from . import mapping_engine, materials, reconciliation as rec, standard_spec as spec

OPS = {"sourceChoices", "sourceTrial", "sourceSheet", "sourceAttach", "sourceDetach"}


def origin(db, project, facts):
    meta = facts["run"]
    batch = batches._run(db, project, meta["id"], True)
    cfg = json.loads(batch["config"])
    left = cfg["left"]
    if (
        meta["grain"] != "明细"
        or cfg.get("wire")
        or cfg.get("grid")
        or not meta["value"]["left"]
        or left.get("header") != 1
        or left.get("delimiter") != ","
    ):
        raise ValueError("仅支持联调或合并产出的明细金额批次，需保留原文件读取方式")
    doc = materials.get(db, project, left["id"])
    merged = None
    if doc.get("mergeId"):
        merged = extract_merge.get(db, project, doc["mergeId"])
        if merged["state"] != "ready" or merged["output"] != doc["id"]:
            raise ValueError("合并送测登记已变化")
        parts = json.loads(merged["config"])["parts"]
        children = [extracts._get(db, project, p["id"]) for p in parts]
        if any(x["sha"] != r["sha"] for x, r in zip(parts, children, strict=True)):
            raise ValueError("联调场景证据与合并依据不一致")
    elif doc.get("extractId"):
        child = extracts._get(db, project, doc["extractId"])
        if child["output"] != doc["id"]:
            raise ValueError("联调材料登记不一致")
        children = [child]
    else:
        raise ValueError("本次须为项目内的原始联调产出。其他材料请按版本反查 Mapping 或使用同源回放")
    if (
        any(r["state"] != "ready" for r in children)
        or doc["sha"] != meta["docs"]["left"]["sha"]
        or batch["sha"] != meta["sha"]
    ):
        raise ValueError("本次联调产出与批次依据不一致")
    if any(json.loads(r["config"])["date"] != meta["date"] for r in children):
        raise ValueError("联调与调查的报告日不一致")
    return batch, doc, merged, children


def align(service, project, meta, doc, merged, children, items):
    """Only trust physical starts in the registered output, not a guessed n=line-1."""
    wanted = {r["ll"]: r for r in items if r["lc"] == 1 and r["ll"] and r["lv"] is not None}
    result = {}
    if not wanted:
        return result
    path = materials.verify(service, project, doc)
    with (
        path.open(encoding="utf-8-sig", newline="") as f,
        extracts.evidence(service, project, merged) if merged is not None else nullcontext() as db,
        localcontext() as ctx,
    ):
        ctx.prec = 80
        records = materials._csv_records(f, ",")
        _, headers = next(records)
        cols = [headers.index(k["left"]) for k in meta["fields"]]
        amount = headers.index(meta["value"]["left"])
        for pos, (line, values) in enumerate(records, 1):
            item = wanted.pop(line, None)
            if not item:
                continue
            raw = rec.numeric(values[amount].strip())
            if (
                [values[i].strip() for i in cols] != item["key"]
                or raw is None
                or raw * rec.UNITS[meta["units"]["left"]] != Decimal(item["lv"])
            ):
                raise ValueError("送测原行业务键或金额与调查不一致")
            if db is not None:
                r = db.execute("SELECT part,seq,payload FROM pieces WHERE pos=?", (pos,)).fetchone()
                if not r or ["" if v is None else str(v) for v in json.loads(r["payload"])] != values:
                    raise ValueError("送测行与合并证据不一致")
                key = children[r["part"]]["id"]
                seq = r["seq"]
            else:
                key = children[0]["id"]
                seq = pos
            result[item["ref"]] = dict(id=key, seq=seq, line=line)
            if not wanted:
                return result
    raise ValueError("送测原件缺少调查记录")


def candidates(book, scene, metric):
    table = book.scenes[scene][1][1]
    fields = book.fields[table]
    ties = [(line, row) for line, row in book.links[scene] if fields[row[1]][1][2] == metric]
    if len(ties) != 1:
        return None
    n, row = ties[0]
    design = book.scene(scene).require()
    f = next(f for f in design.plan.fields if f.target == metric)
    if f.parts:
        parts = compose_trial.legs(book, design, f)
        if not parts:
            return None
        return dict(
            line=n,
            target=metric,
            label=fields[row[1]][1][3],
            owner=book.scenes[scene][1][4],
            components=parts,
            candidates=[],
            source="",
            system="",
            table="",
            where=design.where,
            rule="组合取值",
        )
    if f.key or f.alias != "s" or f.op not in ("COPY", "CENTS") or f.related:
        return None
    system, primary, old = row[2:5]
    if not system or not primary or not old:
        return None
    names = []
    for key, v in book.sources.items():
        if (
            key[:2] != (system.casefold(), primary.casefold())
            or key[2] == old.casefold()
            or book.invalid.get((4, key))
        ):
            continue
        dtype = mapping_engine._parse_type(v[4])
        if dtype and dtype.family in ("int", "decimal"):
            names.append(dict(field=v[2], name=v[3], type=v[4], line=book.source_lines[key]))
    return dict(
        line=n,
        source=old,
        system=system,
        table=primary,
        target=metric,
        label=fields[row[1]][1][3],
        rule=row[5],
        owner=book.scenes[scene][1][4],
        where=design.where,
        candidates=names,
    )


def corroborate(proof, children):
    primary = {b["sha"] for r in children for b in json.loads(r["config"])["bindings"]}
    refs = {}
    for match in proof.get("matches", []):
        k = match["config"]["kind"]
        if k == "before":
            continue
        for row in match["rows"]:
            refs[row["ref"], k] = match
    checked = {}
    for v in proof["math"]["items"]:
        ref = v["ref"]
        reason = ""
        if not v["base"] or v["expected"] is None:
            reason = "缺独立底数"
        elif not v["comparable"]:
            reason = "单侧缺失或不可比"
        else:
            for k in ("base", "ledger", "scope"):
                if v[k] == "":
                    continue
                match = refs.get((ref, k))
                if not match:
                    reason = delta_math.LABELS[k] + "尚未匹配底稿"
                    break
                if match["sha"] in primary:
                    reason = "复算底稿与联调原件相同"
                    break
        checked[ref] = dict(expected=v["expected"], reason=reason, receipt=v["receipt"])
    return checked


def plan(service, db, project, facts, proof):
    batch, doc, merged, children = origin(db, project, facts)
    meta = facts["run"]
    book = etl_design.Workbook.load(service, project, json.loads(children[0]["config"]), hints=False)

    def verify():
        materials.verify(service, project, doc)
        batches.verify_result(service, project, batch)
        if merged:
            with extracts.evidence(service, project, merged):
                pass

    aligned = delta_scan.get(
        service,
        spec.digest(["align-v1", project, facts["stamp"], doc["sha"], merged["sha"] if merged else None]),
        lambda: align(service, project, meta, doc, merged, children, facts["items"]),
        verify,
    )
    evidence = corroborate(proof, children)
    options = []
    skipped = Counter()
    for r in children:
        cfg = json.loads(r["config"])
        if cfg["digest"] != book.digest or cfg["version"] != book.version:
            raise ValueError("联调工作簿与送测依据不符")
        rows = []
        for item in facts["items"]:
            ref = item["ref"]
            entry = aligned.get(ref)
            if not entry or entry["id"] != r["id"]:
                continue
            observed = evidence[ref]
            rows.append(
                entry
                | observed
                | dict(ref=ref, key=item["key"], currency=item["currency"], current=item["lv"])
            )
        if not rows:
            continue
        detail = candidates(book, cfg["scene"], meta["value"]["left"])
        if not detail:
            skipped["未识别适用的金额组成或主表直取、分转元"] += len(rows)
            continue
        options.append(
            dict(
                id=r["id"],
                scene=cfg["scene"],
                name=cfg["name"],
                count=json.loads(r["summary"])["rows"],
                eligible=sum(not x["reason"] for x in rows),
                rows=rows,
                sha=r["sha"],
                **detail,
            )
        )
    if not aligned:
        raise ValueError("所选项没有本次侧可唯一定位的金额记录")
    other = len(facts["items"]) - len(aligned)
    if other:
        skipped["本次缺失、重复或金额不可比"] += other
    options.sort(
        key=lambda o: (
            -sum(not x["reason"] and Decimal(x["current"]) != Decimal(x["expected"]) for x in o["rows"]),
            -o["eligible"],
            o["scene"],
        )
    )
    data = dict(
        groups=options,
        skipped=dict(skipped),
        date=book.date,
        version=book.version,
        digest=book.digest,
        name=doc["name"],
        source=doc["sha"],
        unit=meta["units"]["left"],
        tolerance=meta["tolerance"],
        demo=meta["demo"],
    )
    return data | dict(token=spec.digest(["trial-plan-v2", proof.get("matches", []), facts["stamp"], data]))


def assess(service, db, project, options, body):
    from . import source_trial_run as runner, standards

    standards.confirm(body, options["token"])
    group = next((g for g in options["groups"] if g["id"] == body.get("selected")), None)
    if not group or not group["eligible"]:
        raise ValueError("请先定位场景，并匹配与联调原件不同的复算底稿")
    group = compose_trial.resolve(group, body, options["unit"])
    candidate = next((c for c in group["candidates"] if c["field"] == body.get("candidate")), None)
    if not candidate:
        raise ValueError("请选择对应来源的可用金额列或组成方向")
    basis = rec.required(body.get("basis"), 300, "请记录拟核实的取数依据")
    if len(basis) < 5 or not basis.isprintable():
        raise ValueError("请用至少五个字说明试算依据")
    run = extracts._get(db, project, group["id"])
    col = candidate["field"]
    design, bindings, docs = runner.prepare(service, db, project, run, group, col)

    def verify():
        for doc in docs.values():
            materials.verify(service, project, doc)
        with extracts.evidence(service, project, run):
            pass

    key = spec.digest(
        ["source-trial-v2", project, options["token"], group["id"], group.get("part"), col, bindings]
    )
    data = delta_scan.get(
        service,
        key,
        lambda: runner.execute(service, project, run, design, bindings, docs, group, col, options),
        verify,
    )
    # Output is regenerated server-side. Keep the original investigation signature stable for
    # earlier versions. The complete file hash is pinned separately in the retest receipt.
    signed = {k: v for k, v in data.items() if k != "outputDigest"}
    result = data | dict(basis=basis, bindings=bindings, stamp=spec.digest([key, basis, signed]))
    return group, candidate, result


def pin(raw):
    if not isinstance(raw, dict):
        raise ValueError("取数试算依据无效")
    ref = {
        k: rec.required(raw.get(k), limit, "请确认完整的试算记录")
        for k, limit in [("basis", 300), ("token", 64), ("result", 64), ("selected", 64), ("candidate", 128)]
    }
    if raw.get("part") is not None:
        if type(raw["part"]) is not int or not isinstance(raw.get("unit"), str):
            raise ValueError("请核实字段组成行与金额单位")
        ref.update(part=raw["part"], unit=raw["unit"])
    return ref


def rebuild(service, db, project, facts, proof, raw):
    """Recompute using only an immutable selection. No browser-supplied answers or totals are trusted."""
    from . import delta_replay

    ref = pin(raw)
    delta_replay.require_trial(project, facts["stamp"], ref)
    options = plan(service, db, project, facts, proof)
    group, candidate, result = assess(service, db, project, options, ref | dict(confirmed=True))
    if result["stamp"] != ref["result"]:
        raise ValueError("试算记录或依据已变化，请解除后重做")
    return options, group, candidate, result


def validate(service, db, project, facts, proof, raw, *, inputs=None):
    ref = pin(raw)
    options, group, candidate, result = inputs or rebuild(service, db, project, facts, proof, raw)
    rows = []
    for r in result["rows"]:
        row = {
            k: r[k]
            for k in (
                "ref",
                "currency",
                "line",
                "current",
                "trial",
                "movement",
                "priorGap",
                "trialGap",
                "reason",
                "status",
            )
        }
        row["expected"] = None if r["reason"] else r["expected"]
        if "contribution" in r:
            item = r["contribution"]
            row["contribution"] = {k: v for k, v in item.items() if k != "members"} | dict(
                count=len(item["members"])
            )
        rows.append(row)
    data = dict(
        config=ref,
        scope=facts["stamp"],
        rows=rows,
        counts=result["counts"],
        advice=result["advice"],
        date=options["date"],
        version=options["version"],
        digest=options["digest"],
        tolerance=options["tolerance"],
        unit=options["unit"],
        sha=group["sha"],
        scene=group["scene"],
        name=group["name"],
        owner=group["owner"],
        system=group["system"],
        table=group["table"],
        line=group["line"],
        target=group["target"],
        source=group["source"],
        rule=group["rule"],
        where=group["where"],
        candidate=candidate["name"],
        skipped=len(facts["items"]) - len(rows),
        sources=[dict(id=b["source"]["id"], key=b["key"], sha=b["sha"]) for b in result["bindings"]],
    )
    if result.get("component"):
        data["component"] = result["component"]
    return data


def handle(service, db, project, facts, body, proof):
    if body["op"] in ("sourceAttach", "sourceDetach"):
        return proof
    options = plan(service, db, project, facts, proof)
    if body["op"] == "sourceChoices":
        return options
    group, candidate, result = assess(service, db, project, options, body)
    if body["op"] == "sourceTrial":
        return result
    if body.get("result") != result["stamp"]:
        raise ValueError("试算依据已变化，请重新核对结果")
    from . import source_trial_sheet

    return source_trial_sheet.export(facts, options, group, candidate, result)
