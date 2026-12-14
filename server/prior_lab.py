"""Fictitious cross-project fixtures for verifying exact re-use of a non-semantic amount column."""

from __future__ import annotations

from hashlib import sha256
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile
from . import blend_lab as base, mapping_excel

LOCAL = ["应报范围", "客户档案", "信贷前台", "小微借据", "网贷借据"]
DONOR = [s[1] for s in base.loan.SOURCE]
PRODUCTS = ["FACILITY", "PARTY", "LENDING", "MICRO", "ONLINE"]
RECORD = """模拟项目验收范围 · L-19，仅供合成测试，不能作为客户签收记录或项目授权。
业务范围 DEMO.LOAN，版本 LAB-1，五套字典各首版。已在合成场景 JOINT 核实八项字段与同日报送范围。
约定该样例中网贷账项 A803 表示按借据核实的未偿本金，单位万元。逐笔复核本金折算，不含应收息。
三路采用同一借据编号范围。没有当日借据，经独立核实后按零。实际空金额拒绝。
仅在两个合成演练项目之间验证取法参考，保留各自字典与独立评审，禁止用于真实业务。"""


def example(digest):
    return any(
        sha256(text.encode(codec)).hexdigest() == digest
        for text in (RECORD, RECORD.replace("\n", "\r\n"))
        for codec in ("utf-8", "utf-8-sig")
    )


def fields(i):
    rows = base.dictionary(i)
    if i == 4:
        rows[-1][1] = "A803"
        rows[-1][3] = "账项803（万元）"
    return rows


def accepted():
    raw = base.loan.workbook()
    sheets = {v["name"]: v["rows"] for v in raw["sheets"]}
    catalog = sheets["源字段目录"]
    del catalog[1:]
    for i, name in enumerate(DONOR):
        for tab, f, kind, text, nullable, pk, caption in fields(i):
            catalog.append([name, tab, f, text, kind, caption, "", "", nullable])
    for row in sheets["取数来源"][1:]:
        if row[4] == "明细":
            row[7] = "unit,as_of,currency,loan_no"
    for row in sheets["字段组成"][1:]:
        if row[3] == "unpaid_wan":
            row[3] = "A803"
    return raw


def dictionaries(names):
    return mapping_excel.write_workbook(
        [dict(name=n, headerRow=1, rows=[base.HEAD, *fields(i)]) for i, n in enumerate(names)]
    )


def inputs():
    return [v.replace(b"unpaid_wan", b"A803") for v in base.loan.inputs()]


def package():
    out = BytesIO()
    with ZipFile(out, "w", compression=ZIP_DEFLATED) as z:
        z.writestr("01-来源项目/取数工作簿.xlsx", mapping_excel.write_workbook(accepted()["sheets"]))
        z.writestr("01-来源项目/五套验收字典.xlsx", dictionaries(DONOR))
        z.writestr("01-来源项目/合成验收记录.txt", RECORD.encode("utf-8-sig"))
        z.writestr("02-接收项目/目标接口.xlsx", mapping_excel.write_workbook(base.interface()["sheets"]))
        z.writestr("02-接收项目/本项目字典.xlsx", dictionaries(LOCAL))
        z.writestr(
            "02-接收项目/合成访谈记录.txt", base.MINUTES.replace("网贷", "网贷账项 A803").encode("utf-8-sig")
        )
        for name, raw in zip(LOCAL, inputs(), strict=True):
            z.writestr("02-接收项目/日终快照/" + name + ".csv", raw)
        rows = [["来源系统", "本项目系统", "上游产品", "产品版本", "业务场景"]]
        rows.extend([[a, b, c, "LAB-1", "DEMO.LOAN"] for a, b, c in zip(DONOR, LOCAL, PRODUCTS, strict=True)])
        z.writestr("00-系统对应清单.csv", base.loan.csv_bytes(rows))
    return out.getvalue()
