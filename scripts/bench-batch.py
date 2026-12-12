"""Offline, disposable load check. Run from a checkout with python3 scripts/bench-batch.py."""

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import batches, materials, workbench  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=100000)
    count = parser.parse_args().rows
    if not 10 <= count <= 1_000_000:
        parser.error("每侧行数应为 10 至 1000000")
    os.environ["RESOFT_OLLAMA_PORT"] = "0"
    with tempfile.TemporaryDirectory() as root:
        s = workbench.Workbench(root)
        try:
            project = s.new_project("合成压测")["id"]
            docs = []
            for left in [True, False]:
                with tempfile.TemporaryFile() as f:
                    f.write(b"id,org,ccy,amt,flag\n")
                    for i in range(count):
                        amt = 10000000000000000000 + i + (1 if left and i % 137 == 0 else 0)
                        f.write(f"{i:09},{i % 90:03},CNY,{amt}.01,Y\n".encode())
                    size = f.tell()
                    f.seek(0)
                    docs.append(materials.store(s, project, "left.csv" if left else "right.csv", size, f))

            def pair(v):
                return dict(left=v, right=v)

            cfg = dict(
                name="合成压测",
                date="2026-11-30",
                mode="detail",
                scheme="双轨并行",
                left=dict(id=docs[0]["id"]),
                right=dict(id=docs[1]["id"]),
                value=pair("amt"),
                units=pair("元"),
                keys=[pair("id")],
                groups=[pair("org"), pair("ccy")],
                fields=[pair("flag")],
                rules=[
                    dict(id="A", field="id", check="unique", arg="", message="唯一"),
                    dict(id="B", field="flag", check="enum", arg="Y|N", message="枚举"),
                ],
            )
            start = time.monotonic()
            key = batches.submit(s, project, dict(actor="压测", config=cfg))["id"]
            while (row := batches.detail(s, project, key))["state"] in batches.RUNNING:
                time.sleep(0.1)
            elapsed = time.monotonic() - start
            assert row["state"] == "ready", row["step"]
            summary = row["summary"]
            assert (
                summary["total"] == count
                and summary["diff"] == (count + 136) // 137
                and summary["failures"] == 0
            ), summary
            first = batches.handle(s, dict(project=project, id=key, op="records", filter="diff", size=1))
            assert first["items"][0]["delta"] == "1"
            print(
                json.dumps(
                    dict(
                        rowsEach=count,
                        seconds=round(elapsed, 2),
                        fileMB=round(batches.result(s, project, key).stat().st_size / 1048576, 1),
                        diff=summary["diff"],
                        groups=summary["groupCount"],
                        tickets=len(row["links"]),
                    )
                )
            )
        finally:
            s.workers.shutdown()


if __name__ == "__main__":
    main()
