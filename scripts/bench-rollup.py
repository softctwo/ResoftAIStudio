"""Exercise large additive source evidence without relying on a target customer's data."""

import argparse
import zipfile
from pathlib import Path
import sys
from tempfile import TemporaryFile
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import materials, test_delta_lookup  # noqa: E402


def bench(t, n):
    count = 300
    totals = [0] * count
    lines = [0] * count
    with TemporaryFile("w+b") as f:
        f.write(b"KEY,POSTING,AMT,CCY,REPORT_DATE\n")
        for i in range(n):
            key = i % count
            # Exact whole yuan control totals, positive and negative entries.
            value = (i % 139 + 1) * (-1 if (i // count) % 7 == 0 else 1)
            totals[key] += value
            lines[key] += 1
            f.write(f"{key:06d},{i:09d},{value * 100},CNY,20261130\n".encode())
        size = f.tell()
        f.seek(0)
        source = materials.store(t.s, t.p, "movements.csv", size, f)

    def side(plus):
        return "\n".join(f"{k:06d},{v + plus}" for k, v in enumerate(totals))

    run = t.start(t.config(side(1), side(0)))
    records = [item for p in range(1, 4) for item in t.items(run, filter="diff", size=100, page=p)]
    b = t.setup(t.scope(run, rows=records))
    cfg = dict(
        kind="base",
        source=dict(id=source["id"]),
        unit="分",
        amount="AMT",
        keys=["KEY"],
        currency="CCY",
        fixed="CNY",
        day="REPORT_DATE",
        basis="合成演练月末应计明细",
        reportDay="2026-11-30",
        aggregate=dict(method="sum", identity=["POSTING"], note="当日按正负方向逐笔入账并抵消", expected=n),
    )
    start = perf_counter()
    view = t.see(b, cfg)
    a = perf_counter()
    assert view["stats"]["read"] == n and view["states"] == {"可带入": 300}
    selection = [x["ref"] for x in view["rows"]]
    b["form"] = t.op(
        "proofApply",
        t.maker,
        **b,
        config=cfg,
        selection=selection,
        confirmed=True,
        aggregateConfirmed=True,
        token=view["token"],
    )["form"]
    m = perf_counter()
    header = t.op("save", t.maker, **b)
    result = t.op("detail", id=header["id"])
    h = perf_counter()
    assert result["proof"]["math"]["counts"]["balanced"] == 300
    keys = {r["ref"]: int(r["key"][0]) for r in result["facts"]["items"]}
    for r in result["proof"]["matches"][0]["rows"]:
        k = keys[r["ref"]]
        assert r["value"] == str(totals[k]) and r["hits"] == lines[k] and len(r["examples"]) <= 3
    print(
        f"{n:,} 笔 · {size:,} B · 300 组合计与原笔数一致 · 预检 {a - start:.2f}s · 重核 {m - a:.2f}s · 保存并读取 {h - m:.2f}s",
        flush=True,
    )

    out = t.op(
        "proofTrail",
        t.reviewer,
        id=header["id"],
        revision=header["current"],
        kind="base",
        proof=result["proof"]["digest"],
    )
    end = perf_counter()
    with out.stream as f, zipfile.ZipFile(f) as book:
        assert book.testzip() is None
        with book.open("引用流水.csv") as raw:
            assert sum(1 for _ in raw) == n + 1
    print(f"核实重算并导出 {n:,} 行 · {out.size:,} B · {end - h:.2f}s · ZIP 校验和条数均通过")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--rows", type=int, default=20000)
    args = p.parse_args()
    if not 300 <= args.rows <= 1_000_000:
        p.error("请选择 300 至 1,000,000 行")
    t = test_delta_lookup.Lookup()
    try:
        t.setUp()
        bench(t, args.rows)
    finally:
        t.doCleanups()
