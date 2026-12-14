"""Run a single-column counterfactual over the original snapshot. Never publish candidate data."""

from __future__ import annotations

from collections import Counter
from contextlib import closing
from dataclasses import replace
from decimal import Decimal, localcontext
import json
from pathlib import Path
import sqlite3
import tempfile

from . import batches, compose_trial, etl_design, etl_runtime, extracts, materials, reconciliation as rec


def prepare(service, db, project, run, group, candidate):
    cfg = json.loads(run["config"])
    book = etl_design.Workbook.load(service, project, cfg, hints=False)
    scene = cfg["scene"]
    original = book.scene(scene).require()
    if book.digest != cfg["digest"] or extracts._sql(original) != cfg["sql"] or run["sha"] != group["sha"]:
        raise ValueError("联调工作簿或原编译结果已变化，请重新联调")
    if group.get("part"):
        design = compose_trial.recompile(book, scene, original, group, candidate)
        source_key = group["key"]
    else:
        # Only mutate this request's projection of the archived workbook.
        for i, (n, r) in enumerate(book.links[scene]):
            if n == group["line"] and r[4] == group["source"]:
                book.links[scene][i] = (n, [*r[:4], candidate, *r[5:]])
                break
        else:
            raise ValueError("未定位到原取数行")
        design = book.scene(scene).require()
        before, after = original.plan, design.plan
        adjust = [
            replace(f, source=g.source, source_type=g.source_type) if f.target == group["target"] else f
            for f, g in zip(before.fields, after.fields, strict=True)
        ]
        if (
            design.where != original.where
            or before.joins != after.joins
            or before.names != after.names
            or before.base != after.base
            or adjust != after.fields
            or not any(
                f.target == group["target"] and f.source.casefold() == candidate.casefold()
                for f in after.fields
            )
        ):
            raise ValueError("除试算列外其他加工条件发生变化，已拦截")
        source_key = after.base
    prior = {b["key"]: b for b in cfg["bindings"]}
    requested = []
    docs = {}
    for s in design.sources:
        old = prior[s["key"]]
        src = old["source"]
        materials.require_current(db, project, src, cfg["date"])
        doc = materials.get(db, project, src["id"])
        if doc["sha"] != old["sha"]:
            raise ValueError("联调源材料摘要已变化")
        docs[s["key"]] = doc
        names = {k.casefold(): v for k, v in old["columns"].items()}
        columns = {}
        for field in s["fields"]:
            if field.casefold() not in names:
                if s["key"] != source_key or field.casefold() != candidate.casefold():
                    raise ValueError("须保持原有源字段绑定")
                if field.casefold() in {f.casefold() for f in names.values()}:
                    raise ValueError("备选字段与其他实际来源重合，请先核实列别名")
            columns[field] = names.get(field.casefold(), field)
        requested.append(dict(key=s["key"], source=src, columns=columns))
    mappings = extracts.bind(db, project, design, requested)
    return design, mappings, docs


def number(value, unit):
    n = rec.numeric(str(value).strip())
    if n is None:
        raise ValueError("试算前后有金额为空或无法按原批次精度核对，请先复核源数据")
    return n * unit


def contrast(old, new, expected, tolerance):
    x = old - expected
    y = new - expected
    if abs(x) <= tolerance:
        return "保持相符" if abs(y) <= tolerance else "新增偏离"
    if abs(y) <= tolerance:
        return "消除偏离"
    if abs(y) == abs(x):
        return "偏离等额"
    return "偏离减小" if abs(y) < abs(x) else "偏离扩大"


