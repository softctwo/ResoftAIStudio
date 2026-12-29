"""Measure source-only workbook preparation separately from independent business confirmation."""

from argparse import ArgumentParser
from pathlib import Path
import os
import sys
from time import perf_counter
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import test_meeting_trials as fixture, test_trial_seed as case, local_model, volume_limits  # noqa:E402


def wide(n):
    t = fixture.Verification()
    try:
        t.setUp()
        for i in range(n - 6):
            name = f"状态标识{i:03d}"
            t.input["table"]["fields"].append([f"T_{i:03d}", name, "VARCHAR(24)", "N", "N"])
            src = f"S_{i:03d}" if i else "BUSINESS_TYPE"
            if i:
                t.input["source"]["columns"].append([src, name, "VARCHAR(24)", "Y", "N"])
            t.input["text"] += f"\n{name}取自 ODS_LOAN.{src}，去掉首尾空格。"
        t.input["text"] += "\n业务确认结论：线下调整额取自 ODS_LOAN.MANUAL_AMT，原样报送，经批准补录后入库。"
        d = t.analyze()
        d["plan"]["picks"][5].update(
            action="采用", refs=[n + 7], rule="直取", field="MANUAL_AMT", ack=True, note="经确认补录后入库"
        )
        focus = f"T_{n - 7:03d}"
        start = perf_counter()
        r = t.op("trialSeed", t.eng, **d, day=case.DAY, limit=20, target=focus)
        created = perf_counter()
        assert len(r["targets"]) == n and any(v["field"] == focus for v in r["rows"][:4])
        book = case.Seed.file(t, d, r)
        saved = perf_counter()
        wb = fixture.read(book)
        assert not any(any(row[4:]) for row in wb[-1]["rows"][2:])
        assert len(r["inputs"][0]) == 20
        print(
            f"{n} 目标字段 · 20 个场景 · {r['amount']:,} 个合成输入格 · 生成 {created - start:.2f}s · 写入 {len(book):,} B 用时 {saved - created:.2f}s · 预期列空白"
        )
    finally:
        t.doCleanups()


def paired(model):
    t = case.Seed()
    try:
        t.setUp()
        d = t.ready()
        with patch.object(local_model, "_request", wraps=local_model._request) as spy:
            r = t.seed(d, model=model)
        if model:
            chats = [v.args[2]["messages"] for v in spy.call_args_list if v.args[1] == "/api/chat"]
            assert chats and "本地排序" in r["mode"]
            context = str(chats)
            for v in (t.p, "DIM_CLIENT", "AGENT", "ODS_LOAN", "CONTACT", "BRANCH_ID", case.DAY, "业务甲"):
                assert v not in context
            print(r["mode"], "· 优先", r["options"]["first"], "· 仅聚合类型和数量")
        book = t.file(d, r)
        raw = case.business_return(book)
        output = t.run_case(d, **fixture.upload(raw))
        assert output["header"]["state"] == "通过"
        print("双表输入", r["amount"], "格 · 独立手算验收", output["header"]["stats"]["passed"], "笔通过")
    finally:
        t.doCleanups()


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--fields", type=int, default=96)
    parser.add_argument("--model", action="store_true")
    a = parser.parse_args()
    limit = volume_limits.scene_fields()
    if not 20 <= a.fields <= limit:
        parser.error(f"请指定 20 至 {limit} 列")
    proc = None
    try:
        wide(a.fields)
        if a.model:
            from server import runtime

            os.environ.pop("RESOFT_OLLAMA_PORT", None)
            proc = runtime.start()
        paired(a.model)
    finally:
        if proc:
            proc.terminate()
            proc.wait(timeout=12)
