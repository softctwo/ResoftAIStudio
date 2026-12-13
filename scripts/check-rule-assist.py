"""Evaluate the installed local model on synthetic material only. Never download weights."""

from pathlib import Path
from collections import Counter
from unittest.mock import patch
import sys
import time
import argparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import runtime, local_model, rule_parse, rule_scope  # noqa:E402

FIELDS = dict(
    RID="凭证编号",
    BANK="报送行号",
    CAT="凭证类别",
    START="生效日期",
    END="失效日期",
    FX="结算货币",
    PR="期末本金",
    FEE="期末费用",
    TOTAL="期末合计",
    LABEL="凭证说明",
    DAYS="剩余期限",
    FLAG="撤销标记",
    REF="上游编号",
)
CASES = [
    ("凭证编号不能为空。", "RID", "required"),
    ("撤销标记必须填写。", "FLAG", "required"),
    ("报送行号长度不大于9位。", "BANK", "length"),
    ("凭证说明的最大长度不超过40个字符。", "LABEL", "length"),
    ("凭证类别仅可取D、E、F。", "CAT", "enum"),
    ("结算货币取值为HKD、EUR。", "FX", "enum"),
    ("撤销标记为N或Y。", "FLAG", "enum"),
    ("结算货币固定为EUR。", "FX", "is"),
    ("生效日期应采用YYYYMMDD格式。", "START", "date8"),
    ("失效日期使用YYYY-MM-DD格式。", "END", "date"),
    ("生效日期不能晚于失效日期。", "START", "not_after"),
    ("剩余期限取值范围为[1,730]。", "DAYS", "range"),
    ("期末费用不得为负数。", "FEE", "nonnegative"),
    ("期末本金类型为NUMERIC(17,4)。", "PR", "decimal"),
    ("期末合计应等于期末本金与期末费用之和。", "TOTAL", "sum"),
    ("凭证编号应与上游编号一致。", "RID", "equal"),
    ("凭证编号不得重复。", "RID", "unique"),
    ("报送行号与凭证编号联合唯一。", "BANK", "unique_with"),
    ("当凭证类别为D时，生效日期不得为空。", "START", "required_if"),
    ("若撤销标记为Y时，凭证说明必填。", "LABEL", "required_if"),
    ("当凭证类别为“D”或“E”时，期末本金必填。", "PR", "required_when"),
    ("若结算货币为“EUR”且凭证类别为“D”时，剩余期限必填，撤销标记为“Y”除外。", "DAYS", "required_when"),
    ("当凭证类别为“A”时，凭证说明必填，撤销标记为“Y”除外。", "LABEL", "required_when"),
    ("凭证说明可以不填。", "", ""),
    ("结算货币包含EUR、GBP等。", "", ""),
    ("凭证编号如有特殊情形可以手工修订。", "", ""),
    ("当凭证类别为其他或待定时，凭证说明必填。", "", ""),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", action="store_true", help="Include the installed local Ollama model")
    parser.add_argument("--additional", action="store_true", help="Use the second set of synthetic passages")
    option = parser.parse_args()
    definitions, cases = FIELDS, CASES
    if option.additional:
        from rule_review_examples import FIELDS as definitions, CASES as cases
    fields = [dict(field=k, name=v) for k, v in definitions.items()]
    tokenize = rule_parse.tokenise(fields)
    analysis = dict(target=dict(fields=fields), items=[])
    for i, (text, field, op) in enumerate(cases, 1):
        c = dict(id=f"P{i:03d}", text=text, dismissed=False)
        c["hints"] = rule_parse.infer(c, fields, tokenize)
        expected = [(field, op)] if op else []
        got = [(r["field"], r["check"]) for r in c["hints"]["rules"]]
        assert expected == got, (i, text, expected, got)
        analysis["items"].append(c)
    count = sum(bool(op) for _, _, op in cases)
    print("内置提取", count, "保留人工核实", len(cases) - count, flush=True)
    if not option.model:
        return
    p = runtime.start()
    try:
        status = local_model.status()
        if not status["available"]:
            raise SystemExit(status["reason"])
        print("本机模型", status["model"], flush=True)
        ok = 0
        channels = Counter()
        successes = Counter()
        start = time.monotonic()
        for c, (_, field, op) in zip(analysis["items"], cases, strict=True):
            with patch.object(local_model, "_generate", wraps=local_model._generate) as ask:
                result = rule_scope.advise(analysis, dict(ref=c["id"]))
                method = result["method"]
                assert ask.call_count == (1 if method == "model" else 0)
                if method == "model":
                    assert len(result["options"]) * len(result["subjects"]) > 1
                channels[method] += 1
            if not field:
                assert not result["field"] and result.get("reason")
            elif (field, op) == (result["field"], result["check"]):
                ok += 1
                successes[method] += 1
            else:
                print(c["id"], field, op, "→", result["field"], result["check"], flush=True)
        print(
            "原文限定",
            successes["text"],
            "/",
            channels["text"],
            "· 本机模型比选",
            successes["model"],
            "/",
            channels["model"],
            "· 交人工",
            channels["manual"],
        )
        print("对象和类别同时匹配", ok, "/", count, "耗时", round(time.monotonic() - start, 2), "秒")
    finally:
        if p:
            p.terminate()
            p.wait(timeout=12)


if __name__ == "__main__":
    main()
