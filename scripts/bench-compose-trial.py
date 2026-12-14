"""Recompute one loan hypothesis against synthetic original snapshots, with optional local AI ranking."""

from __future__ import annotations

import argparse
from itertools import chain
import os
from pathlib import Path
import sys
from time import perf_counter
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import compose_trial_lab as lab, local_model, runtime, test_compose_trial  # noqa: E402


def samples(n):
    for i, cols in enumerate(lab.lab.COLUMNS):
        rows = lab.lab.stress_rows(i, n)
        if i == 2:
            cols = [*cols, *[v[0] for v in lab.EXTRA]]
            rows = (
                [
                    *r,
                    ("7601" if r[-1] == "10101" else "10202") if r[1] == "0000000000" else r[-1],
                    r[-1],
                    "10",
                    "0.02",
                ]
                for r in rows
            )
        yield lab.lab.csv_bytes(chain([cols], rows))


def exercise(t, n, model):
    start = perf_counter()
    snap = list(samples(n))

    def key(j):
        return ["001", f"{j:010d}", lab.lab.DAY, "CNY"]

    # Probe the start and end of the registered file and check every other target for changes.
    history = lab.lab.csv_bytes(
        chain(
            [[*lab.KEYS, "principal"]],
            (key(j) + ["1881.55" if j == 0 else "2005.55" if j == n - 1 else "2006.55"] for j in range(n)),
        )
    )
    proof = lab.lab.csv_bytes(
        [
            [*lab.KEYS, "balance_yuan", "before_yuan"],
            key(0) + ["1881.55", "2006.55"],
            key(n - 1) + ["2006.55", "2006.55"],
        ]
    )
    with (
        patch.object(lab, "inputs", return_value=snap),
        patch.object(lab, "report", return_value=history),
        patch.object(lab, "evidence", return_value=proof),
    ):
        t.data()
    ready = perf_counter()
    r = t.trial()
    if (
        r["counts"]["fixed"] != 1
        or r["counts"]["held"] != 1
        or r["counts"]["outsideChanged"]
        or r["counts"]["outside"] != n - 2
    ):
        raise AssertionError("全量或独立试算核对失败")
    if (
        r["component"]["memberCount"] != 4
        or r["component"]["otherMembersChanged"]
        or sorted(v["movement"] for v in r["rows"]) != ["-125", "0"]
    ):
        raise AssertionError("原行贡献异常")
    done = perf_counter()
    t.action["basis"] = "行内示例 T13 · 待查账载本金"
    p = t.attach()
    args = t.form | dict(form=p["form"])
    rec = t.op("save", t.maker, **args)
    if t.op("detail", t.maker, id=rec["id"])["proof"]["trialTrace"] != p["trialTrace"]:
        raise AssertionError("证据不一致")
    print(
        f"{n * 11:,} 行输入 · {n:,} 户 · {9 * n:,} 笔贡献 · 初跑与底稿准备 {ready - start:.2f}s · 试算 {done - ready:.2f}s · 调查存取 {perf_counter() - done:.2f}s · 首户消除 125 元，尾户保持相符，选外无变动",
        flush=True,
    )
    if not model:
        return
    with patch.object(local_model, "_request", wraps=local_model._request) as spy:
        rank = t.op("advise", t.maker, **args, model=True)
    messages = str([x.args[2]["messages"] for x in spy.call_args_list if x.args[1] == "/api/chat"])
    if "取数试算" not in messages or "正负相抵" not in messages or rank["mode"] == "规则研判":
        raise AssertionError("本机模型未完成受限排序")
    if any(
        v in messages
        for v in [
            t.p,
            t.action["basis"],
            t.action["candidate"],
            "CREDIT",
            "0000000000",
            "1881.55",
            "2006.55",
            t.run,
        ]
    ):
        raise AssertionError("不应向排序模型提供项目原文或标识")
    print(
        rank["mode"], rank["tips"][0]["name"], "已核对实际模型请求不含项目、取数假设、源列名、原值或访谈信息"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--customers", type=int, default=10000)
    parser.add_argument("--model", action="store_true")
    args = parser.parse_args()
    if not 2 <= args.customers <= 100000:
        parser.error("客户数应为 2 至 100,000")
    test = test_compose_trial.Trial()
    helper = None
    try:
        test.setUp()
        if args.model:
            os.environ.pop("RESOFT_OLLAMA_PORT", None)
            helper = runtime.start()
        exercise(test, args.customers, args.model)
    finally:
        test.doCleanups()
        if helper:
            helper.terminate()
            helper.wait(timeout=12)
