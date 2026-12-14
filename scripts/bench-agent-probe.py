"""Generate three full-key snapshots and an independent, reversed control. No customer source files."""

import argparse
import os
from pathlib import Path
import sys
from time import perf_counter
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import probe_lab as lab, test_agent_probe, local_model, runtime  # noqa: E402


def verify(t, count, model):
    t.accept()
    rows = [[], [], [], []]
    for n in range(count):
        key = [f"{n:010d}", lab.DAY, "CNY" if n % 5 else "USD"]
        a = 8123456 + n
        rows[n % 3].append([*key, str(a)] + ([str(a + (137 if n == 2 else 0))] if n % 3 == 2 else []))
        rows[3].append([*key, f"{a // 100}.{a % 100:02d}"])
    rows[3].reverse()
    args = t.request(rows)
    start = perf_counter()
    result = t.perform(args)
    evidence = result["evidence"]
    assert evidence["covered"] and evidence["baseline"]["comparable"] == count
    net = next(x for x in evidence["branches"] if x["scene"] == t.web)
    assert net["contrast"] and sorted(v["different"] for v in net["columns"]) == [0, 1]
    proof = next(c for c in net["columns"] if c["option"] == net["contrast"])
    assert next(iter(proof["against"].values())) == dict(line=2, baseline=count - 1, count=1)
    print(
        f"三套系统 {count:,} 行 · 对照逆序 {count:,} 行 · 核样与归档 {perf_counter() - start:.2f}s · 唯一区分证据 源第 2 行 / 对照第 {count - 1:,} 行",
        flush=True,
    )
    if not model:
        return
    clash = t.request()
    clash["bindings"][t.web] = t.upload(lab.overlap(), "重号样本")
    sample = t.perform(clash)
    with patch.object(local_model, "_request", wraps=local_model._request) as spy:
        advice = t.call("agentProbeModel", **t.pins, probe=sample["id"], model=True)
    messages = str([x.args[2]["messages"] for x in spy.call_args_list if x.args[1] == "/api/chat"])
    if (
        advice["mode"] != "本机模型排序"
        or "主键重号" not in messages
        or any(
            x in messages
            for x in [t.web, "unpaid_fen", "principal", "203.05", "网贷系统", "授权仅核对本金", sample["id"]]
        )
    ):
        raise AssertionError("核验追问排序或模型输入边界检查未通过")
    print(advice["mode"], advice["items"][0]["topic"], "模型仅收到风险类型与命中计数")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=10000)
    parser.add_argument("--model", action="store_true")
    args = parser.parse_args()
    if not 6 <= args.rows <= 100000:
        parser.error("请指定 6 到 100000 行")
    t = test_agent_probe.Probe()
    helper = None
    try:
        t.setUp()
        if args.model:
            os.environ.pop("RESOFT_OLLAMA_PORT", None)
            helper = runtime.start()
        verify(t, args.rows, args.model)
    finally:
        t.doCleanups()
        if helper:
            helper.terminate()
            helper.wait(timeout=15)
