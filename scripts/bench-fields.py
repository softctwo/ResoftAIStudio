"""Retrieve 1,200 exact text, numeric and calendar cells from an unordered independent source."""

import argparse
from pathlib import Path
import sys
from tempfile import TemporaryFile
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import materials, test_delta_fields as tf, test_wire as wire  # noqa:E402


def benchmark(t, n):
    ids = [int(i * n / 300) for i in range(300)]
    attrs = ["state", "rate", "start", "category"]
    columns = [wire.column("id", "key")] + [
        wire.column(k, t) for k, t in zip(attrs, ["text", "number", "calendar", "upper"], strict=True)
    ]

    def correct(i):
        return f"{i % 9:02d},{i}.200,2026-10-02,A"

    header = "id," + ",".join(attrs)
    plan = t.plan(
        "\n".join(f"{i:09d},NA,0,20261003,B" for i in ids),
        "\n".join(f"{i:09d},{correct(i)}" for i in ids),
        header,
        columns,
    )
    run = t.execute(plan)
    rows = [item for page in range(1, 4) for item in t.items(run, filter="diff", size=100, page=page)]
    assert len(rows) == 300
    b = t.work(t.scope(run, rows=rows))
    with TemporaryFile("w+b") as f:
        f.write(b"key,asof,code,interest,day,type\n")
        for i in range(n - 1, -1, -1):
            f.write(f"{i:09d},20261130,{i % 9:02d},{i}.2,20261002,a\n".encode())
        size = f.tell()
        f.seek(0)
        doc = materials.store(t.s, t.p, "source.csv", size, f)
    base = dict(
        source=dict(id=doc["id"]),
        basis="非现场模拟复核样本，逐笔独立复算",
        day="asof",
        keys=["key"],
        columns=["code", "interest", "day", "type"],
    )
    cfg = dict(asof=tf.DAY, fields=attrs, inputs=dict(base=base))
    start = perf_counter()
    trace = t.op("fieldScan", t.maker, **b, config=cfg)
    scan = perf_counter()
    assert not trace["blocked"] and trace["coverage"]["full"]
    assert trace["keys"] == 300 and trace["counts"] == {"本次偏离": 1200}
    assert trace["sources"][0]["stats"]["read"] == n
    assert trace["sources"][0]["stats"]["outside"] == n - 300
    assert {
        r["cells"]["base"]["line"]: r["cells"]["base"]["raw"]
        for r in trace["records"]
        if r["field"] == "state"
    } == {n - i + 1: f"{i % 9:02d}" for i in ids}
    applied = t.op("fieldApply", t.maker, **b, config=cfg, confirmed=True, token=trace["token"])
    apply = perf_counter()
    b["form"] = applied["form"]
    saved = t.op("save", t.maker, **b)
    stored = t.op("detail", id=saved["id"])["proof"]
    assert stored["fieldTrace"]["stamp"] == trace["stamp"] and stored["digest"] == applied["digest"]
    end = perf_counter()
    excel = t.op("excel", id=saved["id"])
    with excel.stream as stream:
        length = len(stream.read())
    print(
        f"{n:,} 行 · {size:,} B · 300 个业务键 / 1,200 处字段 · 扫描 {scan - start:.2f}s · 确认 {apply - scan:.2f}s · 保存及回读 {end - apply:.2f}s · 生成 {length:,} B 调查表 {perf_counter() - end:.2f}s"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=100000)
    count = parser.parse_args().rows
    if not 300 <= count <= 1_000_000:
        parser.error("请选择 300 至 100 万行")
    fixture = tf.FieldTrace()
    try:
        fixture.setUp()
        benchmark(fixture, count)
    finally:
        fixture.doCleanups()
