"""Rerun two source-backed checks on inverted files. Verify every selected record and the model boundary."""

from argparse import ArgumentParser
from io import BytesIO
import json
import os
from pathlib import Path
import sys
from time import perf_counter, sleep
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import batches, local_model, test_delta_quality, test_quality as qa, test_wire as wire  # noqa:E402


def finish(test, ident):
    while (result := test.call("detail", id=ident))["state"] in batches.RUNNING:
        sleep(0.05)
    assert result["state"] == "ready", result["step"]
    return result


def exercise(t, n, model):
    tests = t.t
    w = tests.w
    keys = [i * n // 300 for i in range(300)]
    wanted = set(keys)

    def content(order):
        return "\n".join(f"PRIVATE{i:07d}," + ("-865.42" if i in wanted else "7.21") for i in order)

    plan = w.plan(
        a=content(range(n)),
        b=content(reversed(range(n))),
        header="id,restricted_column",
        columns=[wire.column("id", "key"), wire.column("restricted_column", "money")],
    )
    start = perf_counter()
    stamp = w.call("wireCheck", plan=plan)["stamp"]
    run = finish(w, w.call("wireSubmit", confirmed=True, stamp=stamp, plan=plan)["id"])
    assert run["diff"] == 0
    case = qa.config(
        qa.rule("nonnegative", "restricted_column", id="Q-01"),
        qa.rule("range", "restricted_column", "0|1000", id="Q-02"),
    )
    a = finish(tests, tests.call("submit", **tests.prepare(tests.pick(run), case))["id"])
    draft = tests.call("twinDraft", id=a["id"])
    template = dict(
        source=draft["source"], plan=draft["plan"], mirror={k: draft["mirror"][k] for k in ("id", "token")}
    )
    check = tests.call("check", **template)
    b = finish(tests, tests.call("submit", **template, confirmed=True, digest=check["digest"])["id"])
    pair = dict(id=a["id"], peer=b["id"])
    data = tests.call("twinReview", **pair)
    assert data["totals"]["same"] == data["totals"]["consistent"] == 600
    selected = perf_counter()
    body = dict(
        run=run["id"],
        view="results",
        keys=[json.dumps([f"PRIVATE{i:07d}"]) for i in keys],
        quality=pair | dict(token=data["token"]),
    )
    answer = t.op("analyze", **body)
    read = perf_counter()
    facts = answer["facts"]
    assert len(facts["links"]) == 4 and facts["run"]["quality"]["total"] == 600
    for i, row in zip(keys, facts["items"], strict=True):
        assert row["reason"] == "一致" and (row["ll"], row["rl"]) == (i + 2, n - i + 1)
        assert [q["id"] for q in row["quality"]] == ["Q-01", "Q-02"]
        assert all(q["same"] and q["left"]["values"] == ["-865.42"] for q in row["quality"])
    body.update(stamp=facts["stamp"], form=answer["proof"]["form"])
    saved = t.op("save", **body)
    x = t.op("detail", id=saved["id"])
    assert x["facts"] == facts
    current = tests.call("twinReview", **pair)
    assert all(r["study"]["id"] == saved["id"] for r in current["rows"]["items"])
    t.check_documents(saved)
    with t.op("excel", id=saved["id"]).stream as f, ZipFile(BytesIO(f.read())) as book:
        assert "双侧质量命中" in book.read("xl/workbook.xml").decode()
    print(
        f"报文各 {n:,} 笔 · 两侧零差异 · 核对和双侧送测 {selected - start:.2f}s · 300 键 600 项取证 {read - selected:.3f}s · 调查存取及校验 Word 和 Excel {perf_counter() - read:.2f}s",
        flush=True,
    )
    if model:
        with patch.object(local_model, "_request", wraps=local_model._request) as spy:
            rank = t.op("advise", **body, model=True)
        context = str([c.args[2]["messages"] for c in spy.call_args_list if c.args[1] == "/api/chat"])
        assert "双侧质量命中" in context and "双方同值" in context and "600" in context
        assert rank["mode"] != "规则研判"
        for v in (
            t.p,
            "restricted_column",
            "PRIVATE",
            "Q-01",
            "Q-02",
            "-865.42",
            run["id"],
            a["id"],
            b["id"],
            "信贷日终",
            "核对金额口径",
        ):
            assert v not in context
        print(
            rank["mode"],
            "·",
            rank["tips"][0]["name"],
            "· 已检查真实模型请求，含命中分布，不含项目键、字段、原值或规则文本",
        )


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--rows", type=int, default=20000)
    parser.add_argument("--model", action="store_true")
    args = parser.parse_args()
    if not 300 <= args.rows <= 1000000:
        parser.error("请选择 300 至 1,000,000 行")
    t = test_delta_quality.QualityInvestigation()
    helper = None
    try:
        t.setUp()
        if args.model:
            from server import runtime

            os.environ.pop("RESOFT_OLLAMA_PORT", None)
            helper = runtime.start()
        exercise(t, args.rows, args.model)
    finally:
        t.doCleanups()
        if helper:
            helper.terminate()
            helper.wait(timeout=12)
