"""Exercise 100,000 report cells per side with swapped axes in an isolated sandbox."""

from __future__ import annotations
from decimal import Decimal
from pathlib import Path
import argparse
import io
import sys
import time
import tempfile
import os

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import batches, materials, mapping_excel, workbench


def make(sheet, h, w, history):
    axis = list(range(w))
    order = list(range(1, h + 1))
    if history:
        axis.reverse()
        order.reverse()
    rows = [
        ["行码", "项目", *[f"科目{j}" for j in axis]],
        ["", "", *[f"C{j:02}" for j in axis]],
    ]
    for i in order:
        line = [f"{i:05}", f"指标{i}"]
        for j in axis:
            n = (i - 1) * w + j + 1
            if history:
                val = format(Decimal(n) / 1000000, "f")
            else:
                val = "" if n % 9137 == 0 else format(Decimal(n + (100 if n % 1234 == 0 else 0)) / 100, "f")
            line.append(val)
        rows.append(line)
    return mapping_excel.write_workbook([dict(name=sheet, rows=rows, headerRow=2, freeze="C3")])


def bench(service, h, w):
    p = service.new_project("表样压力测试")["id"]
    who = "合成验证"

    def call(op, **kw):
        return batches.handle(service, dict(op=op, actor=who, project=p) | kw)

    cfg = dict(
        name="合成表样",
        scheme="历史报送",
        date="2026-09-30",
        org="0003",
        report="EX-TEST",
        currency="CNY",
        units=dict(left="元", right="万元"),
        layouts={},
    )
    for s in ("left", "right"):
        t = time.monotonic()
        buf = make("EX", h, w, s == "right")
        u = time.monotonic()
        doc = materials.store(service, p, s + ".xlsx", len(buf), io.BytesIO(buf))
        cfg[s] = dict(id=doc["id"], sheet="EX")
        v = time.monotonic()
        found = call("gridInspect", source=cfg[s])
        cfg["layouts"][s] = found["options"][0]["layout"]
        print(
            s,
            len(buf),
            cfg["layouts"][s]["area"],
            "gen %.2fs register %.2fs inspect %.2fs" % (u - t, v - u, time.monotonic() - v),
            flush=True,
        )
    t = time.monotonic()
    pre = call("gridCheck", plan=cfg)
    assert pre["summary"]["matched"] == h * w and not pre["summary"]["needsNote"]
    u = time.monotonic()
    run = call("gridSubmit", plan=cfg, stamp=pre["stamp"], confirmed=True)
    v = time.monotonic()
    while time.monotonic() < v + 300:
        r = call("detail", id=run["id"])
        if r["state"] not in batches.RUNNING:
            break
        time.sleep(0.10)
    end = time.monotonic()
    assert r["state"] == "ready", r["step"]
    summary = r["summary"]
    print(summary["reasons"])
    assert summary["total"] == w * h
    assert summary["diff"] == sum(i % 9137 == 0 or i % 1234 == 0 for i in range(1, h * w + 1))
    cells = call("records", id=r["id"], filter="diff")
    if cells["items"]:
        pair = call("gridTrace", id=r["id"], k=cells["items"][0]["k"])
        assert pair["left"]["addr"] != pair["right"]["addr"]
    print(
        "preflight %.2fs recheck %.2fs compare %.2fs drill %.2fs"
        % (u - t, v - u, end - v, time.monotonic() - end)
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=5000)
    parser.add_argument("--cols", type=int, default=20)
    args = parser.parse_args()
    if not (2 <= args.rows <= 24998 and 2 <= args.cols <= 98 and args.rows * args.cols <= 100000):
        parser.error("Use 2–24998 rows, 2–98 columns and no more than 100,000 cells per sheet.")
    os.environ["RESOFT_OLLAMA_PORT"] = "0"
    with tempfile.TemporaryDirectory() as tmp:
        service = workbench.Workbench(tmp)
        try:
            bench(service, args.rows, args.cols)
        finally:
            service.workers.shutdown()
