"""Verify every classified rule/key pair from two independently ordered files in a temporary project."""

from argparse import ArgumentParser
from collections import Counter
import csv
from io import TextIOWrapper
import json
from pathlib import Path
import sys
from tempfile import TemporaryFile
from time import perf_counter, sleep
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import materials, batches, test_quality_wire as cases, test_quality as qa, test_wire as wire  # noqa:E402


def await_run(test, ident):
    while (run := test.call("detail", id=ident))["state"] in batches.RUNNING:
        sleep(0.1)
    assert run["state"] == "ready", run["step"]
    return run


def verify(t, n, rate, mirror, sample=False):
    w = t.w
    plan = w.plan(
        columns=[
            wire.column("unit", "key"),
            wire.column("id", "key", "loan"),
            wire.column("amt", "money", "bal"),
        ]
    )
    expected = {}
    for i in range(0, n, rate):
        expected[i] = ("same", "left", "right", "different")[(i // rate) % 4]
    counts = Counter(expected.values())
    for left, side in ((True, "left"), (False, "right")):
        with TemporaryFile() as handle:
            handle.write(b"unit,id,amt\n" if left else b"unit,loan,bal\n")
            for i in range(n) if left else reversed(range(n)):
                kind = expected.get(i)
                amount = "-1.24" if kind in ("same", side, "different") else "1.24"
                if not left and kind == "different":
                    amount = "-2.48"
                handle.write(f"{i % 13:03},{i:08},{amount}\n".encode())
            size = handle.tell()
            handle.seek(0)
            plan[side] = {"id": materials.store(t.service, t.project, side + ".csv", size, handle)["id"]}
    start = perf_counter()
    stamp = w.call("wireCheck", plan=plan)["stamp"]
    batch = await_run(w, w.call("wireSubmit", confirmed=True, stamp=stamp, plan=plan)["id"])
    assert batch["diff"] == len(expected) - counts["same"]
    before = perf_counter()
    tests = {}
    for side, k, m in (("left", "id", "amt"), ("right", "loan", "bal")):
        q = qa.config(qa.rule("nonnegative", m), qa.rule("required", k, id="B"), keys=["unit", k])
        if mirror and side == "right":
            moment = perf_counter()
            draft = t.call("twinDraft", id=tests["left"])
            assert not draft["holds"] and len(draft["mirror"]["fields"]) == 3
            assert draft["plan"]["keys"] == q["keys"]
            assert [r["field"] for r in draft["plan"]["rules"]] == [m, k]
            request = dict(
                plan=draft["plan"],
                source=draft["source"],
                mirror={k: draft["mirror"][k] for k in ("id", "token")},
            )
            request.update(digest=t.call("check", **request)["digest"], confirmed=True)
            print(f"核实列对应、读取对侧样本和生成后预检 {perf_counter() - moment:.3f}s", flush=True)
        else:
            request = t.prepare(t.pick(batch, side), q)
        run = await_run(t, t.call("submit", **request)["id"])
        assert run["issues"] == counts["same"] + counts["different"] + counts[side]
        tests[side] = run["id"]
    tested = perf_counter()
    args = dict(id=tests["right"], peer=tests["left"])
    data = t.call("twinReview", **args, result="same")
    stat = data["totals"]
    assert all(stat[k] == v for k, v in counts.items())
    assert stat["items"] == len(expected) and stat["consistent"] == data["rows"]["total"] == counts["same"]
    assert stat["matched"] == counts["same"] + counts["different"]
    first = perf_counter()
    print(
        f"双侧各 {n:,} 笔 · 倒序双键 · 原报文核对 {before - start:.2f}s · 独立测试 {tested - before:.2f}s · 筛选首屏 {first - tested:.3f}s",
        flush=True,
    )
    if stat["items"] > data["rows"]["size"]:
        size = data["rows"]["size"]
        last = (stat["items"] - 1) // size + 1
        page = t.call("twinReview", **args, token=data["token"], page=last)["rows"]
        assert len(page["items"]) == (stat["items"] - 1) % size + 1
        for r in page["items"]:
            i = int(json.loads(r["k"])[1])
            assert r["kind"] == expected[i] and (r["ll"], r["rl"]) == (i + 2, n - i + 1)
        print(
            f"末页 {last:,} · {len(page['items'])} 项 · 含底稿重验 {perf_counter() - first:.3f}s", flush=True
        )
        first = perf_counter()
    if sample:
        v = t.call("twinSample", **args, token=data["token"], limit=300)
        items = v["items"]
        assert len(set(r["k"] for r in items)) == len(items) == min(len(expected), 300)
        assert v["held"] == sum(v["skipped"].values()) == 0
        assert v["matched"] == v["available"] == len(expected)
        assert v["eligible"] == v["covered"] == len(counts)
        for r in items:
            unit, k = json.loads(r["k"])
            group = v["groups"][r["group"]]
            assert r["cost"] == 1 and r["refs"] == [r["group"]]
            assert group["kind"] == expected[int(k)] and unit == f"{int(k) % 13:03}"
        dist = [g["selected"] for g in v["groups"]]
        assert max(dist) - min(dist) <= 1
        print(
            f"按组抽查 {len(items)} 键 · 组内分布 {dist} · 含底稿重验、重新配对和排序 {perf_counter() - first:.3f}s",
            flush=True,
        )
        first = perf_counter()
        with (
            t.call(
                "twinSampleFile", **args, token=data["token"], limit=300, stamp=v["stamp"], confirmed=True
            ).stream as stream,
            ZipFile(stream) as z,
        ):
            assert v["stamp"].encode() in z.read("xl/worksheets/sheet1.xml")
            assert z.read("xl/worksheets/sheet3.xml").count(b"<row ") == len(items) + 1
        print(f"重新取样、核实同组顺序与摘要、生成并回读 Excel {perf_counter() - first:.3f}s", flush=True)
        first = perf_counter()
    with (
        t.call("twinFile", **args, confirmed=True, token=data["token"]).stream as handle,
        ZipFile(handle) as z,
    ):
        assert json.loads(z.read("核对依据.json"))["selected"] == len(expected)
        with z.open("核查明细.csv") as raw:
            reader = csv.reader(TextIOWrapper(raw, "utf-8-sig", newline=""))
            next(reader)
            for row in reader:
                unit, key = json.loads(row[1])
                i = int(key)
                assert unit == f"{i % 13:03}" and row[0] == "A01"
                assert row[2] == data["labels"][expected.pop(i)] and row[6:8] == [str(i + 2), str(n - i + 1)]
                assert json.loads(row[-1])[0]["right"] == "bal"
    assert not expected
    print(
        f"本次 {stat['leftHits']:,} · 基准 {stat['rightHits']:,} · 合并 {stat['items']:,} · 报文一致仍命中 {stat['consistent']:,} · 下载及逐条核实 {perf_counter() - first:.3f}s",
        flush=True,
    )


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--rows", type=int, default=20000)
    parser.add_argument("--rate", type=int, default=313)
    parser.add_argument("--mirror", action="store_true")
    parser.add_argument("--sample", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.rows <= 1_000_000 or args.rate < 1:
        parser.error("invalid row count or interval")
    t = cases.QualityWire()
    t.setUp()
    try:
        verify(t, args.rows, args.rate, args.mirror, args.sample)
    finally:
        t.doCleanups()
