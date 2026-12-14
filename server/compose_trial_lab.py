"""A synthetic signed-source exercise with a net cancellation plus a change outside the inquiry."""

from __future__ import annotations

from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile
from . import compose_practice as lab, mapping_excel
from .compose_replay_lab import KEYS

EXTRA = [
    ("posted_fen", "账载本金（分）", "INTEGER"),
    ("allocated_fen", "摊分余额（分）", "INTEGER"),
    ("aggregate_yuan", "汇总本金（元）", "DECIMAL(22,2)"),
    ("annual_rate", "年利率", "DECIMAL(9,4)"),
]


def book():
    raw = lab.workbook()
    entry = [r for r in raw["sheets"][4]["rows"] if r[2] == "principal_fen"][0]
    for k, name, kind in EXTRA:
        raw["sheets"][4]["rows"].append([*entry[:2], k, name, kind, *entry[5:]])
    raw["name"] = "分客户本金试算.xlsx"
    return raw


def inputs():
    data = lab.inputs()
    extra = [
        ["7601", "11101", "101.01", "0.06"],
        ["10202", "19202", "202.02", "0.04"],
        ["70560", "70460", "705.60", "0.05"],
        ["6015", "5515", "60.15", "0.01"],
    ]
    data[2] = lab.csv_bytes(
        [
            [*lab.COLUMNS[2], *[v[0] for v in EXTRA]],
            *[a + b for a, b in zip(lab.samples()[2], extra, strict=True)],
        ]
    )
    return data


def report(corrected=False):
    return lab.csv_bytes(
        [
            [*KEYS, "principal"],
            ["001", "0001", lab.DAY, "CNY", "1877.00"],
            ["001", "0002", lab.DAY, "CNY", "1705.61" if corrected else "1704.61"],
            ["001", "0001", lab.DAY, "USD", "60.15"],
            ["001", "0003", lab.DAY, "CNY", "0.00"],
        ]
    )


def evidence():
    return lab.csv_bytes(
        [
            [*KEYS, "balance_yuan", "before_yuan"],
            ["001", "0001", lab.DAY, "CNY", "1877.00", "2002.00"],
            ["001", "0002", lab.DAY, "CNY", "1705.61", "1705.61"],
        ]
    )


def package():
    stream = BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as z:
        b = book()
        z.writestr("01-" + b["name"], mapping_excel.write_workbook(b["sheets"]))
        for (alias, *_), item in zip(lab.SOURCE, inputs(), strict=True):
            z.writestr("02-联调快照/" + alias + ".csv", item)
        z.writestr("03-历史本金.csv", report())
        z.writestr("04-独立凭证.csv", evidence())
        z.writestr("05-业务核实单.txt", NOTE.encode("utf-8-sig"))
        z.writestr("06-获准更正.csv", report(True))
    return stream.getvalue()


NOTE = """合成练习 T13，全部字段与数据均为虚构。报告日 2026-11-30。
按机构、客户、报告日、币种比对 principal，单位元。独立凭证按同样的四列标识业务，balance_yuan 为独立复算底数，before_yuan 为调整前记录。
核实信贷系统应计入哪一列。账载本金与摊分余额的原单位为分。先独立试算 posted_fen，再试算 allocated_fen。
核对全场景变化、选外变化、同组内相抵流水。需要独立确认每项业务定义及例外条件，试算结果不得作为口径审批。
练习更正时，先按原历史复测，核实剩下的 1 元差异。第 06 号材料模拟获准更正的历史文件，只能在更正基准复测时使用。
"""
