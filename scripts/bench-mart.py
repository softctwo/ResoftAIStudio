"""Exercise the local connector at its row boundary with a temporary synthetic snapshot."""

from contextlib import closing
from decimal import Decimal
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from unittest.mock import patch
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import (  # noqa: E402
    dbx_connector as cx,
    mart_compare,
    mart_fixture as demo,
    mart_plan,
    mart_query,
    mart_lookup,
)
from server.workbench import Workbench  # noqa: E402

CAP = cx.MAX_ROWS
PRICE = Decimal("35.21")


def records(view):
    day = cx.day_code(view, demo.DAY)
    for n in (CAP, CAP + 1, CAP * 5):
        if n == CAP + 1 and view["layer"] != "mart":
            continue
        if view["layer"] == "report":
            yield day, "001", f"N{n}", demo.METRIC, "CNY", str(n * PRICE)
            continue
        for i in range(n):
            yield (
                day,
                "001",
                f"N{n}",
                f"{i:09d}",
                "CNY",
                str(PRICE),
                "01",
                "P1" if i % 2 == 0 else "P2",
            )


def fixture(folder):
    sample = demo.profile("benchmark")
    views = [v for v in sample["views"] if v["id"] != "credit"]
    path = Path(folder) / "synthetic.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        for view in views:
            name = view["table"]
            columns = view["columns"]
            db.execute(
                f"CREATE TABLE {name} (" + ",".join(c + " TEXT" for c in columns) + ")"
            )
            db.executemany(
                "INSERT INTO "
                + name
                + " VALUES ("
                + ",".join("?" for _ in columns)
                + ")",
                records(view),
            )
        db.commit()
    registration = dict(
        version=1,
        profiles=[
            dict(
                project="benchmark",
                id="local",
                label="合成贷款批次",
                views=views,
                orgs=["001"],
            )
        ],
        links=dict(memory=dict(engine="sqlite", file=str(path))),
    )
    config = Path(folder) / "scope.json"
    config.write_text(json.dumps(registration, ensure_ascii=False), encoding="utf-8")
    return config


def measure(folder):
    profile = cx.resolve("benchmark", "local")
    service = Workbench(folder, seed_examples=False)
    try:
        raw = mart_plan.initial(profile)
        scope = dict(day=demo.DAY, orgs=["001"], batch=f"N{CAP}")
        raw.update(
            scope=scope,
            mode="first",
            metrics=mart_plan.initial(demo.profile("benchmark"))["metrics"],
        )
        start = monotonic()
        audit = mart_compare.run(
            service, profile, mart_plan.prepare(service, profile, raw)
        )
        seconds = round(monotonic() - start, 3)
        entry = audit["metrics"][0]
        if (
            audit["issues"]
            or Decimal(entry["actual"]) != PRICE * CAP
            or Decimal(entry["delta"])
        ):
            raise RuntimeError("源、集市、报文、报表四层控制数不一致")
        view = cx.find(profile, "loans")
        for n in (CAP + 1, CAP * 5):
            try:
                cx.read(profile, view, dict(scope, batch=f"N{n}"))
            except ValueError as error:
                if "不能将局部结果" not in str(error):
                    raise
            else:
                raise RuntimeError("超限明细未阻断")
        larger = dict(scope, batch=f"N{CAP * 5}")
        interpretation = mart_query.interpret(view, "按产品统计笔数", False)
        query = mart_query.plan(profile, view, larger, interpretation)
        result = mart_query.execute(profile, view, larger, query)
        expected = [[c, str(CAP * 5 // 2)] for c in ["P1", "P2"]]
        if (
            result["rows"] != expected
            or result["transferred"] != 2
            or result["scanned"] != 5 * CAP
        ):
            raise RuntimeError("库内统计分组或传输量不符")
        summaries = {}
        for text, required in [
            ("按机构统计贷款笔数和余额合计", str(5 * CAP * PRICE)),
            ("按机构统计平均贷款余额", format(PRICE, ".6f")),
        ]:
            operation = mart_query.interpret(view, text, False)
            plan = mart_query.plan(profile, view, larger, operation)
            got = mart_query.execute(profile, view, larger, plan)
            if (
                got["rows"] != [["001", "CNY", str(5 * CAP), required]]
                or got["transferred"] != 1
                or got["scanned"] != 5 * CAP
            ):
                raise RuntimeError("库内金额、笔数或传输行数不符")
            summaries[plan["operation"]] = dict(
                rows=got["rows"], transferred=got["transferred"]
            )
        code = f"{CAP * 5 - 1:09d}"
        intent = mart_query.interpret(view, f"帮忙查一下借据号 {code} 的明细", False)
        selected = mart_query.execute(
            profile, view, larger, mart_query.plan(profile, view, larger, intent)
        )
        if (
            selected["scanned"] != 1
            or selected["total"] != 1
            or selected["rows"][0][3] != code
        ):
            raise RuntimeError("十万行精确查找丢失编号或读取了未选中的明细")
        request = dict(
            stamp=raw["stamp"],
            scope=larger,
            options=raw["options"],
            view="loans",
            question=f"追查借据号 {code}",
            bindings=[
                {k: b[k] for k in ("id", "fields", "unit")}
                for b in raw["bindings"]
                if b["id"] != "indicators"
            ],
        )
        trace = mart_lookup.execute(profile, mart_lookup.prepare(profile, request))
        if (
            trace["total"] != 3
            or trace["issues"]
            or any(
                len(x["rows"]) != 1
                or x["rows"][0]["values"][1] != code
                or x["rows"][0]["yuan"] != str(PRICE)
                for x in trace["evidence"]
            )
        ):
            raise RuntimeError("按完整借据号进行跨层追查时丢失记录或口径不符")
        return dict(
            traceRowsPerLayer=5 * CAP,
            traceMatches=trace["total"],
            traceIssues=len(trace["issues"]),
            exactMatch=code,
            detailRowsRead=selected["scanned"],
            detailPerLayer=CAP,
            totalRows=3 * CAP + 1,
            amount=entry["actual"],
            findings=0,
            elapsedSeconds=seconds,
            blocked=[CAP + 1, 5 * CAP],
            counted=result["scanned"],
            databaseTotals=summaries,
            returned=result["transferred"],
            groups=result["rows"],
        )
    finally:
        service.workers.shutdown()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="regpilot-mart-") as temp:
        with patch.dict(os.environ, RESOFT_DBX_CONFIG=str(fixture(temp))):
            print(json.dumps(measure(temp), ensure_ascii=False, indent=2))
