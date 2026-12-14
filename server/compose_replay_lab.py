"""Synthetic evidence exercise. An omitted loan channel explains only part of the reported gap."""

from __future__ import annotations
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile
from . import compose_practice as loan, mapping_excel

KEYS = ["org_id", "customer", "as_of", "ccy"]
HEAD = [*KEYS, "principal", "loan_count"]


def edition(v):
    book = loan.workbook()
    if v == 1:
        rows = book["sheets"][9]["rows"]
        rows[:] = [r for r in rows if r[1:3] != ["F07", "ONLINE"]]
        for row in rows:
            if row[2] == "SMALL":
                row[2] = "MICRO"
        for row in book["sheets"][8]["rows"]:
            if row[1] == "SMALL":
                row[1] = "MICRO"
    book["name"] = f"分客户本金-V{v}.xlsx"
    return book


def statements(new):
    return loan.csv_bytes(
        [
            HEAD,
            ["001", "0001", loan.DAY, "CNY", "2002.00" if new else "1562.00", "6"],
            ["001", "0002", loan.DAY, "CNY", "1705.61" if new else "730.60", "2"],
            ["001", "0001", loan.DAY, "USD", "60.15", "1"],
            ["001", "0003", loan.DAY, "CNY", "0.00", "0"],
        ]
    )


def package():
    stream = BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as z:
        for k in (1, 2):
            v = edition(k)
            z.writestr(f"0{k}-" + v["name"], mapping_excel.write_workbook(v["sheets"]))
        z.writestr("03-本次.csv", statements(True))
        z.writestr("04-历史.csv", statements(False))
        for (_, system, table, _), raw in zip(loan.SOURCE, loan.inputs(), strict=True):
            z.writestr("05-快照/" + system + "-" + table + ".csv", raw)
        z.writestr("00-核实单.txt", EVIDENCE.encode("utf-8-sig"))
    return stream.getvalue()


EVIDENCE = """合成复核单 RC-11
本练习不含客户数据。报告日为 2026-11-30。假设关联版本为 V1，对照版本为 V2。两份报送文件均按机构、客户、报送日、币种核对，金额列 principal 单位为元。
练习使用独立空白项目。按顺序在 ETL 开发导入 01、02 两份工作簿，每次核实“组合取数”后保存联调版本。
在交付批次导入 03 和 04，选历史报送、逐笔明细，主键依次为 org_id / customer / as_of / ccy，汇总维度选 ccy，日期 2026-11-30，金额 principal（元）。核实推荐的字段、保存范围和口径。
差异调查中选择两笔本金差异，反查 Mapping 关联 V1、对照 V2，核对取数和访谈。按本核实单记录依据。回放时选 V1 基准 / V2 本次、元、ccy。批量识别 05 中五份快照，复核后运行。
查变更记录　小微贷来源代号改名，V1 未偿本金未计网贷渠道，V2 新增该路。声明以外的取法未变。
第一笔，客户 0001 人民币，V1 为 1562.00，V2 为 2002.00，差 440 元，同一快照能重现报送差额。
第二笔，客户 0002 人民币，V1 为 705.60，V2 为 1705.61，差 1000.01 元。历史报送为 730.60，比 V1 的回放多 25 元。需追查历史作业版本、原始快照、调前底稿和补录记录，不能直接认定人为调整。
"""
