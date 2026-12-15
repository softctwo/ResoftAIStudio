"""Deterministic synthetic DB rows. No project data or third-party DDL is used."""

from __future__ import annotations
from collections import defaultdict
from decimal import Decimal
import sqlite3

DAY = "2026-03-31"
ORGS = ["001", "002"]
BATCHES = ["B01", "B02"]
METRIC = "LN_BAL"
LAYOUTS = [
    (
        "credit",
        "信贷系统",
        "source",
        "分",
        "BIZ_DT BRANCH RUN_NO BILL_NO CCY OUTSTANDING_FEN RISK_CODE PRODUCT_CODE",
    ),
    (
        "online",
        "网贷系统",
        "source",
        "元",
        "AS_OF ORG RUN_ID LOAN_ID CURR PRINCIPAL RISK_GRADE PRODUCT_ID",
    ),
    (
        "loans",
        "贷款集市",
        "mart",
        "元",
        "DATA_DATE ORG_ID BATCH_ID LOAN_NO CURRENCY LOAN_BAL RISK_CLASS PRODUCT",
    ),
    (
        "indicators",
        "报表指标",
        "report",
        "元",
        "RPT_DATE ORG_ID BATCH_ID ITEM_NO CURRENCY ITEM_VALUE",
    ),
    (
        "records",
        "报送报文",
        "wire",
        "元",
        "REPORT_DT ORG_CODE BATCH_NO CONTRACT_NO CCY END_BAL CLASS_CODE PROD_CODE",
    ),
]
# Cent-exact source controls and an independently materialized historical return.
SOURCE = [
    ("001", "000101", "CNY", "128400.25", "01", "P1"),
    ("001", "000102", "CNY", "71200.00", "02", "P1"),
    ("001", "000103", "USD", "3290.00", "01", "P1"),
    ("001", "000204", "CNY", "39800.50", "03", "P2"),
    ("001", "000205", "CNY", "2600.00", "01", "P2"),
    ("002", "000106", "CNY", "12000.00", "02", "P1"),
    ("002", "000207", "CNY", "8199.99", "01", "P2"),
]
RETURNS = [
    ("001", "000101", "CNY", "128400.25", "01", "P1"),
    ("001", "000102", "CNY", "70100.00", "02", "P1"),
    ("001", "000103", "USD", "3290.00", "01", "P1"),
    ("001", "000204", "CNY", "39800.50", "03", "P2"),
    ("001", "000208", "CNY", "1800.00", "02", "P2"),
    ("002", "000106", "CNY", "12000.00", "02", "P1"),
    ("002", "000207", "CNY", "8199.99", "01", "P2"),
]
RETURN_TOTALS = [
    ("001", METRIC, "CNY", "240100.75"),
    ("001", METRIC, "USD", "3290.00"),
    ("002", METRIC, "CNY", "20199.99"),
]


def profile(project):
    from . import dbx_connector as cx

    links = dict(memory=dict(engine="fixture", dialect="sqlite"))
    views = []
    for name, label, layer, unit, layout in LAYOUTS:
        columns = layout.split()
        scope = dict(zip(("day", "org", "batch"), columns[:3], strict=True))
        titles = [
            "报告日",
            "机构",
            "批次",
            "指标代码" if layer == "report" else "借据号",
            "币种",
            "指标值" if layer == "report" else "贷款余额",
            "风险分类",
            "产品代码",
        ]
        views.append(
            cx._view(
                dict(
                    id=name,
                    label=label,
                    layer=layer,
                    unit=unit,
                    table="DEMO_" + name.upper(),
                    columns=columns,
                    scope=scope,
                    link="memory",
                    titles=dict(zip(columns, titles[: len(columns)], strict=True)),
                    dateFormat="YYYYMMDD"
                    if name in ("credit", "records")
                    else "YYYY-MM-DD",
                ),
                links,
            )
        )
    return dict(
        id=cx.DEMO,
        project=project,
        label="贷款报送演练库",
        vendor="合成数据",
        demo=True,
        orgs=ORGS,
        views=views,
        links=links,
        limit=cx.MAX_ROWS,
        example=dict(day=DAY, batches=BATCHES),
    )


def _rows(name, batch):
    if name in ("credit", "online"):
        for org, key, ccy, amount, risk, product in SOURCE:
            if name == "credit" and product == "P1":
                yield org, key, ccy, str(int(Decimal(amount) * 100)), risk, product
            if name == "online" and product == "P2":
                yield org, key, ccy, amount, risk, product
    elif name == "indicators":
        if batch == "B01":
            yield "001", METRIC, "CNY", "242100.75"
            yield "001", METRIC, "USD", "3290.00"
            yield "002", METRIC, "CNY", "20199.99"
        else:
            totals = defaultdict(Decimal)
            for org, _, ccy, amount, _, _ in SOURCE:
                totals[org, ccy] += Decimal(amount)
            for (org, ccy), amount in totals.items():
                yield org, METRIC, ccy, str(amount)
    else:
        for org, key, ccy, amount, risk, product in SOURCE:
            if batch == "B01":
                if key == "000101":
                    amount = "128300.25"
                if key == "000204":
                    risk = "" if name == "loans" else "99"
                if key == "000205":
                    if name == "loans":
                        continue
                    amount = "-2600.00"
                if key == "000102" and name == "records":
                    amount = "71000.00"
                if key == "000207" and name == "records":
                    yield org, key, ccy, amount, risk, product
            yield org, key, ccy, amount, risk, product


def populate(con):
    for view in profile("")["views"]:
        name = view["id"]
        day = DAY.replace("-", "") if view["dateFormat"] == "YYYYMMDD" else DAY
        columns = view["columns"]
        cols = ", ".join('"' + c + '" TEXT' for c in columns)
        con.execute(f"""CREATE TABLE "{view["table"]}" ({cols})""")
        params = ",".join("?" for _ in columns)
        con.executemany(
            f"""INSERT INTO "{view["table"]}" VALUES ({params})""",
            (
                (day, org, batch, *data)
                for batch in BATCHES
                for org, *data in _rows(name, batch)
            ),
        )
    con.commit()


def database():
    con = sqlite3.connect(":memory:")
    populate(con)
    return con


def historical(layer, orgs):
    report = layer == "report"
    head = (
        ["报告日", "机构", "指标代码", "币种", "指标值"]
        if report
        else ["报告日", "机构", "借据号", "币种", "贷款余额", "风险分类", "产品代码"]
    )
    rows = RETURN_TOTALS if report else RETURNS
    return head, [(i, [DAY, *r]) for i, r in enumerate(rows, 2) if r[0] in orgs]
