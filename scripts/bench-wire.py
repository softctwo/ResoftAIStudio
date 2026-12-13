"""Exercise wide non-monetary reporting files with exact identifiers and changing evidence."""

from argparse import ArgumentParser
from pathlib import Path
import sys
from time import perf_counter, sleep
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import batches, materials, workbench


def run(n, width):
    assert 10 <= n <= 1000000 and 7 <= width <= 512
    with TemporaryDirectory(prefix="rp-wire-") as tmp:
        s = workbench.Workbench(Path(tmp) / "db", seed_examples=False)
        try:
            project = s.new_project("合成报文")["id"]

            def call(op, **kwargs):
                return batches.handle(s, dict(op=op, actor="合成测试", project=project) | kwargs)

            fields = ["ORG", "ACCT", "DAY", "CCY", "RATE", "STATUS", "DUE"] + [
                f"F{i}" for i in range(7, width)
            ]

            def make(name, left):
                path = Path(tmp) / name
                with path.open("w", encoding="utf8", newline="") as f:
                    if not left:
                        f.write(",".join(fields) + "\n")
                    tail = ["A" for _ in fields[7:]]
                    for i in range(n):
                        values = [
                            f"{i % 10:03}",
                            f"{i // 10:08}",
                            "20261130",
                            "CNY",
                            "2.51" if left and i % 997 == 0 else "2.5",
                            "1" if left and i % 359 == 0 else "01",
                            "20260110",
                            *tail,
                        ]
                        f.write(("|" if left else ",").join(values) + "\n")
                with path.open("rb") as fd:
                    doc = materials.store(s, project, name, path.stat().st_size, fd)
                    return dict(id=doc["id"], names=fields if left else [], delimiter="|" if left else ",")

            plan = dict(
                date="2026-11-30",
                scheme="历史报送",
                name="报文基准测试",
                left=make("now.dat", True),
                right=make("then.csv", False),
                columns=[
                    dict(left=k, right=k, kind=m)
                    for k, m in zip(
                        fields,
                        ["key", "key", "day", "currency", "number", "text", "calendar"]
                        + ["text"] * (width - 7),
                        strict=True,
                    )
                ],
            )
            start = perf_counter()
            preview = call("wireCheck", plan=plan)
            task = call("wireSubmit", plan=plan, stamp=preview["stamp"], confirmed=True)
            while (item := call("detail", **task))["state"] in batches.RUNNING:
                sleep(0.12)
            assert item["state"] == "ready", item["step"]
            info = item["summary"]
            cells = call("wireCells", **task, index=5)

            def every(m):
                return (n - 1) // m + 1

            assert info["total"] == n and info["wire"]["paired"] == n
            assert info["wire"]["diff"] == every(359) + every(997) and cells["total"] == every(359)
            assert info["diff"] == every(359) + every(997) - every(359 * 997)
            assert cells["items"][0]["left"] == "1" and cells["items"][0]["right"] == "01"
            assert cells["items"][0]["ll"] == 1 and cells["items"][0]["rl"] == 2
            print(
                f"{n:,} 行 × 两侧 · 每侧 {width} 列 · {n * (width - 3):,} 处核对 · {info['diff']:,} 个异常业务键 · {info['wire']['diff']:,} 处字段差异 · {perf_counter() - start:.2f}s"
            )
        finally:
            s.workers.shutdown()


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--rows", type=int, default=20000)
    parser.add_argument("--columns", type=int, default=25)
    args = parser.parse_args()
    run(args.rows, args.columns)
