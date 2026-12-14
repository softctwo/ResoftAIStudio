"""Rotate report field names, codes and sentence forms. Explicit independent synthetic answers only."""

from argparse import ArgumentParser
from collections import Counter
from random import Random
from pathlib import Path
import sys
from time import perf_counter
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import local_model, rule_parse, rule_scope, runtime  # noqa:E402


OBJECTS = (
    ("票据", "票面金额", "业务费用", "兑付总额", "偿付时点", "流通状态", "票据种类"),
    ("授信", "授信本金", "其他费用", "授信余额", "起息日期", "五级分类", "风险标志"),
    ("外汇", "购汇金额", "购汇费用", "汇款总额", "交易日期", "业务性质", "登记类型"),
    ("担保", "担保金额", "附加金额", "担保总额", "签订日期", "担保方式", "分类代码"),
)
COLUMNS = "REF INST K SUM_A SUM_B TOTAL OPEN_DAY STATE TYPE MEMO CUR END_DAY".split()


def block(j):
    name, a, b, full, start, flag, code = OBJECTS[j]
    labels = [
        "原" + name + "编号",
        "机构编码",
        name + "编号",
        a,
        b,
        full,
        start,
        flag,
        code,
        name + "说明",
        "币种代码",
        "到期日期",
    ]
    keys = [f"C_{j:02d}_{k}" for k in COLUMNS]
    dictionary = dict(zip(COLUMNS, keys, strict=True))
    fields = [dict(field=k, name=v) for k, v in zip(keys, labels, strict=True)]
    Random(936 + j).shuffle(fields)
    visible = labels if j % 2 == 0 else keys
    ref, unit, k, x, y, total, day, kind, cls, memo, ccy, end = visible
    entries = [
        (f"{k}不应为空。", "K", "required"),
        (f"{k}与{unit}的组合键不允许重复。", "K", "unique_with"),
        (f"{ref}必须与{k}一致。", "REF", "equal"),
        (f"{k}具有唯一性。", "K", "unique"),
        (f"{unit}的长度最多为12位。", "INST", "length"),
        (f"{day}须按YYYYMMDD格式填报。", "OPEN_DAY", "date8"),
        (f"{end}须采用YYYY-MM-DD报送。", "END_DAY", "date"),
        (f"{day}应小于等于{end}。", "OPEN_DAY", "not_after"),
        (f"{x}字段类型是DECIMAL(15,2)。", "SUM_A", "decimal"),
        (f"{y}不小于0。", "SUM_B", "nonnegative"),
        (f"{total}必须等于{x}、{y}之和。", "TOTAL", "sum"),
        (f"{ccy}固定值为CHF。", "CUR", "is"),
        (f"{kind}限于01、09、00。", "STATE", "enum"),
        (f"当{kind}为“09”时，{memo}需有值。", "MEMO", "required_if"),
        (f"若{cls}为“02”或者“03”时，{end}不能空缺。", "END_DAY", "required_when"),
        (f"当{cls}为“A”且{kind}为“01”时，{memo}必填，{ccy}为“USD”或“CHF”除外。", "MEMO", "required_when"),
        (f"当{kind}为01且{cls}为A时，{memo}必填。", "", ""),
        (f"{memo}应为空。", "MEMO", "blank"),
        (f"若{kind}为“02”时，{memo}不得填报。", "MEMO", "blank_when"),
        (f"当{cls}为“01”或“02”且{kind}为“A”时，{memo}必须留空，{ccy}为“USD”除外。", "MEMO", "blank_when"),
        (f"{memo}可不填报。", "", ""),
        (f"{memo}不得填写0。", "", ""),
        (f"{memo}只有在业务确认后需要填写。", "", ""),
        (f"{total}必须与上月余额一致。", "", ""),
        (f"{k}一般必须填写，但经批准可不填。", "", ""),
        (f"{cls}只能为A、B等。", "", ""),
        (f"{day}一般采用YYYYMMDD格式。", "", ""),
    ]
    return fields, [(statement, dictionary[col] if col else "", kind) for statement, col, kind in entries]


def evaluate(model):
    start = perf_counter()
    stats = Counter()
    parser_errors = []
    review_errors = []
    for j in range(len(OBJECTS)):
        fields, expected = block(j)
        tokenize = rule_parse.tokenise(fields)
        for i, (text, field, kind) in enumerate(expected, 1):
            ref = f"S{j + 1}-{i:02d}"
            clause = dict(id=ref, text=text, dismissed=False)
            clause["hints"] = rule_parse.infer(clause, fields, tokenize)
            got = [(r["field"], r["check"]) for r in clause["hints"]["rules"]]
            if got != ([(field, kind)] if field else []):
                parser_errors.append((ref, field, kind, got))
                continue
            stats["eligible" if field else "held"] += 1
            if not model and field:
                continue
            with patch.object(local_model, "_generate", wraps=local_model._generate) as spy:
                answer = rule_scope.advise(dict(items=[clause], target=dict(fields=fields)), dict(ref=ref))
            method = answer["method"]
            if not field:
                assert not spy.called and method == "manual"
                continue
            assert spy.call_count == int(method == "model")
            stats[method] += 1
            if (field, kind) != (answer["field"], answer["check"]):
                review_errors.append((ref, method, field, kind, answer["field"], answer["check"]))
            else:
                stats["matched"] += 1
    print(
        "独立合成条文",
        sum(len(block(i)[1]) for i in range(len(OBJECTS))),
        "· 已比对",
        dict(stats),
        "耗时",
        round(perf_counter() - start, 2),
        "秒",
    )
    for mismatch in parser_errors + review_errors:
        print(*mismatch)
    assert not parser_errors, "原句提取与独立标准不符，核对差别"
    if model:
        print(
            "同时选对目标和类型",
            stats["matched"],
            "/",
            stats["eligible"],
            "· 模型参与",
            stats["model"],
            "· 单个组合",
            stats["text"],
        )


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--model", action="store_true")
    options = parser.parse_args()
    proc = runtime.start() if options.model else None
    try:
        evaluate(options.model)
    finally:
        if proc:
            proc.terminate()
            proc.wait(timeout=12)
