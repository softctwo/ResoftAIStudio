"""Exercise historical and current SQL with the same synthetic snapshot and 300 keys."""

import argparse
import os
from unittest.mock import patch
from pathlib import Path
import sys
from tempfile import TemporaryFile
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import materials, test_delta_replay as fixture  # noqa:E402
from server.test_batches import pair  # noqa:E402


def bench(t, n, use_model):
    t.meeting()
    t.alter()
    ids = [i * n // 300 for i in range(300)]
    cfg = t.config(
        "\n".join(f"{i:09d},{(i + 1) * 100},B1" for i in ids),
        "\n".join(f"{i:09d},{i + 1},B2" for i in ids),
        "LOAN_ID,BALANCE,ORG_NO",
        keys=[pair("LOAN_ID")],
        value=pair("BALANCE"),
        fields=[pair("ORG_NO")],
    )
    run = t.start(cfg)
    items = [item for page in (1, 2) for item in t.items(run, filter="diff", page=page, size=150)]
    assert len(items) == 300
    b = t.work(t.scope(run, rows=items))
    link = t.plan(b)
    menu = t.op("mapIndex", **b, version=1)
    link["links"].append(dict(topic="字段1", target=menu["fit"]["字段1"]["target"]))
    trace = t.attach(b, link)["mapTrace"]
    with TemporaryFile() as f:
        f.write((fixture.HEADER + "\n").encode())
        for i in reversed(range(n)):
            f.write(f"{i:09d}, B1 ,{(i + 1) * 100},cny,0,2026-11-30,SELF\n".encode())
        size = f.tell()
        f.seek(0)
        material = materials.store(t.s, t.p, "源表.csv", size, f)
    cfg = dict(
        dual=True,
        keys=["LOAN_ID"],
        unit="元",
        currency="",
        basis="合成信贷快照 20261130",
        date="2026-11-30",
        mapping=trace["stamp"],
        bindings=[dict(key="ods_loan", source=dict(id=material["id"]))],
    )
    start = perf_counter()
    check = t.op("replayCheck", **b, config=cfg)
    executed = perf_counter()
    assert check["counts"] == {"关联版本吻合基准": 300, "两版无变化": 300}
    assert all(v["projected"] == n for v in check["editions"])
    assert all(v["line"] == n + 1 - int(r["key"][0]) for r in check["results"] for v in r["values"])
    attached = t.op("replayApply", **b, config=cfg, token=check["token"], confirmed=True)
    confirmed = perf_counter()
    b["form"] = attached["form"]
    saved = t.op("save", **b)
    copy = t.op("detail", id=saved["id"])
    assert copy["proof"]["replayTrace"]["stamp"] == check["stamp"]
    assert not list(t.s.root.glob(".replay-*"))
    end = perf_counter()
    print(
        f"同源 {n:,} 行 · {size:,} B · 300 笔 600 处 · 双版本加工 {executed - start:.2f}s · 确认 {confirmed - executed:.2f}s · 归档回读 {end - confirmed:.2f}s · 逐笔行号与取值通过"
    )

    if use_model:
        from server import local_model

        with patch.object(local_model, "_request", wraps=local_model._request) as spy:
            rank = t.op("advise", **b, model=True)
        context = str([c.args[2]["messages"] for c in spy.call_args_list if c.args[1] == "/api/chat"])
        assert rank["mode"] != "规则研判" and "同源回放" in context
        assert rank["tips"][0]["name"] == "日期或版本差异"
        for v in (t.p, "源表.csv", "ODS_LOAN", "LOAN_ID", "LEDGER_DAY", "ORG_NO", cfg["basis"]):
            assert v not in context
        print(rank["mode"], "·", rank["tips"][0]["name"], "· 仅传回放统计，不含项目列名与底稿")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=20000)
    parser.add_argument("--model", action="store_true")
    args = parser.parse_args()
    if not 300 <= args.rows <= 1000000:
        parser.error("回放样本支持 300 至 1,000,000 行")
    helper = None
    fixture_case = fixture.Replay()
    try:
        fixture_case.setUp()
        if args.model:
            from server import runtime

            os.environ.pop("RESOFT_OLLAMA_PORT", None)
            helper = runtime.start()
        bench(fixture_case, args.rows, args.model)
    finally:
        fixture_case.doCleanups()
        if helper:
            helper.terminate()
            helper.wait(timeout=12)
