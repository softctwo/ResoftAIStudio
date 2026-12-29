#!/usr/bin/env python3
"""合成千万行质量、勾稽与报文核对压测。只使用临时目录和合成数据。作者：张彦龙。"""

from __future__ import annotations

import argparse
import json
import os
import resource
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("RESOFT_OLLAMA_PORT", "0")

from server import batches, cross, cross_demo, materials, quality, workbench  # noqa: E402


def rss_mib():
    # Linux ru_maxrss 单位是 KiB。
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2)


def write_lines(path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(header + "\n")
        buf = []
        for row in rows:
            buf.append(row)
            if len(buf) >= 8000:
                handle.write("\n".join(buf) + "\n")
                buf.clear()
        if buf:
            handle.write("\n".join(buf) + "\n")
    return path.stat().st_size


def store(service, project, path):
    with path.open("rb") as handle:
        return materials.store(service, project, path.name, path.stat().st_size, handle)


def wait_quality(service, project, key):
    while True:
        run = quality.handle(service, dict(project=project, op="detail", id=key))
        if run["state"] not in ("queued", "running", "stopping"):
            return run
        time.sleep(0.2)


def wait_wire(service, project, key):
    while True:
        item = batches.handle(service, dict(op="detail", actor="压测", project=project, id=key))
        if item["state"] not in batches.RUNNING:
            return item
        time.sleep(0.2)


def bench_quality(folder, rows):
    service = workbench.Workbench(folder / "quality")
    try:
        project = service.new_project("合成质量体量")["id"]
        path = folder / "quality.csv"
        started = time.monotonic()
        size = write_lines(
            path,
            "id,branch,ccy,amt",
            (f"{n:08d},{n % 100:03d},CNY,{n}.10" for n in range(rows)),
        )
        generated = time.monotonic() - started
        material = store(service, project, path)
        plan = dict(
            name="明细校验",
            keys=["id"],
            rules=[
                dict(id="R1", field="amt", check="money", arg="", message="核对金额"),
                dict(id="R2", field="ccy", check="enum", arg="CNY|USD", message="核对币种"),
                dict(id="R3", field="id", check="required", arg="", message="核对编号"),
            ],
        )
        args = dict(project=project, plan=plan, actor="压测", source=dict(id=material["id"]))
        run_start = time.monotonic()
        digest = quality.handle(service, dict(op="check", **args))["digest"]
        key = quality.handle(service, dict(op="submit", confirmed=True, digest=digest, **args))["id"]
        run = wait_quality(service, project, key)
        elapsed = time.monotonic() - run_start
        if run["state"] != "ready":
            raise RuntimeError(run.get("step") or run["state"])
        if run["summary"]["rows"] != rows:
            raise RuntimeError("质量测试行数与合成输入不一致")
        proof = Path(folder / "quality" / project / "quality" / (key + ".sqlite3"))
        return dict(
            name="quality",
            rows=rows,
            bytes=size,
            generateSeconds=round(generated, 2),
            seconds=round(elapsed, 2),
            peakRssMiB=rss_mib(),
            proofMiB=round(proof.stat().st_size / 1024**2, 2) if proof.is_file() else None,
            issues=run["summary"]["issues"],
        )
    finally:
        service.workers.shutdown()


def bench_cross(folder, detail_rows):
    if detail_rows % 10:
        raise ValueError("勾稽逐笔行数须能被 10 整除")
    groups = detail_rows // 10
    service = workbench.Workbench(folder / "cross")
    try:
        project = service.new_project("合成勾稽体量")["id"]
        files = {
            "A": (
                "报告日,报送机构,币种,贷款余额,对公余额,业务笔数",
                (f"20260930,{i:06d},CNY,10000,5000,10" for i in range(groups)),
            ),
            "B": (
                "业务日,机构号,原币,借据号,客群,余额分",
                (
                    f"20260930,{i:06d},CNY,L{i}{k},{'零售' if k % 2 else '对公'},100000"
                    for i in range(groups)
                    for k in range(10)
                ),
            ),
            "C": (
                "账期,机构,币别,本金万元,利息万元",
                (f"20260930,{i:06d},CNY,0.99,0.01" for i in range(groups)),
            ),
        }
        started = time.monotonic()
        bindings = {}
        total_bytes = 0
        for alias, (header, lines) in files.items():
            path = folder / f"{alias}.csv"
            total_bytes += write_lines(path, header, lines)
            material = store(service, project, path)
            bindings[alias] = dict(id=material["id"])
        generated = time.monotonic() - started
        body = dict(
            project=project, bindings=bindings, plan=cross_demo.plan(), parent="", actor="压测"
        )
        run_start = time.monotonic()
        digest = cross.handle(service, dict(op="check", **body))["digest"]
        key = cross.handle(service, dict(op="submit", digest=digest, confirmed=True, **body))["id"]
        while True:
            run = cross.handle(service, dict(op="detail", project=project, id=key))
            if run["state"] not in ("queued", "running", "stopping"):
                break
            time.sleep(0.2)
        elapsed = time.monotonic() - run_start
        if run["state"] != "ready":
            raise RuntimeError(run.get("step") or run["state"])
        summary = run["summary"]
        if summary["rows"] != groups * 12 or summary["checks"] != groups * 5:
            raise RuntimeError("勾稽行数或核对次数与合成输入不一致")
        proof = Path(folder / "cross" / project / "quality" / (key + ".sqlite3"))
        return dict(
            name="cross",
            rows=summary["rows"],
            detailRows=detail_rows,
            groups=groups,
            bytes=total_bytes,
            generateSeconds=round(generated, 2),
            seconds=round(elapsed, 2),
            peakRssMiB=rss_mib(),
            proofMiB=round(proof.stat().st_size / 1024**2, 2) if proof.is_file() else None,
            issues=summary["issues"],
            checks=summary["checks"],
        )
    finally:
        service.workers.shutdown()


def bench_wire(folder, rows, width=7):
    service = workbench.Workbench(folder / "wire", seed_examples=False)
    try:
        project = service.new_project("合成报文")["id"]
        fields = ["ORG", "ACCT", "DAY", "CCY", "RATE", "STATUS", "DUE"] + [f"F{i}" for i in range(7, width)]

        def make(name, left):
            path = folder / name
            delim = "|" if left else ","

            def rows_iter():
                for i in range(rows):
                    values = [
                        f"{i % 10:03d}",
                        f"{i // 10:08d}",
                        "20261130",
                        "CNY",
                        "2.51" if left and i % 997 == 0 else "2.5",
                        "1" if left and i % 359 == 0 else "01",
                        "20260110",
                        *(["A"] * (width - 7)),
                    ]
                    yield delim.join(values)

            header = delim.join(fields) if not left else None
            with path.open("w", encoding="utf-8", newline="") as handle:
                if header:
                    handle.write(header + "\n")
                buf = []
                for row in rows_iter():
                    buf.append(row)
                    if len(buf) >= 8000:
                        handle.write("\n".join(buf) + "\n")
                        buf.clear()
                if buf:
                    handle.write("\n".join(buf) + "\n")
            return path

        started = time.monotonic()
        left = make("now.dat", True)
        right = make("then.csv", False)
        generated = time.monotonic() - started
        left_doc = store(service, project, left)
        right_doc = store(service, project, right)
        plan = dict(
            date="2026-11-30",
            scheme="历史报送",
            name="报文基准测试",
            left=dict(id=left_doc["id"], names=fields, delimiter="|"),
            right=dict(id=right_doc["id"], names=[], delimiter=","),
            columns=[
                dict(left=k, right=k, kind=m)
                for k, m in zip(
                    fields,
                    ["key", "key", "day", "currency", "number", "text", "calendar"] + ["text"] * (width - 7),
                    strict=True,
                )
            ],
        )
        run_start = time.monotonic()
        preview = batches.handle(service, dict(op="wireCheck", actor="压测", project=project, plan=plan))
        task = batches.handle(
            service,
            dict(op="wireSubmit", actor="压测", project=project, plan=plan, stamp=preview["stamp"], confirmed=True),
        )
        item = wait_wire(service, project, task["id"])
        elapsed = time.monotonic() - run_start
        if item["state"] != "ready":
            raise RuntimeError(item.get("step") or item["state"])
        info = item["summary"]
        if info["total"] != rows or info["wire"]["paired"] != rows:
            raise RuntimeError("报文核对行数与合成输入不一致")
        return dict(
            name="wire",
            rows=rows,
            columns=width,
            bytes=left.stat().st_size + right.stat().st_size,
            generateSeconds=round(generated, 2),
            seconds=round(elapsed, 2),
            peakRssMiB=rss_mib(),
            issues=info["diff"],
            marks=info["wire"]["diff"],
        )
    finally:
        service.workers.shutdown()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=10_000_000)
    parser.add_argument("--only", choices=("quality", "cross", "wire", "all"), default="all")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if not 10 <= args.rows <= 20_000_000:
        parser.error("请输入 10 到 20000000 行")
    report = dict(rows=args.rows, benches=[])
    with tempfile.TemporaryDirectory(prefix="rp-volume-") as tmp:
        folder = Path(tmp)
        jobs = []
        if args.only in ("quality", "all"):
            jobs.append(lambda: bench_quality(folder, args.rows))
        if args.only in ("cross", "all"):
            detail = args.rows if args.rows % 10 == 0 else args.rows - (args.rows % 10)
            jobs.append(lambda: bench_cross(folder, detail))
        if args.only in ("wire", "all"):
            jobs.append(lambda: bench_wire(folder, args.rows))
        for job in jobs:
            item = job()
            report["benches"].append(item)
            print(json.dumps(item, ensure_ascii=False), flush=True)
    report["peakRssMiB"] = rss_mib()
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        args.report.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
