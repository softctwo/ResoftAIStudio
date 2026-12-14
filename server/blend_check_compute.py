"""Blind comparison of a provisional assembly against independent totals and signed contributions."""

from __future__ import annotations

from contextlib import closing, contextmanager
from decimal import Decimal, localcontext
import json
from pathlib import Path
import re
import sqlite3
import tempfile

from . import agent_discover, compose_proof, etl_runtime, materials, mapping_engine, probe_compute

LIMIT = 6
MAX_CONTROLS = 1_000_000
NUMBER = re.compile(r"-?[0-9]{1,40}(?:[.][0-9]{1,22})?")


def number(text, count):
    if not text or not NUMBER.fullmatch(text) or count and "." in text:
        raise ValueError("凭据金额、笔数为空、超长或格式有误")
    return Decimal(text)


def example(group, kind, **kw):
    v = group["examples"].setdefault(kind, [])
    if len(v) < LIMIT:
        v.append(kw)


def coverage(plan, summary):
    lanes = []
    for s, v in zip(plan["sources"], summary["sources"], strict=True):
        complete = "groups" in v
        lanes.append(
            dict(
                alias=s["alias"],
                rows=v["rows"],
                selected=v.get("selected"),
                filtered=v.get("excluded"),
                groups=v.get("groups"),
                matched=v["matched"] if complete and summary["rows"] else None,
                missing=v.get("noMatch", 0) if complete and summary["rows"] else None,
                extra=v.get("extraRows") if complete else None,
                lines=v.get("extraExamples", []),
                missed=[e["line"] for e in v.get("examples", [])],
            )
        )
    return lanes


def indexes(heads, plan, full):
    fields = {h.casefold(): n for n, h in enumerate(heads)}

    def idx(k):
        if k.casefold() not in fields:
            raise ValueError(f"核验凭据未提供列 {k}，请核对表页、表头和核验范围")
        return fields[k.casefold()]

    keys = [idx(k) for k in plan["keys"]]
    values = []
    for m in plan["metrics"]:
        vals = [idx(m["field"])]
        if full:
            vals.extend(idx(v["key"]) for v in m["parts"])
        elif any(v["key"].casefold() in fields for v in m["parts"]):
            raise ValueError("凭据带有分路小计，请改用分路核验或移除未纳入的列")
        values.append((vals, m["unit"] == "笔"))
    return keys, values


def guard(key, checks, day):
    for v, c in zip(key, checks, strict=True):
        if not v or v != v.strip() or mapping_engine._violation(c, v):
            return "凭据主键为空、含首尾空格或不满足目标类型"
        if agent_discover.PERIOD.search(c.target) and v not in (day, day.replace("-", "")):
            return "凭据报告日与本次核验不一致"
    return ""


def put_control(db, reader, plan, design, cfg, out):
    checks = [v for v in design.plan.fields if v.key]
    db.execute("CREATE TABLE control(k TEXT,n INTEGER,amounts TEXT)")
    with reader(cfg["baseline"]) as (heads, rows):
        keys, cols = indexes(heads, plan, cfg["full"])
        # If explicit controls omitted from the key are present they must agree with the declaration.
        dim = dict(
            day=next((k for k in plan["keys"] if agent_discover.PERIOD.search(k)), ""),
            currency=plan["currency"],
        )
        constraints = probe_compute.extra_dimensions(heads, dim, cfg)
        width = sum(len(v) for v, _ in cols)

        def load():
            for n, row in rows:
                out["controls"] += 1
                if out["controls"] * width > MAX_CONTROLS:
                    raise ValueError("凭据总计和小计超过 100 万格，请缩小核样范围")
                ids = [row[i] for i in keys]
                reason = guard(ids, checks, plan["day"]) or next(
                    (why for i, valid, why in constraints if row[i] not in valid), ""
                )
                if reason:
                    out["invalid"] += 1
                    example(out, reason, baseline=n)
                    continue
                # Retain the key of an invalid record, so its valid duplicate cannot be silently matched.
                values = [[row[i] for i in positions] for positions, _ in cols]
                try:
                    for m, (raw, (_, count)) in zip(
                        plan["metrics"], zip(values, cols, strict=True), strict=True
                    ):
                        total, *parts = [number(v, count) for v in raw]
                        if parts and sum(parts) != total:
                            raise ValueError("分路之和与凭据总额不符")
                except ValueError as exc:
                    out["invalid"] += 1
                    example(out, str(exc), baseline=n, field=m["field"])
                    values = None
                yield etl_runtime.dump(ids), n, etl_runtime.dump(values) if values else None

        db.executemany("INSERT INTO control VALUES(?,?,?)", load())
    db.execute("CREATE INDEX ctrl_by_key ON control(k)")
    db.execute("""CREATE TABLE counts AS SELECT k,min(n) first,max(n) last,count(*) size
        FROM control GROUP BY k""")
    db.execute("CREATE UNIQUE INDEX counts_by_key ON counts(k)")
    for v in db.execute("SELECT * FROM counts WHERE size>1 ORDER BY first"):
        out["duplicate"] += 1
        example(out, "凭据重号", baseline=v["first"], other=v["last"])
    for (n,) in db.execute("""SELECT n FROM control c WHERE NOT EXISTS
        (SELECT 1 FROM records r WHERE r.business_key=c.k) ORDER BY n"""):
        out["onlyControl"] += 1
        example(out, "仅凭据有记录", baseline=n)


