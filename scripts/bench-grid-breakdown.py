"""Reproduce cancelling and moving detail contributions, including every exported business key."""

from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryFile
from time import perf_counter, sleep
from zipfile import ZipFile
from decimal import Decimal
import sys
import csv
import io

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import batches, materials, test_grid_breakdown as fixture  # noqa:E402


def run(t, n):
    pair = fixture.pair
    cfg = dict(
        name="明细重算练习",
        scheme="历史报送",
        date=fixture.DAY,
        mode="detail",
        keys=[pair("key")],
        groups=[pair("org"), pair("ccy"), pair("class")],
        value=pair("amt"),
        units=pair("元"),
    )
    for side in ("left", "right"):
        with TemporaryFile() as fp:
            fp.write(b"key,org,ccy,class,amt\n")
            for i in range(n):
                # Every four keys give +3,-2,+54,-54 across classifications.
                tick = i % 4
                present = tick in ((0, 1, 2) if side == "left" else (0, 1, 3))
                d = (3, -2, 0, 0)[tick] if side == "left" else 0
                fp.write(f"{i:08},0017,CNY,{1 if present else 2},{54 + d}.00\n".encode())
            size = fp.tell()
            fp.seek(0)
            cfg[side] = dict(id=materials.store(t.s, t.p, side + ".csv", size, fp)["id"])
    start = perf_counter()
    order = batches.submit(t.s, t.p, dict(actor="合成演练", config=cfg), 4)
    while (result := t.call("detail", **order))["state"] in batches.RUNNING:
        sleep(0.04)
    assert result["state"] == "ready", result["step"]
    loaded = perf_counter()
    print(f"两侧各 {n:,} 行 · 明细核对 {loaded - start:.2f}s", flush=True)
    params = t.focus | dict(detail=result["id"], filters=[dict(id="g2", values=["1"])])
    v = t.call("gridExplain", **params)
    traced = perf_counter()
    assert v["keys"] == n and v["net"] == str(n // 4) and v["gross"] == str(n // 4 * 113)
    assert sum(Decimal(v[k]) for k in ["initialGap", "net", "priorGap"]) == Decimal("-1000")
    assert len(v["buckets"]) == 4 and all(
        b["count"] == n // 4 and len(b["items"]) <= 18 for b in v["buckets"]
    )
    print(
        f"核实 {v['keys']:,} 个键 · 净额 {v['net']} · 绝对额 {v['gross']} · 含校验 {traced - loaded:.2f}s",
        flush=True,
    )
    f = t.call("gridContributions", **params, token=v["token"], confirmed=True)
    exported = perf_counter()
    with f.stream, ZipFile(f.stream) as z, z.open("逐键贡献.csv") as member:
        rows = csv.reader(io.TextIOWrapper(member, encoding="utf-8-sig"))
        assert next(rows)[0] == "原明细键 JSON"
        count = 0
        for i, row in enumerate(rows):
            assert row[0] == f'["{i:08}"]' and int(row[2]) == (3, -2, 54, -54)[i % 4]
            count += 1
        assert count == n
    print(
        f"重核和生成 {f.size:,} 字节 {exported - traced:.2f}s · 每一行标识和贡献核对 {perf_counter() - exported:.2f}s"
    )


if __name__ == "__main__":
    p = ArgumentParser()
    p.add_argument("--rows", type=int, default=20000)
    n = p.parse_args().rows
    if not 4 <= n <= 1_000_000 or n % 4:
        p.error("行数须为 4 的倍数且不超过一百万")
    demo = fixture.Breakdowns()
    try:
        demo.setUp()
        run(demo, n)
    finally:
        demo.doCleanups()
