"""Synthetic, end-to-end worst-case two-round member comparison and optional local model boundary check."""

from __future__ import annotations
import argparse
import json
import os
import sys
from io import BytesIO
from pathlib import Path
from time import perf_counter
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import compose_practice as p, local_model, quality_members, runtime, test_quality_members as cases  # noqa: E402


def worst(w, n):
    """No overlap at all. The union, workbook and filter must include both tails."""

    def synthetic(suffix):
        data = p.samples()
        key = data[2][0][:4]
        for i, raw in enumerate(("10000", "10.00", "0.010000"), 2):
            data[i] = [[*key, suffix + str(k).zfill(7), raw] for k in range(i - 2, n, 3)]
        return [p.csv_bytes([header, *records]) for header, records in zip(p.COLUMNS, data, strict=True)]

    before = w.composed(inputs=synthetic("A"))
    after = w.composed(parent=before["id"], inputs=synthetic("B"))
    args, trace = w.request(after)
    if trace["fields"][0]["changes"]:
        raise AssertionError("两轮每路合计及键外条件应相同")
    started = perf_counter()
    last = (n * 2 - 1) // quality_members.PAGE + 1
    final = w.call("traceMoves", page=last, **args)
    expected = {"仅本轮": n, "仅上轮": n, "未变": 0}
    if (
        final["paired"] != n * 2
        or final["net"] != "0"
        or final["offset"] == "0"
        or final["matchedOffset"] != "0"
        or any(final["counts"][k] != v for k, v in expected.items())
        or not final["items"]
    ):
        raise AssertionError("最后一页或整笔核算有误")
    elapsed = perf_counter() - started
    started = perf_counter()
    file = w.call("traceMovesFile", **args, comparison=final["comparison"], confirmed=True)
    with file.stream as f:
        binary = f.read()
    with ZipFile(BytesIO(binary)) as z:
        data = z.read("xl/worksheets/sheet3.xml")
        if (
            z.testzip()
            or data.count(b"<row ") != 2 * n + 1
            or not all((side + str(n - 1).zfill(7)).encode() in data for side in "AB")
        ):
            raise AssertionError("核对表缺行或文件错误")
    print(
        f"两轮各 {n:,} 项 · 明细全部换键 · 合计不变 · {last} 页 · 尾页含完整重验 {elapsed:.2f}s · 五页 Excel {2 * n:,} 明细行 {len(binary):,} 字节 · 导出重验 {perf_counter() - started:.2f}s"
    )


def model(w):
    w.project = w.service.new_project("合成排序验证")["id"]
    args, _ = w.request(cases.exercise(w, cases.switch))
    report = w.call("traceMoves", **args)
    with patch.object(local_model, "_request", wraps=local_model._request) as spy:
        actual = w.call("traceOrder", **args, comparison=report["comparison"])
    bodies = [call.args[2] for call in spy.call_args_list if call.args[1] == "/api/chat"]
    if actual["warning"] or not actual["mode"].endswith("本机排序") or len(bodies) != 1:
        raise AssertionError("请检查本机模型和排序")
    safe = {"各类核对项数": {"同键换源": 2, "仅本轮": 1, "仅上轮": 1, "原文变化": 1}}
    if json.loads(bodies[0]["messages"][1]["content"]) != safe:
        raise AssertionError("传给模型的内容超出分类统计")
    if set(t["category"] for t in actual["items"]) != set(safe["各类核对项数"]):
        raise AssertionError("核查分类变化")
    print(actual["mode"], actual["items"][0]["category"], "只接收 4 类变化及计数")


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--records", type=int, default=quality_members.CAP)
    a.add_argument("--model", action="store_true")
    args = a.parse_args()
    if not 6 <= args.records <= quality_members.CAP:
        a.error("请指定每轮 6 至 12,000 项")
    w = cases.Members()
    helper = None
    try:
        w.setUp()
        worst(w, args.records)
        if args.model:
            os.environ.pop("RESOFT_OLLAMA_PORT", None)
            helper = runtime.start()
            model(w)
    finally:
        w.doCleanups()
        if helper:
            helper.terminate()
            helper.wait(timeout=15)
