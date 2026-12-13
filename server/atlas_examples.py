"""Fictional sources for exercising the three collections. Never treat these as reporting authority."""

from __future__ import annotations

from base64 import b64encode
from .meeting_export import sheet
from .mapping_excel import write_workbook
from .standards import download

TABLE = ["物理表名", "表中文名", "表定义"]
FIELD = ["物理表名", "物理字段", "字段中文名", "数据类型", "主键", "允许空值", "字段注释", "业务定义", "值域"]
EDGE = ["源表", "源字段", "关系基数", "目标表", "目标字段", "业务关系"]
T = [
    ["LOAN_NOTE", "借据台账", "一行代表一家机构下的一份借据。以机构号和借据号识别。"],
    ["CUST_BASE", "客户基础信息", "按机构、客户号维护客户主档。"],
    ["LOAN_DAY", "借据日终余额", "同一机构的借据每日一条日终快照，金额按分入库。"],
]
ORG = ["机构编号", "CHAR(4)", "是", "否", "核算机构", "保留前导零，取借据所属核算机构。", "四位机构码"]
ID = ["借据编号", "VARCHAR(32)", "是", "否", "借据号", "同一机构内唯一，跨机构可重复。", ""]
F = [
    ["LOAN_NOTE", "ORG_ID", *ORG],
    ["LOAN_NOTE", "NOTE_NO", *ID],
    [
        "LOAN_NOTE",
        "CUSTOMER_ID",
        "客户编号",
        "VARCHAR(20)",
        "否",
        "否",
        "客户号",
        "匹配同一机构客户主档。",
        "",
    ],
    [
        "LOAN_NOTE",
        "STATUS_CD",
        "借据状态",
        "CHAR(2)",
        "否",
        "否",
        "合同状态代码",
        "核实是否结清，保留前导零。",
        "01 正常，09 结清",
    ],
    ["CUST_BASE", "ORG_ID", *ORG],
    [
        "CUST_BASE",
        "CUSTOMER_ID",
        "客户编号",
        "VARCHAR(20)",
        "是",
        "否",
        "主档编号",
        "与机构号共同识别客户。",
        "",
    ],
    [
        "CUST_BASE",
        "SEGMENT_CD",
        "客户类型",
        "CHAR(2)",
        "否",
        "否",
        "客户分类代码",
        "登记客户主体类型。",
        "01 企业，02 个人",
    ],
    ["LOAN_DAY", "ORG_ID", *ORG],
    ["LOAN_DAY", "NOTE_NO", *ID],
    [
        "LOAN_DAY",
        "SNAP_DATE",
        "报告日",
        "CHAR(8)",
        "是",
        "否",
        "快照日期",
        "取报告日日终唯一快照。",
        "YYYYMMDD",
    ],
    [
        "LOAN_DAY",
        "PRIN_BAL_FEN",
        "贷款本金余额",
        "DECIMAL(20,0)",
        "否",
        "否",
        "未偿本金，分",
        "贷款本金余额不含应计利息。按分存储，出表换算为元。",
        "单位为分",
    ],
    [
        "LOAN_DAY",
        "INT_ACCR_FEN",
        "应计利息",
        "DECIMAL(20,0)",
        "否",
        "是",
        "应计未收利息",
        "应计利息单列，不能混入未偿本金。",
        "单位为分",
    ],
]
R = [
    [
        "LOAN_NOTE",
        "ORG_ID,CUSTOMER_ID",
        "N:1",
        "CUST_BASE",
        "ORG_ID,CUSTOMER_ID",
        "借据对应同机构的客户主档。",
    ],
    [
        "LOAN_NOTE",
        "ORG_ID,NOTE_NO",
        "1:N",
        "LOAN_DAY",
        "ORG_ID,NOTE_NO",
        "借据按日留存多期快照，须另按报告日限定。",
    ],
]


def workbook(example=False):
    specs = [
        ("表定义", TABLE, T, [26, 24, 70]),
        ("字段字典", FIELD, F, [25, 26, 22, 22, 11, 14, 32, 60, 34]),
        ("表间关系", EDGE, R, [26, 28, 15, 26, 28, 63]),
    ]
    return write_workbook(
        [sheet(name, header, rows if example else [], widths) for name, header, rows, widths in specs]
    )


def template(example=False):
    return download(workbook(example), "RegPilot-Dictionary-" + ("Example" if example else "Template"))


POLICY = """# 贷款明细填报说明（合成演练）
本材料为虚构样例，文号、机构、指标和规则均不构成真实监管要求。
## 报告范围
按核算机构、借据编号和报告日定位唯一一笔日终快照。借据状态保留两位代码。
## 贷款本金余额
指标 L001 贷款本金余额采用报告日日终未偿本金，不含应计利息，单位为元，保留两位小数。
同一借据缺失日终快照时应列入待核清单，禁止直接以零替代。
## 数据质量
以机构编号、借据编号、报告日为联合业务键，重复键应单独核实。
"""
MANUAL = """# 贷款明细模块操作手册（合成演练）
本手册为虚构训练内容，不代表任何在售产品的真实操作路径。
## 生成测试明细
选择报告日与核算机构，运行测试快照，核对加载笔数。
## 贷款本金余额排查
检查贷款本金余额的取数单位。若来源为分，按 100 分等于 1 元换算，禁止重复除以 100。
## 查看差异
按借据编号查询原始行。对照调前底稿和最终回执，分别登记复算依据和处置意见。
"""


def samples():
    subjects = ["贷款本金余额", "报告日", "借据编号"]
    for meta, filename, data in (
        (
            dict(
                kind="dictionary",
                role="结构化字典",
                title="核心信贷数据字典 · 合成",
                vendor="示例厂商",
                system="信贷核心",
                release="模拟 V1.0",
            ),
            "样例-信贷字典.xlsx",
            workbook(True),
        ),
        (
            dict(
                kind="regulation",
                role="填报说明",
                title="贷款明细填报说明 · 合成",
                release="演练〔2026〕01 号",
                agency="其他监管机构",
                issuer="示例机构",
                regime="模拟贷款报送",
            ),
            "样例-填报说明.md",
            POLICY.encode(),
        ),
        (
            dict(
                kind="product",
                role="操作手册",
                title="贷款明细操作手册 · 合成",
                release="模拟 V1.1",
                product="演练报送平台",
                module="贷款明细",
            ),
            "样例-操作手册.md",
            MANUAL.encode(),
        ),
    ):
        yield dict(meta=meta | dict(topics=subjects), filename=filename, data=b64encode(data).decode())
