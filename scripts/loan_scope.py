"""Self-contained synthetic loan scenarios. Run python3 -m scripts.loan_scope --help.

Use only the standard independent-dictionary path. In cases 03–06, the target
definitions are intentionally indistinguishable. Different reference groups
must not influence proposals, even when the reference uses fewer systems.
"""

import argparse
import csv
import os
from pathlib import Path

from .mapping_lab import benchmark as lab

PORTFOLIOS = [
    (
        "合成信贷",
        "CR_DRAW",
        "公司贷款借据余额表",
        "note_no borrower_no orig_date due_date ccy principal_amt org_no guarantee_kind",
    ),
    (
        "合成小微",
        "SM_CREDIT",
        "小微贷款借据余额表",
        "drawing_id client_ref release_on maturity_day currency_cd principal_balance lending_org guarantee_type",
    ),
    (
        "合成网贷",
        "ONLINE_NOTE",
        "网络贷款借据余额表",
        "loan_ref cust_id start_dt mat_dt ccy_cd balance branch_id guaranty_cd",
    ),
]
FIELDS = [
    ("iou_id", "借据编号", "VARCHAR(40)"),
    ("borrower_id", "借款人编号", "VARCHAR(32)"),
    ("value_date", "贷款发放日期", "DATE"),
    ("maturity", "到期日期", "DATE"),
    ("ccy_code", "币种", "CHAR(3)"),
    ("balance_amt", "贷款余额", "DECIMAL(20,2)"),
    ("branch_no", "发放机构编号", "VARCHAR(16)"),
    ("gua_way", "担保方式", "VARCHAR(8)"),
    ("industry", "客户行业分类", "VARCHAR(16)"),
]

CASES = [
    ("01-单路直取", "公司贷款借据余额明细", 8, [(0, "公司贷款")]),
    ("02-补充客户属性", "网络贷款借据余额明细", 9, [(2, "网络贷款")]),
    ("03-三路并行", "贷款借据余额明细", 9, [(0, "公司贷款"), (1, "小微贷款"), (2, "网络贷款")]),
    ("04-网贷已迁移", "贷款借据余额明细", 9, [(0, "公司和已迁移的网络贷款"), (1, "小微贷款")]),
    (
        "05-同源分客群",
        "贷款借据余额明细",
        9,
        [(0, "公司贷款"), (1, "自营小微"), (1, "联合小微"), (2, "网络贷款")],
    ),
    ("06-仅取一路", "贷款借据余额明细", 9, [(1, "本期试点仅报小微")]),
]


def save(file, rows):
    with file.open("x", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rows)


def dictionary():
    registry = []

    def add(system, table, title, field, name, dtype, key="N", nullable="Y"):
        registry.append([system, table, field, name, dtype, title, key, nullable, ""])

    for system, table, label, cols in PORTFOLIOS:
        for j, (alias, (_, zh, dtype)) in enumerate(zip(cols.split(), FIELDS[:8], strict=True)):
            add(system, table, label, alias, zh, dtype, "Y" if j == 0 else "N", "N" if j < 2 else "Y")
        for cname, title in (
            ("acc_flag", "账户状态"),
            ("source_type", "业务来源"),
            ("loan_prod", "产品编号"),
            ("portfolio", "资产组合编号"),
        ):
            add(system, table, label, cname, title, "VARCHAR(24)")
    for cn, zh in [
        ("cust_id", "借款人编号"),
        ("industry_id", "客户行业分类"),
        ("client_nm", "客户名称"),
        ("cust_class", "客户类型"),
        ("sector", "客户所属部门"),
    ]:
        add(
            "合成客户中心",
            "PARTY",
            "客户维度表",
            cn,
            zh,
            "VARCHAR(32)" if cn == "cust_id" else "VARCHAR(16)",
            "Y" if cn == "cust_id" else "N",
            "N",
        )
    for system, table, label, names in (
        (
            "合成台账",
            "CR_SETTLE",
            "贷款还款流水表",
            "回款流水号 借据编号 借款人编号 还款金额 币种 还款日期 贷款余额",
        ),
        (
            "合成额度",
            "LIMIT",
            "授信合同信息表",
            "授信协议编号 借款人编号 到期日期 授信额度 担保方式 发放机构编号",
        ),
        ("合成账务", "DEPOSIT", "存款分户账", "交易流水号 账号 到期日期 账户余额 发放机构编号 币种"),
        (
            "合成外部",
            "INT_ACCR",
            "贷款计息明细表",
            "计息流水号 借据编号 贷款余额 计息基数 币种 应收利息 结息日",
        ),
        (
            "合成归档",
            "LEGACY",
            "历史贷款借据余额表",
            "借据编号 借款人编号 贷款发放日期 到期日期 币种 贷款余额 发放机构编号 担保方式",
        ),
    ):
        for i, zh in enumerate(names.split()):
            if zh.endswith(("日期", "结息日")):
                dtype = "DATE"
            elif zh.endswith(("余额", "金额", "额度", "基数", "利息")):
                dtype = "DECIMAL(20,2)"
            elif zh == "币种":
                dtype = "CHAR(3)"
            else:
                dtype = "VARCHAR(32)"
            add(
                system,
                table,
                label,
                f"src_{i + 1:02d}",
                zh,
                dtype,
                "Y" if i == 0 else "N",
                "N" if i == 0 else "Y",
            )
    return [
        ["源系统", "源表", "源字段", "中文名", "数据类型", "表中文名", "主键", "是否可空", "值域"],
        *registry,
    ]


