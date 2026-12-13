"""Small, synthetic month-end project shared by ETL and reconciliation practice."""

from __future__ import annotations

import csv
import io
from decimal import Decimal
from zipfile import ZIP_DEFLATED, ZipFile

from . import blueprint, handover, mapping_excel

DAY = "2026-11-30"
TARGET = ["account_id", "org_code", "item_code", "currency", "balance", "as_of"]
COLUMNS = [
    "acct_no",
    "branch_no",
    "gl_item",
    "ccy",
    "balance_fen",
    "biz_date",
    "record_type",
    "principal_fen",
]


def workbook():
    data = blueprint.empty()
    sample = blueprint.sample()
    data["目标表目录"].append(["T02", "RPT_LOAN_BAL", "贷款本金余额明细", "贷款", "贷款业务岗"])
    data["目标字段"].extend(r for r in sample[1]["rows"] if r[0] == "T02")
    for mode, name, owner in [("A", "自营贷款", "自营业务岗"), ("B", "代理贷款", "代理业务岗")]:
        key = "LOAN_" + mode
        data["取数场景"].append([key, "T02", name, f"biz_date=:day8 AND record_type='{mode}'", owner])
        for r in sample[3]["rows"]:
            if r[0] == "S03":
                data["字段映射"].append([key, *r[1:12], "演练初访 01 · 按分转元，待联调核实"])
    data["源字段目录"].extend(r for r in sample[4]["rows"] if r[1] == "T_LEDGER")
    data["源字段目录"].extend(
        [
            ["核心", "T_LEDGER", "record_type", "业务种类", "CHAR(1)", "总账明细", "", "", "否"],
            [
                "核心",
                "T_LEDGER",
                "principal_fen",
                "未含利息的本金余额（分）",
                "INTEGER",
                "总账明细",
                "",
                "",
                "否",
            ],
        ]
    )
    return blueprint.sheets(data)


def encode(table):
    f = io.StringIO(newline="")
    csv.writer(f).writerows(table)
    return f.getvalue().encode("utf-8-sig")


def amount(fen):
    return format(Decimal(fen) / 100, ".2f")


def samples():
    before = [COLUMNS]
    fixed = [COLUMNS]
    conflict = [COLUMNS]
    history = [TARGET]
    evidence = [
        ["account_id", "as_of", "currency", "base_yuan", "ledger_yuan", "before_adjustment_yuan", "basis_id"]
    ]
    on_paper = [["account_id", "as_of", "currency", "amount_yuan", "basis_id"]]
    for n in range(1, 14):
        account = f"{n:06d}"
        code = "A" if n <= 6 else "B"
        org = "0101" if n <= 6 else "0102"
        item = "SELF" if code == "A" else "AGENT"
        principal = 100000 * n + 17 * n
        ledger = principal if n == 13 else 0
        snapshot = principal - ledger
        # Different from the independent answer for the one account including accrued interest.
        gross = principal + (12500 if n == 8 else 0)
        earlier = principal - 5000 if n == 3 else principal
        submitted = earlier + 8000 if n == 10 else earlier
        if n != 13:
            raw = [account, org, item.lower(), "cny", str(gross), "20261130", code, str(principal)]
            fixed.append(raw)
            damaged = raw.copy()
            if n == 9:
                damaged[4] = "金额待核"
            before.append(damaged)
            risk = raw.copy()
            if n == 10:
                risk[0] = "000001"
            if n == 11:
                risk[6] = "C"
            conflict.append(risk)
        else:
            on_paper.append([account, DAY, "CNY", amount(ledger), "L-013"])
        history.append([account, org, item, "CNY", amount(submitted), DAY])
        evidence.append(
            [account, DAY, "CNY", amount(snapshot), amount(ledger), amount(earlier), f"D-{n:03d}"]
        )
    assets = [["table", "field", "type", "name", "nullable", "pk", "tableName"]]
    for r in workbook()[4]["rows"][1:]:
        assets.append([r[1], r[2], r[4], r[3], "N", "Y" if r[2] in ("acct_no", "biz_date") else "N", r[5]])
    return {
        name: encode(rows)
        for name, rows in [
            ("02-核心总账-初次.csv", before),
            ("03-核心总账-修正.csv", fixed),
            ("04-历史报送.csv", history),
            ("05-独立核实底稿.csv", evidence),
            ("06-线下台账.csv", on_paper),
            ("07-跨场景异常.csv", conflict),
            ("08-核心字典.csv", assets),
        ]
    }


GUIDE = """贷款本金余额实施演练
所有行和情形均为合成案例。无真实客户、发文、审批或报送数据。请新建独立练习项目，保留原始文件，账号和机构号按文本读取。

1　范围和首次访谈
报告日为 2026-11-30。按账号与报告日逐笔报送，币种 CNY，金额单位元。核心总账 T_LEDGER 内 record_type=A 为自营，B 为代理。
初访纪要 01 表示两个场景暂按 balance_fen 除以 100。该结论有待确认。08 为可选的核心字典，01 为据此拟定的八页 IT-Mapping。

2　首次联调
在 ETL 开发导入 01，保存版本。进入源表联调，选择上述日期，批量联调中选择两场。合并来源后只需绑定一次 02，核实筛选和列对应。自营 6 笔通过，代理第 000009 笔的金额不是数字，应被拦截。
进入代理的单场结果换源复测，用 03 恢复第 000009 笔，确认复测覆盖并核实原工单。再以 03 为整组执行一次，两个场景都应有 6 行。通过仅说明本次联调未检出技术异常。

3　业务核对
用同一版两场输出作为本次，04 为历史。不要用单侧 6 行与整份历史直接比较。按 account_id 和 as_of 匹配，核实 currency 与 balance，保留六位账号、业务日期和币种。05 的 base_yuan 来自独立会计凭据，ledger_yuan 来自已核实的账外底数，before_adjustment_yuan 为历史调整前归档值。06 为线下凭证。只用于演练，不能据此断言真实调整动机。

4　按业务键取证
000003　历史侧低 50.00 元。独立凭据和账面均支持本次，查历史填报底稿。
000008　本次侧多 125.00 元。代理岗补访 02 确认总额可能含息，本金须取 T_LEDGER.principal_fen 并分转元。检查是否要改代理 Mapping，勿覆盖自营。
000010　历史侧多 80.00 元。调前归档与应报相同，需追查调整单、审批、依据和期限。
000013　账外业务，当前核心未入账。凭据已明确本期底数为零，另有 06 的台账金额。评估补录与系统建设，不可直接把所有缺失行视为零。
07 为另一次独立练习。用相同工作簿的两场一起执行。跨分支重复账号 000001，另有一条 C 类未落入任一场景。应检查范围与业务键，不得混入正常批次。
"""


def download():
    buf = io.BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED) as z:
        z.writestr("00-现场操作.txt", GUIDE.encode("utf-8-sig"))
        z.writestr("01-贷款余额-访谈初稿.xlsx", mapping_excel.write_workbook(workbook()))
        for name, content in samples().items():
            z.writestr(name, content)
    size = buf.tell()
    buf.seek(0)
    return handover.Download(buf, size, "RegPilot-Loan-Practice.zip")
