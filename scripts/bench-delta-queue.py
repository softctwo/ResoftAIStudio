"""Create an isolated all-different reconciliation. Verify all group sizes, sample, save, reselect."""

from argparse import ArgumentParser
from pathlib import Path
import sys
from tempfile import TemporaryFile
from time import perf_counter, sleep

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import batches, materials, test_delta_queue as queue, test_batches as common  # noqa:E402


def run(t, n):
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
    n = opts.parse_args().rows
    if not 2400 <= n <= 1000000 or n % 8:
        opts.error("使用 2,400 到 1,000,000 之间的 8 的倍数")
    t = queue.Queue()
    try:
        t.setUp()
        run(t, n)
    finally:
        t.doCleanups()