def compare(original, trial, group, options, raw, headers):
    metric = headers.index(group["target"])
    selected = {x["seq"]: x for x in group["rows"]}
    if len(selected) != len(group["rows"]):
        raise ValueError("调查项重复命中同一联调行，请核实粒度")
    unit = rec.UNITS[options["unit"]]
    tolerance = Decimal(options["tolerance"])
    counts = Counter()
    statuses = Counter()
    rows = []
    select = "SELECT n,line,refs,business_key,missing,unmatched,payload FROM records ORDER BY n"
    for left, right in zip(original.execute(select), trial.execute(select), strict=True):
        n, line = left[:2]
        if left[:6] != right[:6]:
            raise ValueError("试算改变了业务键或来源记录，请先检查取数关系")
        values = json.loads(left[6])
        changed = json.loads(right[6])
        before, after = values.pop(metric), changed.pop(metric)
        if values != changed:
            raise ValueError("其他目标字段随试算改变，禁止推定取数差异")
        counts["total"] += 1
        if before == after and n not in selected:
            continue
        old = number(before, unit)
        new = number(after, unit)
        if old != new:
            counts["changed"] += 1
        elif before != after:
            counts["formatOnly"] += 1
        if n not in selected:
            counts["outsideChanged"] += int(old != new)
            continue
        r = selected[n]
        if Decimal(r["current"]) != old:
            raise ValueError("试算依据中的联调值与原差异金额不符")
        expected = Decimal(r["expected"]) if not r["reason"] else None
        if expected is not None:
            status = contrast(old, new, expected, tolerance)
            counts["verified"] += 1
        else:
            status = "待补证"
            counts["unverifiedChanged"] += int(old != new)
        statuses[status] += 1
        rows.append(
            r
            | dict(
                trial=rec.text(new),
                movement=rec.text(new - old),
                status=status,
                origin=line,
                raw=raw.get(n),
                priorGap=rec.text(old - expected) if expected is not None else None,
                trialGap=rec.text(new - expected) if expected is not None else None,
            )
        )
    if len(rows) != len(selected) or counts["total"] != group["count"]:
        raise ValueError("前后记录数或选中范围不一致，请重新联调")
    counts.update(
        fixed=statuses["消除偏离"],
        regressed=statuses["新增偏离"],
        held=statuses["保持相符"],
        still=counts["verified"] - statuses["消除偏离"] - statuses["新增偏离"] - statuses["保持相符"],
        outside=counts["total"] - len(rows),
        outsideChanged=0,
        changed=0,
        unverifiedChanged=0,
        formatOnly=0,
        verified=0,
    )
    return dict(counts=dict(counts), statuses=dict(statuses), rows=rows)


def conclusion(c):
    if c["regressed"]:
        return "出现新增偏离，先核实场景边界和例外条件"
    if c["outsideChanged"] or c["unverifiedChanged"]:
        return "还有变动未获底稿验证，先扩大复算范围"
    if c["still"]:
        return "仍有偏离，请继续排查时点、范围和源值"
    if not c["fixed"]:
        return "没有消除已核实的偏离，暂无换列依据"
    return "可向业务补访，需确认字段定义和适用范围"


def execute(service, project, run, design, bindings, docs, group, candidate, options):
    raw = {}

    def read(b):
        return materials.table(service, project, docs[b["key"]], b["source"])

    def observe(stage, result, line, summary):
        if summary["issues"] or group.get("part"):
            return
        # Access one explicitly selected column only for the investigator's selected rows.
        spec = design.sources[0]
        col = next(k for k in spec["fields"] if k.casefold() == candidate.casefold())
        tab = spec["table"].replace('"', '""')
        sql = f'SELECT "{col}" FROM "{tab}" WHERE "{line}"=?'
        for r in group["rows"]:
            n = r["seq"]
            found = result.execute("SELECT line FROM records WHERE n=?", (n,)).fetchone()
            if not found:
                raise ValueError("无法定位试算记录")
            value = stage.execute(sql, found).fetchone()[0]
            if value is not None and len(str(value)) > 256:
                raise ValueError("试算源值过长，请单独核实")
            raw[n] = value

    with (
        tempfile.TemporaryDirectory(dir=service.root / project / "extracts", prefix=".trial-") as directory,
        localcontext() as ctx,
    ):
        ctx.prec = 80
        root = Path(directory)
        path = root / "check.db"
        result = etl_runtime.run(
            read, design, bindings, path, root / "test.csv", lambda *_: None, observe=observe
        )
        if result["issues"]:
            first = result["groups"][0]
            raise ValueError(
                f"试算拦截 {result['issues']} 处。{first['field']} · {first['reason']}，请核实后再试"
            )
        trial_output = batches.digest(root / "test.csv")
        prior = json.loads(run["summary"])
        if any(prior[k] != result[k] for k in ("headers", "keys", "rows", "excluded")):
            raise ValueError("试算改变了输出结构、行数或筛选范围")
        with extracts.evidence(service, project, run) as original, closing(sqlite3.connect(path)) as db:
            outcome = compare(original, db, group, options, raw, result["headers"])
            if group.get("part"):
                compose_trial.compare(original, db, group, candidate, design, outcome)
    advice = conclusion(outcome["counts"])
    if outcome.get("component", {}).get("offsetGroups") and not outcome["counts"]["regressed"]:
        advice = "有流水变化相互抵消，请逐笔核实后再评估取法"
    if (
        outcome.get("component", {}).get("otherMembersChanged")
        and not outcome["counts"]["regressed"]
        and not outcome["counts"]["outsideChanged"]
    ):
        advice = "范围外有流水贡献变化，请核实未匹配成员或组内抵消"
    return outcome | dict(excluded=result["excluded"], advice=advice, outputDigest=trial_output)
