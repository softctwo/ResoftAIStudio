"""Validate large GB18030 data files against a CSV baseline using only generated data."""

from argparse import ArgumentParser
from pathlib import Path
import sys
from tempfile import TemporaryFile
from time import perf_counter, sleep

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import materials, test_wire_fixed as tests, batches  # noqa:E402


def run(t, n):
    plan = t.plan()
    with TemporaryFile() as raw, TemporaryFile() as baseline:
        prefix = f"20261130{n:08d}".encode()
        raw.write(b"H" + prefix + b"\r\n")
        baseline.write((",".join(tests.BIZ) + "\n").encode("utf-8-sig"))
        for i in range(n):
            k = f"{i // 100:06d}"
            org = f"{i % 100:03d}"
            different = i % 431 == 0
            money = i % 997 == 0
            amount = i % 100000
            name = "机构乙" if different else "机构甲"
            raw.write(
                tests.pack([org, k, name, str(amount + int(money)), "CNY", tests.DAY], "gb18030", "bytes")
                + b"\r\n"
            )
            baseline.write(f"{org},{k},机构甲,{amount},CNY,20261130\n".encode())
        raw.write(b"T" + prefix + b"\r\n")
        size = raw.tell()
        for stream, side, filename in ((raw, "left", "sample.dat"), (baseline, "right", "base.csv")):
            length = stream.tell()
            stream.seek(0)
            doc = materials.store(t.s, t.p, filename, length, stream)
            plan[side]["id"] = doc["id"]
    for k in ("head", "tail"):
        plan["left"]["fixed"][k]["width"] = 8
    start = perf_counter()
    form = t.call("wireCheck", plan=plan)
    args = t.call("wireSubmit", plan=plan, stamp=form["stamp"], confirmed=True)
    while (item := t.call("detail", **args))["state"] in batches.RUNNING:
        sleep(0.05)
    assert item["state"] == "ready", item["step"]
    end = perf_counter()
    result = item["summary"]
    profile = result["wire"]["fixed"]["left"]
    assert all(v["rows"] == n for v in profile["controls"])
    assert profile["rows"] == n and profile["padded"] == [0, n, n, n, 0, 0]

    def each(k):
        return (n - 1) // k + 1

    assert result["wire"]["diff"] == each(431) + each(997)
    assert result["diff"] == each(431) + each(997) - each(431 * 997)
    last = t.call("wireSlice", **args, side="left", line=n + 1)
    assert last["fields"][1]["raw"] == f"{(n - 1) // 100:06d}  "
    print(
        f"定长 GB18030 与 CSV 各 {n:,} 行 · DAT {size:,} B · 文件头尾笔数一致 · {result['diff']:,} 笔 {result['wire']['diff']:,} 处差异 · {end - start:.2f}s · 原件末行定位 {perf_counter() - end:.2f}s"
    )


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--rows", type=int, default=20000)
    args = parser.parse_args()
    if not 1 <= args.rows <= 1000000:
        parser.error("请选择 1 至 1,000,000 行")
    t = tests.Fixed()
    try:
        t.setUp()
        run(t, args.rows)
    finally:
        t.doCleanups()
