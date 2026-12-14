"""Synthetic independent controls matching the five-system exercise. No amounts read from ETL output."""

from __future__ import annotations
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED

from . import compose_practice as source

HEAD = [
    "org_id",
    "customer",
    "as_of",
    "ccy",
    "principal",
    "loan_count",
    "principal__D01",
    "principal__D02",
    "principal__D03",
    "loan_count__D01",
    "loan_count__D02",
    "loan_count__D03",
]


def rows():
    # D01 small business, D02 commercial credit, D03 internet lending.
    return [
        ["001", "0003", source.DAY, "CNY", "0", "0", "0", "0", "0", "0", "0", "0"],
        ["001", "0001", source.DAY, "USD", "60.15", "1", "0", "60.15", "0", "0", "1", "0"],
        ["001", "0002", source.DAY, "CNY", "1705.61", "2", "0", "705.60", "1000.01", "0", "1", "1"],
        ["001", "0001", source.DAY, "CNY", "2002.00", "6", "1258.97", "303.03", "440.00", "2", "2", "2"],
    ]


def files():
    controls = rows()
    matched = source.csv_bytes([HEAD, *controls])
    totals = source.csv_bytes([HEAD[:6], *[r[:6] for r in controls]])
    controls[-1][6:8] = ["1133.97", "428.03"]
    offset = source.csv_bytes([HEAD, *controls])
    controls[-1][6] = "1258.97"
    invalid = source.csv_bytes([HEAD, *controls])
    return [matched, offset, totals, invalid]


def package():
    out = BytesIO()
    with ZipFile(out, "w", compression=ZIP_DEFLATED) as z:
        for title, payload in zip(
            ["01-分路独立凭据", "02-两路差额抵消", "03-仅合计", "04-凭据自身不平"], files(), strict=True
        ):
            z.writestr(title + ".csv", payload)
    return out.getvalue()
