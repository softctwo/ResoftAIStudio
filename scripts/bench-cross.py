"""Measure two rounds of the real cross-table worker on isolated synthetic files."""

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import cross, cross_demo, materials, workbench  # noqa: E402


def dataset(groups, stage):
    yield (
        "A",
        "报告日,报送机构,币种,贷款余额,对公余额,业务笔数",
        (f"20260930,{i:06},CNY,10000,5000,10" for i in range(groups)),
    )
    yield (
        "B",
        "业务日,机构号,原币,借据号,客群,余额分",
        (
            f"20260930,{i:06},CNY,L{i}{k},{'零售' if k % 2 else '对公'},{100000 + int(stage == 1 and k == 0 and i % 137 == 0)}"
            for i in range(groups)
            for k in range(10)
        ),
    )
    yield "C", "账期,机构,币别,本金万元,利息万元", (f"20260930,{i:06},CNY,0.99,0.01" for i in range(groups))


def benchmark(service, groups):
    parent = ""
    project = service.new_project("合成勾稽")["id"]
    for stage in (1, 2):
        bindings = {}
        for alias, header, lines in dataset(groups, stage):
            with tempfile.TemporaryFile() as f:
                f.write((header + "\n").encode("utf-8-sig"))
                f.writelines((s + "\n").encode() for s in lines)
                size = f.tell()
                f.seek(0)
                material = materials.store(service, project, alias + ".csv", size, f)
            bindings[alias] = dict(id=material["id"])
        body = dict(
            project=project, bindings=bindings, plan=cross_demo.plan(), parent=parent, actor="性能验证"
        )
        start = time.monotonic()
        digest = cross.handle(service, dict(op="check", **body))["digest"]
        key = cross.handle(service, dict(op="submit", digest=digest, confirmed=True, **body))["id"]
        while True:
            run = cross.handle(service, dict(op="detail", project=project, id=key))
            if run["state"] not in ("queued", "running", "stopping"):
                break
            time.sleep(0.1)
        seconds = time.monotonic() - start
        assert run["state"] == "ready", run["step"]
        expected = 2 * ((groups + 136) // 137)
        summary = run["summary"]
        assert summary["checks"] == groups * 5 and summary["rows"] == groups * 12
        assert summary["issues"] == (expected if stage == 1 else 0) and len(run["tickets"]) == 2
        if stage == 2:
            assert summary["coverage"]["covered"] and summary["changes"]["本轮消除"] == expected
        proof = service.root / project / "quality" / (key + ".sqlite3")
        query_start = time.monotonic()
        page = cross.handle(service, dict(project=project, id=key, op="rows", state="all"))
        assert len(page["items"]) == 25
        print(
            json.dumps(
                dict(
                    stage=stage,
                    rows=summary["rows"],
                    groups=groups,
                    checks=summary["checks"],
                    changes=summary["changes"],
                    seconds=round(seconds, 2),
                    proofMiB=round(proof.stat().st_size / 1024**2, 2),
                    firstPageSeconds=round(time.monotonic() - query_start, 2),
                ),
                ensure_ascii=False,
            ),
            flush=True,
        )
        parent = key


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--groups", type=int, default=10000)
    groups = parser.parse_args().groups
    if not 10 <= groups <= 100000:
        parser.error("分组数应在 10 到 100000 之间")
    os.environ["RESOFT_OLLAMA_PORT"] = "0"
    with tempfile.TemporaryDirectory() as folder:
        service = workbench.Workbench(folder)
        try:
            benchmark(service, groups)
        finally:
            service.workers.shutdown()