def contrast(result, entry, control, main_line, control_line):
    position = dict(line=main_line, baseline=control_line)
    parts = entry["parts"]
    if entry["value"] is None:
        result["empty"] += 1
        example(result, "试算结果为空", **position)
        return
    delta = Decimal(entry["value"]) - Decimal(control[0])
    result["different" if delta else "equal"] += 1
    if delta:
        example(result, "合计不符", **position)
    if len(control) == 1:
        return
    signs = set()
    bad = []
    for p, other, lane in zip(parts, control[1:], result["parts"], strict=True):
        if lane["alias"] != p["alias"]:
            raise ValueError("临时计算与分路依据不一致")
        subtotal = Decimal(p["subtotal"])
        if p["count"]:
            lane["observed"] += 1
            if subtotal:
                lane["nonzero"] += 1
        diff = subtotal - Decimal(other)
        lane["different" if diff else "equal"] += 1
        if diff:
            signs.add(diff > 0)
            bad.append(p["alias"])
            example(lane, "分路不符", **position, anchor=p["anchor"], count=p["count"])
    if len(signs) == 2:
        result["mixed"] += 1
        if not delta:
            result["offset"] += 1
            example(result, "总额相同但分路抵消", **position, aliases=bad)
        else:
            example(result, "正负部分抵消", **position, aliases=bad)


def reconcile(conn, reader, plan, design, cfg, out, bindings):
    put_control(conn, reader, plan, design, cfg, out)
    out["metrics"] = [
        dict(
            field=m["field"],
            equal=0,
            different=0,
            empty=0,
            mixed=0,
            offset=0,
            examples={},
            parts=[
                dict(alias=p["alias"], equal=0, different=0, observed=0, nonzero=0, examples={})
                for p in m["parts"]
            ]
            if cfg["full"]
            else [],
        )
        for m in plan["metrics"]
    ]
    rows = conn.execute("""SELECT r.*,s.size,c.n source,c.amounts FROM records r
        LEFT JOIN counts s ON r.business_key=s.k
        LEFT JOIN control c ON s.size=1 AND c.k=s.k ORDER BY r.n""")
    options = dict(bindings=bindings)
    for row in rows:
        if row["size"] is None:
            out["onlyMain"] += 1
            example(out, "仅主表有记录", line=row["line"])
        if row["size"] != 1 or not row["amounts"]:
            continue
        entries = compose_proof.breakdown(conn, design, options, row)
        expected = json.loads(row["amounts"])
        for metric, entry, control in zip(out["metrics"], entries, expected, strict=True):
            if metric["field"] != entry["target"]:
                raise ValueError("临时计算与目标定义不一致")
            contrast(metric, entry, control, row["line"], row["source"])
        out["paired"] += 1
    out["covered"] = out["paired"] == out["rows"] == out["controls"] > 0
    out["offset"] = sum(m["offset"] for m in out["metrics"])
    out["different"] = sum(m["different"] + m["empty"] for m in out["metrics"])
    out["partErrors"] = sum(p["different"] for m in out["metrics"] for p in m["parts"])
    if not out["covered"]:
        state = "凭据覆盖待核"
    elif out["offset"]:
        state = "分路抵消"
    elif out["different"] or out["partErrors"]:
        state = "合计或分路不符"
    elif cfg["role"] == "历史报送":
        state = "仅复现历史"
    elif not cfg["full"]:
        state = "仅合计相符"
    elif any(not part["nonzero"] for metric in out["metrics"] for part in metric["parts"]):
        state = "缺少非零贡献"
    else:
        state = "合计与分路相符"
    out["state"] = state
    out["citable"] = state == "合计与分路相符"


def run(service, project, plan, design, cfg, docs):
    remaining = probe_compute.MAX_ROWS

    @contextmanager
    def reader(b):
        ref = b.get("source", b)

        def bounded(rows):
            nonlocal remaining
            for n, row in enumerate(rows, 1):
                remaining -= 1
                if n > probe_compute.MAX_PER or remaining < 0:
                    raise ValueError("组合核验单表上限 10 万行，合计 50 万行，请按同一范围抽样")
                yield row

        with materials.table(service, project, docs[ref["id"]], ref) as (heads, rows):
            yield heads, bounded(rows)

    bindings = [
        cfg["bindings"][s["alias"]]
        | dict(source=cfg["bindings"][s["alias"]], columns={k: k for k in s["fields"]})
        for s in plan["sources"]
    ]
    with (
        tempfile.TemporaryDirectory(dir=service.root / project, prefix=".assembly-check-") as folder,
        localcontext() as ctx,
    ):
        ctx.prec = 120
        proof = Path(folder) / "proof.db"
        detail = etl_runtime.run(
            reader, design, bindings, proof, Path(folder) / "projection.csv", lambda *_: None
        )
        out = dict(
            state="来源或加工异常",
            issues=detail["issues"],
            problems=detail["groups"][:60],
            problemCount=len(detail["groups"]),
            rows=detail["rows"],
            sources=coverage(plan, detail),
            paired=0,
            controls=0,
            duplicate=0,
            onlyControl=0,
            onlyMain=0,
            invalid=0,
            examples={},
            metrics=[],
            covered=False,
            citable=False,
            offset=0,
            different=0,
            partErrors=0,
        )
        if detail["issues"]:
            return out
        with closing(sqlite3.connect(proof)) as conn:
            conn.row_factory = sqlite3.Row
            reconcile(conn, reader, plan, design, cfg, out, bindings)
        return out
