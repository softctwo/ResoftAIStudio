"""Create an isolated all-different reconciliation. Verify all group sizes, sample, save, reselect."""

from argparse import ArgumentParser
from pathlib import Path
import sys
from tempfile import TemporaryFile
from time import perf_counter, sleep

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import batches, materials, test_delta_queue as queue, test_batches as common  # noqa:E402


def check_pairs(t, run, data, n):
    (g,) = data["items"]
    start = perf_counter()
    res = t.op("patternPairs", **t.args(run), pattern=g["stamp"], state="todo")
    after = perf_counter()
    assert res["population"] == n and res["combinations"] == 4
    assert res["merges"] == res["splits"] == 1 and res["missing"] == n // 4
    (pair,) = [item for item in res["items"] if item["left"] == "1"]
    assert pair["right"] == "01" and pair["n"] == n // 4
    print(f"整组统计 {after - start:.3f}s · 4 种变化 · 其中前导零不同 {pair['n']:,} 笔", flush=True)
    subset = t.rows(run, g, state="todo", pair=pair, pick=300)
    picked = perf_counter()
    assert subset["total"] == n // 4 and subset["keys"] == [f'["{i * 4 + 1:07d}"]' for i in range(300)]
    t.op("save", **t.work(dict(run=run["id"], view="results", keys=subset["keys"])))
    next_set = t.rows(run, g, state="todo", pair=pair, pick=300)
    assert next_set["total"] == n // 4 - 300 and next_set["keys"] == [
        f'["{i * 4 + 1:07d}"]' for i in range(300, 600)
    ]
    print(f"按实际值取 300 笔 {picked - after:.3f}s · 研判、保存和核对下一批 {perf_counter() - picked:.3f}s")


def run(t, n, pairs=False):
    cfg = t.config("t,1", "t,3")
    cfg["groups"] = [common.pair("org")]
    cfg["fields"] = [common.pair("status")]
    # Eight rows per cycle: four ordinary positive, two ordinary negative, one status and one combined.
    for side, name in (("left", "test.csv"), ("right", "baseline.csv")):
        with TemporaryFile() as stream:
            stream.write(b"key,amt,org,status\n")
            for i in range(n):
                delta = (1, 1, 1, 1, -1, -1, 0, 3)[i % 8] if side == "left" else 0
                flag = "B" if side == "left" and i % 8 >= 6 else "A"
                if pairs:
                    delta = 0
                    flag = (["02", "1", "02", ""] if side == "left" else ["01", "01", "03", "02"])[i % 4]
                stream.write(f"{i:07d},{50 + i + delta},U{i % 83:03d},{flag}\n".encode())
            size = stream.tell()
            stream.seek(0)
            cfg[side] = {"id": materials.store(t.s, t.p, name, size, stream)["id"]}
    start = perf_counter()
    submission = t.call("submit", config=cfg)
    while (result := t.call("detail", **submission))["state"] in batches.RUNNING:
        sleep(0.05)
    assert result["state"] == "ready", result["step"]
    path = batches.result(t.s, t.p, result["id"])
    end = perf_counter()
    print(
        f"{n:,} 笔全差异 · 执行 {end - start:.2f}s · 结果文件 {path.stat().st_size / 1024**2:.1f} MiB",
        flush=True,
    )
    data = t.overview(result)
    if pairs:
        return check_pairs(t, result, data, n)
    read = perf_counter()
    a, b, c = data["items"]
    assert data["total"] == data["todo"] == n and data["verified"] == 0
    assert a["total"] == n * 3 // 4 and a["higher"] == n // 2 and a["lower"] == n // 4
    assert b["total"] == c["total"] == n // 8
    assert {b["equal"], c["equal"]} == {0, n // 8}
    keys = t.rows(result, a, state="todo", direction="lower", pick=300)["keys"]
    picked = perf_counter()
    assert keys == [f'["{8 * (i // 2) + 4 + i % 2:07d}"]' for i in range(300)]
    point = dict(run=result["id"], view="results", keys=keys)
    t.op("save", **t.work(point))
    saved = perf_counter()
    current = t.overview(result)
    assert current["todo"] == n - 300 and current["active"] == 300 and current["verified"] == 0
    assert t.rows(result, a, state="active", direction="lower")["total"] == 300
    upcoming = t.rows(result, a, state="todo", direction="lower", pick=300)["keys"]
    assert not set(upcoming) & set(keys)
    assert upcoming[0] == '["0001204"]' and len(upcoming) == 300
    print(
        f"全量归组 {read - end:.3f}s · 按方向选 300 笔 {picked - read:.3f}s · 研判与保存 {saved - picked:.3f}s · 重核、查进度、选下一批 {perf_counter() - saved:.3f}s",
        flush=True,
    )
    print(f"3 组 · 已登记 300 · 已验证 0 · 未登记 {n - 300:,} · 先后两批各 300 笔无重复", flush=True)


if __name__ == "__main__":
    opts = ArgumentParser()
    opts.add_argument("--rows", type=int, default=16000)
    opts.add_argument("--pairs", action="store_true")
    args = opts.parse_args()
    n = args.rows
    if not 2400 <= n <= 1000000 or n % 8:
        opts.error("使用 2,400 到 1,000,000 之间的 8 的倍数")
    t = queue.Queue()
    try:
        t.setUp()
        run(t, n, args.pairs)
    finally:
        t.doCleanups()
