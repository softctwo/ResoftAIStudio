"""Benchmark ambiguous names and version review using only generated Mapping workbooks."""

import argparse
import os
from pathlib import Path
import runpy
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import mapping_store, test_delta_mapping as fixture, local_model  # noqa:E402
from unittest.mock import patch  # noqa:E402


def bench(t, n, use_model):
    sample = runpy.run_path(str(Path(__file__).with_name("bench-survey.py")))["fixture"]
    raw = sample(n)
    mapping_store.save(t.s, t.p, raw, 0, "变更前")
    raw["sheets"][3]["rows"][2][5] = "直取"
    mapping_store.save(t.s, t.p, raw, 1, "变更后")
    body = t.setup("BAL_01")
    started = perf_counter()
    menu = t.op("mapIndex", **body, version=1)
    found = perf_counter()
    assert len(menu["scenes"]) == 2 * n and menu["fit"]["金额1"]["scenes"] == 2 * n
    cfg = dict(
        version=1, scene=menu["scene"], links=[dict(topic="金额1", target=menu["fit"]["金额1"]["target"])]
    )
    proof = t.attach(body, cfg)
    reference = perf_counter()
    assert proof["mapTrace"]["changed"] == 1
    saved = t.op("save", **body)
    assert t.op("detail", id=saved["id"])["proof"]["digest"] == proof["digest"]
    end = perf_counter()
    print(
        f"{2 * n:,} 场景 · {100 * n:,} 行映射 · 定位同名 {2 * n:,} 处用时 {found - started:.3f}s · 差异核查及关联 {reference - found:.3f}s · 保存回读 {end - reference:.3f}s"
    )
    if use_model:
        with patch.object(local_model, "_request", wraps=local_model._request) as spy:
            result = t.op("advise", **body, model=True)
        chats = [c.args[2]["messages"] for c in spy.call_args_list if c.args[1] == "/api/chat"]
        assert chats and result["mode"] != "规则研判"
        context = str(chats)
        for word in ("LOAN_A", "BAL_01", "生产作业单", "ORG_NO", "多表合成工作簿", t.p):
            assert word not in context
        assert "映射核对" in context
        assert result["tips"][0]["name"] == "日期或版本差异"
        print(result["mode"], "· 首选", result["tips"][0]["name"], "· 仅传核查统计与候选类型")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--tables", type=int, default=30)
    parser.add_argument("--model", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.tables <= 240:
        parser.error("请选择 1 至 240 张目标表")
    t = fixture.Lineage()
    helper = None
    try:
        t.setUp()
        if args.model:
            from server import runtime

            os.environ.pop("RESOFT_OLLAMA_PORT", None)
            helper = runtime.start()
        bench(t, args.tables, args.model)
    finally:
        t.doCleanups()
        if helper:
            helper.terminate()
            helper.wait(timeout=12)
