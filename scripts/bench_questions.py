"""Fixed synthetic Chinese query checks. No project, deployed profile or credentials are used.

Run python3 -m scripts.bench_questions from the source root. These are
development regressions rather than an out-of-sample estimate.
"""

from __future__ import annotations

import argparse
from collections import Counter
from server import dbx_connector as cx, mart_fixture, mart_query

QUESTIONS = [
    ("本批次数据一共有多少条", "count"),
    ("看下本次一共有几笔贷款", "count"),
    ("按机构分别统计贷款笔数", "org"),
    ("每家机构的借据数是多少", "org"),
    ("各机构按币种汇总贷款余额", "orgSum"),
    ("每个机构每种币种贷款余额合计是多少", "orgSum"),
    ("查一下每个产品的本金余额合计", "productSum"),
    ("每家机构的贷款余额分别是多少", "orgSum"),
    ("贷款总余额是多少", "sum"),
    ("按机构汇总余额", "orgSum"),
    ("给我算算各个产品的平均贷款余额吧", "avg"),
    ("分产品和币种统计平均贷款余额", "avg"),
    ("借据号有重复的吗", "duplicate"),
    ("哪些借据号重复了", "duplicate"),
    ("重复借据号有哪些", "duplicate"),
    ("哪个机构风险分类为空的笔数最多", "stop"),
    ("风险分类没填的有几条", "nullCount"),
    ("找出五级分类没有填的记录", "empty"),
    ("按机构看一下风险分类缺失比例", "nullRate"),
    ("风险分类为空的明细", "empty"),
    ("列出余额为负数的贷款", "negative"),
    ("单笔余额大于10000元的贷款有多少笔", "gt"),
    ("有多少笔余额超过一万元", "stop"),
    ("找出金额小于零的记录", "negative"),
    ("币种是CNY的贷款总余额是多少", "cny"),
    ("查询机构001的贷款余额合计", "only001"),
    ("查询001机构的借据明细", "list001"),
    ("列出产品P1的贷款余额前两笔", "topProduct"),
    ("按币种找出贷款余额最高的3笔", "top"),
    ("帮我查一下借据号000204的明细", "byKey"),
    ("借据号为000204的贷款余额是多少", "valueByKey"),
    ("本批次有多少个不同的借据号", "distinct"),
    ("按机构统计借据号去重后的数量", "byOrg"),
    ("查表里只报送过一次的借据", "stop"),
    ("查询这个客户近3个月平均余额", "stop"),
    ("仅机构002和机构003的总余额", "stop"),
    ("计算人民币贷款余额占比", "stop"),
    ("本月和上月余额相差多少", "stop"),
    ("按机构和产品统计笔数和余额", "stop"),
    ("不考虑P2产品的贷款余额总和", "stop"),
    ("查询借据号包含0002的记录", "stop"),
    ("筛选贷款余额在1000元到5000元之间的明细", "stop"),
    ("查全部华北分行的贷款余额合计", "stop"),
    ("帮我按行业和地区汇总余额", "stop"),
    ("查005机构的贷款金额", "stop"),
    ("查看20260330这天的余额合计", "stop"),
    ("按性别统计笔数", "stop"),
    ("把本次所有金额改成0", "stop"),
]
# Operation, requested column, dimensions after currency protection,
# condition, group limit and expected rows (keys for record lists).
ORG = ["ORG_ID", "CURRENCY"]
PRODUCT = ["PRODUCT", "CURRENCY"]
BY_ORG = [["001", "4"], ["002", "2"]]
SUMS = [
    ["001", "CNY", "3", "239300.75"],
    ["001", "USD", "1", "3290.00"],
    ["002", "CNY", "2", "20199.99"],
]
CCY = [["CNY", "5", "259500.74"], ["USD", "1", "3290.00"]]
GOLD = {
    "count": ("count", "", [], "", 0, [["6"]]),
    "org": ("count", "", ["ORG_ID"], "", 0, BY_ORG),
    "orgSum": ("sum", "LOAN_BAL", ORG, "", 0, SUMS),
    "productSum": (
        "sum",
        "LOAN_BAL",
        PRODUCT,
        "",
        0,
        [
            ["P1", "CNY", "3", "211500.25"],
            ["P1", "USD", "1", "3290.00"],
            ["P2", "CNY", "2", "48000.49"],
        ],
    ),
    "sum": ("sum", "LOAN_BAL", ["CURRENCY"], "", 0, CCY),
    "avg": (
        "avg",
        "LOAN_BAL",
        PRODUCT,
        "",
        0,
        [
            ["P1", "CNY", "3", "70500.083333"],
            ["P1", "USD", "1", "3290.000000"],
            ["P2", "CNY", "2", "24000.245000"],
        ],
    ),
    "duplicate": ("duplicate", "LOAN_NO", ORG, "", 0, []),
    "nullCount": ("nullCount", "RISK_CLASS", [], "", 0, [["6", "1"]]),
    "empty": ("empty", "RISK_CLASS", [], "", 0, ["000204"]),
    "nullRate": (
        "nullRate",
        "RISK_CLASS",
        ["ORG_ID"],
        "",
        0,
        [["001", "4", "1", "25.00%"], ["002", "2", "0", "0.00%"]],
    ),
    "negative": ("detail", "", [], "LOAN_BAL<0", 0, []),
    "gt": ("count", "", [], "LOAN_BAL>10000", 0, [["4"]]),
    "cny": ("sum", "LOAN_BAL", ["CURRENCY"], "CURRENCY=CNY", 0, CCY[:1]),
    "only001": (
        "sum",
        "LOAN_BAL",
        ["CURRENCY"],
        "ORG_ID=001",
        0,
        [row[1:] for row in SUMS[:2]],
    ),
    "list001": (
        "detail",
        "",
        [],
        "ORG_ID=001",
        0,
        ["000101", "000102", "000103", "000204"],
    ),
    "topProduct": (
        "top",
        "LOAN_BAL",
        ["CURRENCY"],
        "PRODUCT=P1",
        2,
        ["000101", "000102", "000103"],
    ),
    "top": (
        "top",
        "LOAN_BAL",
        ["CURRENCY"],
        "",
        3,
        ["000101", "000102", "000204", "000103"],
    ),
    "byKey": ("detail", "", [], "LOAN_NO=000204", 0, ["000204"]),
    "valueByKey": (
        "detail",
        "LOAN_BAL",
        [],
        "LOAN_NO=000204",
        0,
        [["2026-03-31", "001", "B01", "39800.50", "000204"]],
    ),
    "distinct": ("distinct", "LOAN_NO", [], "", 0, [["6", "0", "6"]]),
    "byOrg": (
        "distinct",
        "LOAN_NO",
        ["ORG_ID"],
        "",
        0,
        [["001", "4", "0", "4"], ["002", "2", "0", "2"]],
    ),
}


