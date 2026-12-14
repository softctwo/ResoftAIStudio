"""Reversed control, two equal-and-opposite channel differences and an otherwise matching population."""

import argparse
import os
from pathlib import Path
import sys
from time import perf_counter
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import test_blend_check, blend_check_lab as lab, local_model, runtime  # noqa: E402


def controls(n):
    yield lab.HEAD
    for j in reversed(range(n)):
        drift = j == n - 1
        yield [
            "001",
            f"{j:010d}",
            lab.source.DAY,
            "CNY",
            "2006.55",
            "9",
            "1135.30" if drift else "1260.30",
            "428.03" if drift else "303.03",
            "443.22",
            "3",
            "2",
            "4",
        ]


def verify(t, n, model):
    raw = t.params_for()
    aliases = {s["system"]: s["alias"] for s in t.layout["sources"]}
    for i, (_, name, *_) in enumerate(lab.source.SOURCE):
        rows = [lab.source.COLUMNS[i], *lab.source.stress_rows(i, n)]
        raw["bindings"][aliases[name]] = t.put(lab.source.csv_bytes(rows), name + "样本")
    raw["baseline"] = t.put(lab.source.csv_bytes(controls(n)), "外部合成底稿")
    start = perf_counter()
    v = t.call("agentBlendCheck", **raw)
    e = v["result"]
    assert [e[k] for k in ("paired", "different", "partErrors", "offset")] == [n, 0, 2, 1], e["state"]
    found = e["metrics"][0]["examples"]["总额相同但分路抵消"][0]
    assert (found["line"], found["baseline"]) == (n + 1, 2)
    print(
        f"{n * 11:,} 行输入，{n:,} 行独立凭据，试算并归档耗时 {perf_counter() - start:.2f}s。"
        f"主表第 {n + 1} 行与凭据第 2 行的合计一致，两路各有一处差异，相互抵消。",
        flush=True,
    )
    if not model:
        return
    with patch.object(local_model, "_request", wraps=local_model._request) as spy:
        advice = t.call("agentBlendCheckAsk", **t.k, check=v["id"], model=True)
    messages = str([x.args[2]["messages"] for x in spy.call_args_list if x.args[1] == "/api/chat"])
    if (
        advice["mode"] != "本机模型排序"
        or "分路抵消" not in messages
        or any(
            x in messages for x in ["principal", "2006.55", v["id"], raw["basis"], "网贷系统", "凭据第 2 行"]
        )
    ):
        raise AssertionError("组合研判排序或模型输入检查未通过")
    print(advice["mode"], advice["items"][0]["topic"], "已核对请求正文仅含类别与计数")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--customers", type=int, default=2000)
    parser.add_argument("--model", action="store_true")
    args = parser.parse_args()
    if not 2 <= args.customers <= 25000:
        parser.error("客户数应在 2 至 25000 之间")
    case = test_blend_check.Check()
    helper = None
    try:
        case.setUp()
        if args.model:
            os.environ.pop("RESOFT_OLLAMA_PORT", None)
            helper = runtime.start()
        verify(case, args.customers, args.model)
    finally:
        case.doCleanups()
        if helper:
            helper.terminate()
            helper.wait(timeout=15)
