"""Verify query lineage independently, before releasing a PostgreSQL composition.

Evidence stays on the executing machine. No source identifiers or account values are needed in
the receipt. Line numbers refer to CSV line starts, or to the DBA-defined order for views.
"""

from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
import csv
import io
from itertools import zip_longest
import json
import zipfile

from . import compose_stage, compose_sql, etl_runtime

PROOF = "contributions.zip"


def observer(design):
    def record(staging, db, _line, summary):
        if summary["issues"]:
            return
        db.execute("CREATE TABLE outside (lane INTEGER, line INTEGER, PRIMARY KEY(lane,line)) WITHOUT ROWID")
        for i, lane in enumerate(design.sources[1:], 1):
            if not summary["sources"][i]["extraRows"]:
                continue
            match = compose_stage.join(lane["left"], lane["right"])
            rows = staging.execute(f"""SELECT {i},y."__rp_line" FROM {compose_sql.token(i)} y
              WHERE NOT EXISTS (SELECT 1 FROM {compose_sql.token(0)} x WHERE {match})""")
            db.executemany("INSERT INTO outside VALUES (?,?)", rows)

    return record


def aligned(work, name, local, keys, jsons, description):
    """The PG order matches the PK of the corresponding local evidence table. Memory is bounded."""
    path = work / (name + ".csv")
    with path.open(encoding="utf-8", newline="") as incoming:
        for n, (expected, actual) in enumerate(zip_longest(local, csv.reader(incoming, strict=True)), 1):
            if (
                expected is None
                or actual is None
                or len(actual) != keys + jsons
                or len(expected) != len(actual)
            ):
                raise ValueError(f"{description}复算行数或列数不一致，位置 {n}")
            if [str(v) for v in expected[:keys]] != actual[:keys]:
                raise ValueError(f"{description}复算位置或数量不一致，位置 {n}")
            payload = []
            for j in range(keys, keys + jsons):
                decoded = json.loads(actual[j])
                if decoded != json.loads(expected[j]):
                    raise ValueError(f"{description}复算内容不一致，位置 {n}")
                payload.append(decoded)
            yield (*expected[:keys], *payload)


@contextmanager
def table(archive, name, headers):
    with (
        archive.open(name + ".csv", "w", force_zip64=True) as raw,
        io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as f,
    ):
        writer = csv.writer(f, quoting=csv.QUOTE_ALL)
        writer.writerow(headers)
        yield writer.writerow


def compare(work, db, design, summary, report):
    streams = summary["sources"]
    names = [s["table"] for s in streams]
    terms = [[t for t in design.composition["terms"] if t["lane"] == i] for i, _ in enumerate(streams)]
    goals = {t["index"]: f.target for f in design.plan.fields for t in (f.parts or [])}
    counts = [(i, v["selected"], v["groups"], v["extraRows"]) for i, v in enumerate(streams)]
    coverage = []
    for i, selected, groups, extra in aligned(work, "coverage", counts, 4, 0, "来源覆盖"):
        coverage.append(dict(selected=selected, groups=groups, outside=extra, matched=streams[i]["matched"]))
    with zipfile.ZipFile(report / PROOF, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        with table(archive, "links", ["主表原行", *["组首行 " + k for k in names]]) as write:
            matches = Counter()
            records = db.execute("SELECT line,refs FROM records ORDER BY line")
            for ln, refs in aligned(work, "links", records, 1, 1, "主表关联"):
                if len(refs) != len(streams) or refs[0] != ln:
                    raise ValueError("来源行与主表不符")
                matches.update(i for i, r in enumerate(refs) if r is not None)
                write([ln, *refs])
            if any(matches[i] != v["matched"] for i, v in enumerate(coverage)):
                raise ValueError("来源命中主表数量不符")
        with table(archive, "outside", ["来源代号", "选外原行"]) as write:
            if len(streams) > 1:
                outside = db.execute("SELECT lane,line FROM outside ORDER BY lane,line")
                for i, line in aligned(work, "outside", outside, 2, 0, "选外行"):
                    write([names[i], line])
        with table(archive, "members", ["来源代号", "组首行", "原行"]) as write:
            inputs = db.execute(
                "SELECT lane,anchor,line,identity,raw FROM rp_inputs ORDER BY lane,anchor,line"
            )
            for i, anchor, line, _, _ in aligned(work, "members", inputs, 3, 2, "组成原行及流水键"):
                write([names[i], anchor, line])
        with table(
            archive,
            "subtotals",
            [
                "来源代号",
                "组首行",
                "字段组成行",
                "目标字段",
                "方式",
                "方向",
                "原单位",
                "带符号贡献",
                "目标单位",
            ],
        ) as write:
            totals = db.execute("SELECT lane,anchor,amounts FROM rp_totals ORDER BY lane,anchor")
            for i, anchor, amounts in aligned(work, "totals", totals, 2, 1, "分路小计"):
                for amount, t in zip(amounts, terms[i], strict=True):
                    write(
                        [
                            names[i],
                            anchor,
                            t["row"],
                            goals[t["index"]],
                            t["op"],
                            "加" if t["sign"] == 1 else "减",
                            t["unit"],
                            compose_sql.display(amount),
                            t["targetUnit"],
                        ]
                    )
        with table(
            archive,
            "coverage",
            [
                "代号",
                "系统",
                "物理表",
                "读取",
                "筛入",
                "选外原行",
                "来源组",
                "命中主表",
                "未命中主表",
                "未命中处理",
            ],
        ) as write:
            for s, v, c in zip(design.sources, streams, coverage, strict=True):
                write(
                    [
                        s["table"],
                        etl_runtime.safe_cell(s["system"]),
                        etl_runtime.safe_cell(s["physical"]),
                        v["rows"],
                        c["selected"],
                        c["outside"],
                        c["groups"],
                        c["matched"],
                        summary["rows"] - c["matched"],
                        s["missing"],
                    ]
                )
    return coverage