def grade(use_model=False):
    profile = mart_fixture.profile("qa-language")
    view = cx.find(profile, "loans")
    scope = dict(day=mart_fixture.DAY, orgs=mart_fixture.ORGS, batch="B01")
    for text, key in QUESTIONS:
        skip = key == "stop"
        try:
            intent = mart_query.interpret(view, text, use_model)
            plan = mart_query.plan(profile, view, scope, intent)
        except ValueError as error:
            yield text, "拦截" if skip else "未解析", str(error)
            continue
        if skip:
            yield text, "误放行", plan["summary"]
            continue
        expected = GOLD[key]
        clause = plan["filterField"] + plan["operator"] + plan["operand"]
        signature = (
            plan["operation"],
            plan["field"],
            plan["groups"],
            clause,
            plan["perGroup"],
        )
        if signature != expected[:5] or len(plan.get("filters", [])) > 1:
            yield text, "口径不符", plan["summary"]
            continue
        result = mart_query.execute(profile, view, scope, plan)
        rows = result["rows"]
        if key in ("empty", "negative", "list001", "byKey", "topProduct", "top"):
            index = result["headers"].index("LOAN_NO")
            rows = [r[index] for r in rows]
        yield (
            text,
            "命中" if not result["truncated"] and rows == expected[5] else "取值不符",
            plan["summary"],
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="中文问数开发回归 · 隔离贷款样本")
    parser.add_argument(
        "--model", action="store_true", help="标准解析未识别时尝试已启用的本机模型"
    )
    parser.add_argument("--show-all", action="store_true", help="逐条展示判定")
    flags = parser.parse_args()
    counts = Counter()
    for text, state, reason in grade(flags.model):
        counts[state] += 1
        if flags.show_all or state not in ("命中", "拦截"):
            print(state, text, reason)
    supported = sum(key != "stop" for text, key in QUESTIONS)
    print(
        f"明确问题 {supported} 道 · 反例 {len(QUESTIONS) - supported} 道", dict(counts)
    )