def reference(width, groups):
    head = ["字段名称", "中文名称", "类型", "主键", "是否可空", "使用位置", "备注"]
    for j in range(len(groups)):
        head.extend(
            [
                v + (f".{j}" if j else "")
                for v in [
                    "过滤条件",
                    "源系统",
                    "表中文名称",
                    "表英文名称",
                    "字段中文名称",
                    "字段英文名称",
                    "加工逻辑",
                    "访谈纪要",
                ]
            ]
        )
    rows = [head]
    for j, (f, zh, dtype) in enumerate(FIELDS[:width]):
        row = [f, zh, dtype, "Y" if j == 0 else "N", "F" if j == 0 else "T", "合成练习", ""]
        for i, scope in groups:
            system, table, label, cols = PORTFOLIOS[i]
            if j == 8:
                system, table, label, col = "合成客户中心", "PARTY", "客户维度表", "industry_id"
            else:
                col = cols.split()[j]
            row.extend([scope, system, label, table, zh, col, "直取", f"合成测试，仅评分可见。{scope}。"])
        rows.append(row)
    return rows


def rehearse(out):
    folder = lab.private_dir(out)
    source = folder / "独立源字典.csv"
    save(source, dictionary())
    intro = [
        "# 贷款借据余额 · 六种合成取数范围",
        "",
        "本练习演示初版 Mapping 的能力边界。全部内容均为合成，结果不能用作真实项目的准确率。",
        "",
        "每题先生成参考页。预测进程只收目标定义与同一份[独立源字典](独立源字典.csv)。点击练习名打开逐字段报告，点击原表核对过滤条件。",
        "",
        "| 练习 | 参考 | 预测路数 / 原场景 | 漏路 | 多路 | 直取命中 | 严格一致 | 整组一致 |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    comparable = []
    for code, title, width, groups in CASES:
        case = folder / code
        case.mkdir(mode=0o700)
        page = case / (title + ".csv")
        save(page, reference(width, groups))
        path = case / "盲测结果"
        lab.prepare(page, path, source)
        lab.blind(path, stress=False)
        stats = lab.report(path)["agent"]["all_single" if len(groups) == 1 else "all_multi"]
        if stats["groups"] != len(groups) or stats["direct"] != width * len(groups):
            raise ValueError(f"合成练习 {code} 的原始场景字段未完整计分")
        if title == "贷款借据余额明细":
            comparable.append(
                tuple(lab.sha(path / name) for name in ("metadata.json", "agent.json", "gold.json"))
            )
        intro.append(
            f"|[{code}]({code}/盲测结果/Mapping-盲测分析.html)|[原表]({code}/{page.name})|"
            f"{stats['pred']} / {stats['groups']}|{stats['missing']}|{stats['extra']}|"
            f"{stats['direct_hit']} / {stats['direct']}|{stats['strict_hit']} / {stats['strict']}|"
            f"{stats['whole_hit']} / {stats['whole']}|"
        )
    if len(comparable) != 4 or len({c[:2] for c in comparable}) != 1 or len({c[2] for c in comparable}) != 4:
        raise ValueError("第 03–06 题须具有完全相同的输入和初稿、四份不同的参考答案")
    intro.extend(
        [
            "",
            "## 为什么选对列仍可能报错",
            "",
            "- 前两题用公司贷款和网络贷款两个明确的目标，后者还要关联客户维度。在还款流水中也能找到借据号和余额，但一次还款是一条记录，不能直接当作另一笔贷款。",
            "- 第 03–06 题已核实输入和初稿的文件摘要完全相同，参考答案互不相同。直取只看已对齐场景的来源列，多猜的路数另列。整组要求每个目标字段在各路的取法和次数都与参考相同。",
            "- 第 04 题需确认迁移生效日、历史补报和新旧系统的去重顺序。第 05 题的小微贷款应按客群分开。第 06 题只纳入试点范围。请分别核实一笔应报、一笔不应报和一笔可能重复的记录。",
            "",
            "各目录包含原表、工作簿和离线报告。核对预测时可比较 metadata.json 和 agent.json，标准答案在 gold.json。合成样例请勿并入项目字典。",
            "",
        ]
    )
    (folder / "演练说明.md").write_text("\n".join(intro), encoding="utf-8")
    return folder


def main():
    parser = argparse.ArgumentParser(
        description="生成六组贷款取数范围的合成样例，用独立字典验证初稿并与原表逐字段核对"
    )
    parser.add_argument("--out", type=Path, required=True, help="新的输出目录，仓库内请使用 .data/ 子目录")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        folder = rehearse(args.out)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print("合成贷款练习已完成，请打开", folder / "演练说明.md")


if __name__ == "__main__":
    main()
