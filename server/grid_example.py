"""Deterministic synthetic workbooks so renamed copies still remain exercises."""

import io
from functools import lru_cache
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo
from . import mapping_excel


@lru_cache(maxsize=3)
def example(stage):
    baseline = stage == 0
    first = stage == 1
    data = [
        ["01", "企业贷款", "1234567.89", "1200000"],
        ["02", "个人贷款", "436000", "428000"],
        ["03", "票据融资", "251000", "234000"],
        ["04", "其他融资", "62000", "58000"],
        ["05", "合计", "1983567.89", "1920000"],
    ]
    if baseline:
        numbers = [
            ("123.456789", "120"),
            ("43.6", "42.8"),
            ("25.1", "23.4"),
            ("6.2", "5.8"),
            ("198.356789", "192"),
        ]
        rows = [
            ["历史报送留档 · 演练", "", "", ""],
            ["表号：EX01", "机构号：0017", "币种：CNY", "单位：万元"],
            ["报表日期：2026-09-30", "", "金额", ""],
            ["行次", "项目", "期初", "期末"],
            ["", "", "B", "A"],
            *[[a, b, d, c] for (a, b, *_), (c, d) in zip(data, numbers)],
        ]
        merges = ["A1:D1", "C3:D3", "A4:A5", "B4:B5"]
    else:
        if first:
            data[1][2] = "435000"
            data[2][3] = ""
            data[4][2] = "1982567.89"
        rows = [
            ["系统初始化 · 演练", "", "", ""],
            ["表号：EX01", "机构号：0017", "币种：CNY", "单位：元"],
            ["报送日期：2026-09-30", "", "", ""],
            ["项目", "行码", "期末", "期初"],
            ["", "", "A", "B"],
            *[[data[i][1], data[i][0], *data[i][2:]] for i in (2, 1, 3, 0, 4)],
        ]
        merges = ["A1:D1", "A4:A5", "B4:B5"]
    raw = mapping_excel.write_workbook(
        [dict(name="余额表", rows=rows, headerRow=5, freeze="C6", merges=merges, widths=[25, 20, 20, 20])]
    )
    out = io.BytesIO()
    with ZipFile(io.BytesIO(raw)) as book, ZipFile(out, "w") as dest:
        for filename in book.namelist():
            dest.writestr(ZipInfo(filename), book.read(filename), compress_type=ZIP_DEFLATED)
    return out.getvalue()
