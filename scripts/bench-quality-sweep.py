"""Find a single invisible, same-lane change on the last key. Uses no real project inputs."""

from __future__ import annotations
import argparse
from io import BytesIO
from pathlib import Path
import sys
from time import perf_counter
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import compose_practice as p, mapping_store, test_quality as qa, test_quality_trace as cases  # noqa: E402
from server.test_job_wait import await_job  # noqa: E402


def records(i, n, edit):
    yield p.COLUMNS[i]
    last = f"{n - 1:010d}"
    for row in p.stress_rows(i, n):
        if edit and i == 2 and row[1] == last:
            row[-1] = "22601" if row[-2].endswith("-0") else "7702"
        yield row


def check(n, w):
    mapping_store.save(w.service, w.project, p.workbook(), 0, "合成批量核验")
    # Deliberately use a different order than the ETL key declaration.
    plan = qa.config(qa.rule("range", "principal", "0|3000"), keys=["ccy", "customer", "org_id", "as_of"])
    parent = ""
    for edition in (False, True):
        source = cases.compose(
            w.service, w.project, inputs=[p.csv_bytes(records(i, n, edition)) for i in range(5)]
        )
        start = perf_counter()
        run = w.start(dict(id=source["id"]), None if edition else plan, parent)
        assert run["issues"] == 0 and run["rows"] == n
        parent = run["id"]
    elapsed = perf_counter() - start
    sweep = run["summary"]["sweep"]
    if not (
        sweep["affected"] == sweep["changes"] == sweep["counts"]["quiet"] == sweep["counts"]["stable"] == 1
        and sweep["pairs"] == sweep["checked"] == n
    ):
        raise AssertionError(sweep)
    answer = w.call("sweepRows", id=parent, filter="quiet")
    assert answer["total"] == 1
    row = answer["items"][0]
    assert (
        row["line"] == row["prior"] == n + 1 and row["offset"] == "125" and row["key"][1] == f"{n - 1:010d}"
    )
    start = perf_counter()
    args = dict(id=parent, composition=row["id"])
    proof = w.call("traceRow", **args)
    a = w.call("traceMoves", **args, stamp=proof["stamp"], target="principal")
    assert (
        a["total"] == 2
        and a["paired"] == 9
        and a["totals"] == ["2006.55"] * 2
        and a["matchedOffset"] == "125"
    )
    assert {r["current"]["line"] for r in a["items"]} == {n * 2, n * 2 + 1}
    details = perf_counter() - start
    with w.call("download", id=parent, confirmed=True).stream as f:
        binary = f.read()
    with ZipFile(BytesIO(binary)) as z:
        assert not z.testzip()
        csv = z.read("两轮组成核对.csv").decode("utf-8-sig")
        assert f"{n - 1:010d}" in csv and "各路小计也未变" in csv and "两轮均无行异常" in csv
    print(
        f"每轮 {n:,} 键、{n * 9:,} 笔，异常 0 → 0 · 同一系统换额只在尾户 · 复测含批量核验 {elapsed:.2f}s · 复核两轮及定位 ±125 元两笔 {details:.2f}s · ZIP 核实通过"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--customers", type=int, default=10000)
    n = parser.parse_args().customers
    if not 2 <= n <= 100000:
        parser.error("请在 2 至 100000 户之间设置")
    case = cases.Trace()
    try:
        case.setUp()
        case.finish = lambda key: await_job(lambda: case.call("detail", id=key), timeout=600)
        check(n, case)
    finally:
        case.doCleanups()
