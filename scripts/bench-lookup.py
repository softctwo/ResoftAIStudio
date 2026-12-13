"""Stream a large, out-of-order supporting ledger into a 300-key investigation."""

import argparse
from pathlib import Path
import sys
from tempfile import TemporaryFile
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import test_delta_lookup, materials  # noqa:E402


def bench(t, n):
    ids = [int(i * n / 300) for i in range(300)]

    def values(delta):
        return "\n".join(f"{i:09d},{i + 100 + delta}" for i in ids)

    run = t.start(t.config(values(1), values(0)))
    records = [item for p in range(1, 4) for item in t.items(run, filter="diff", size=100, page=p)]
    assert len(records) == 300
    b = t.setup(t.scope(run, rows=records))
    with TemporaryFile("w+b") as f:
        f.write(b"KEY,AMT,CCY,REPORT_DATE\n")
        for i in range(n - 1, -1, -1):
            f.write(f"{i:09d},{(i + 100) * 100},CNY,20261130\n".encode())
        size = f.tell()
        f.seek(0)
        source = materials.store(t.s, t.p, "proof.csv", size, f)
    cfg = dict(
        kind="base",
        source=dict(id=source["id"]),
        unit="分",
        amount="AMT",
        keys=["KEY"],
        currency="CCY",
        fixed="CNY",
        day="REPORT_DATE",
        basis="核实单 001 · 2026 年 11 月人民币业务明细",
        reportDay="2026-11-30",
    )
    start = perf_counter()
    preview = t.see(b, cfg)
    a = perf_counter()
    assert preview["stats"] == dict(read=n, outside=n - 300, filtered=0, empty=0)
    assert preview["states"] == {"可带入": 300}
    selection = [x["ref"] for x in preview["rows"]]
    b["form"] = t.op(
        "proofApply", t.maker, **b, config=cfg, selection=selection, confirmed=True, token=preview["token"]
    )["form"]
    m = perf_counter()
    result = t.op("preview", t.maker, **b)
    assert result["math"]["counts"]["balanced"] == 300
    assert {r["line"]: r["value"] for r in result["matches"][0]["rows"]} == {
        n - i + 1: str(i + 100) for i in ids
    }
    z = perf_counter()
    header = t.op("save", t.maker, **b)
    h = perf_counter()
    assert t.op("detail", id=header["id"])["proof"]["digest"] == result["digest"]
    print(
        f"{n:,} 行 · {size:,} B · 匹配 300 · 预检 {a - start:.2f}s · 重核选中 {m - a:.2f}s · 复算 {z - m:.2f}s · 保存 {h - z:.2f}s"
    )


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
