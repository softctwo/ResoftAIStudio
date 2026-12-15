"""Make a disposable, externally configured SQLite profile and two historic submissions."""

from contextlib import closing
import csv
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import mart_fixture as demo, mapping_excel  # noqa: E402


def publish_for_test(folder):
    from server import test_rulebooks
    from server.workbench import Workbench

    service = Workbench(folder)
    try:
        flow = test_rulebooks.Workflow()
        flow.service = service
        flow.project = "huadong"
        scope = dict(
            source=dict(
                kind="paste",
                title="贷款明细采集口径（合成）",
                text="第一条 借据号必填。\n第二条 贷款余额不得为负数。",
            ),
            target=dict(
                kind="manual",
                name="贷款采集接口",
                columns=[
                    ["CONTRACT_NO", "借据号", "CHAR(12)", "Y"],
                    ["END_BAL", "贷款余额", "DECIMAL(18,2)"],
                ],
            ),
        )
        flow.op("submit", **flow.confirmed(flow.base(scope)))
    finally:
        service.workers.shutdown()


def large_batch(con):
    """One known 100,000-loan population for grouped queries and individual tracing."""
    batch = "B100K"
    day = demo.DAY
    compact = day.replace("-", "")
    total = 0

    def positions():
        nonlocal total
        for i in range(100_000):
            cents = (i * 35_437_631 + 7_919) % 15_439_168
            total += cents
            yield (
                day,
                "001",
                batch,
                f"{i:010d}",
                "CNY",
                f"{cents // 100}.{cents % 100:02d}",
                f"{1 + (i // 10) % 5:02d}",
                f"P{i % 10}",
            )

    con.executemany("INSERT INTO DEMO_LOANS VALUES(?,?,?,?,?,?,?,?)", positions())
    con.execute(
        """INSERT INTO DEMO_RECORDS
        SELECT ?, ORG_ID, BATCH_ID, LOAN_NO, CURRENCY, LOAN_BAL, RISK_CLASS, PRODUCT
        FROM DEMO_LOANS WHERE BATCH_ID=?""",
        (compact, batch),
    )
    con.execute(
        """INSERT INTO DEMO_ONLINE
        SELECT * FROM DEMO_LOANS WHERE BATCH_ID=? AND PRODUCT IN ('P5','P6','P7','P8','P9')""",
        (batch,),
    )
    con.execute(
        """INSERT INTO DEMO_CREDIT
        SELECT ?, ORG_ID, BATCH_ID, LOAN_NO, CURRENCY, CAST(REPLACE(LOAN_BAL, '.', '') AS INTEGER),
               RISK_CLASS, PRODUCT
        FROM DEMO_LOANS WHERE BATCH_ID=? AND PRODUCT IN ('P0','P1','P2','P3','P4')""",
        (compact, batch),
    )
    # A second independent batch isolates numeric defects in the mart.
    con.execute(
        """INSERT INTO DEMO_LOANS
        SELECT DATA_DATE, ORG_ID, 'BQA', LOAN_NO, CURRENCY, CASE LOAN_NO
         WHEN '0000000007' THEN NULL WHEN '0000000014' THEN '1,250.40'
         WHEN '0000000033' THEN '1.2345678901234' WHEN '0000000091' THEN ' 432.10 '
         WHEN '0000000105' THEN '2E5' ELSE LOAN_BAL END,
         CASE WHEN LOAN_NO IN ('0000000007','0000000033') THEN '' ELSE RISK_CLASS END, PRODUCT
        FROM DEMO_LOANS WHERE BATCH_ID=?""",
        (batch,),
    )
    if total != 771_807_801_840:
        raise ValueError("十万笔合成样本合计校验失败")
    con.execute(
        "INSERT INTO DEMO_INDICATORS VALUES (?,?,?,?,?,?)",
        (day, "001", batch, demo.METRIC, "CNY", f"{total // 100}.{total % 100:02d}"),
    )
    # BQA's clean source and wire rows let the analyst isolate mart defects.
    for name, _, _, _, layout in demo.LAYOUTS:
        if name == "loans":
            continue
        columns = layout.split()
        select = [*columns[:2], "'BQA'", *columns[3:]]
        table = "DEMO_" + name.upper()
        con.execute(
            f"INSERT INTO {table} SELECT {','.join(select)} FROM {table} WHERE {columns[2]}=?",
            (batch,),
        )
    con.commit()


def create(folder, *, large=False):
    if any(folder.iterdir()):
        raise ValueError("浏览器测试需使用空的临时文件夹")
    publish_for_test(folder)
    p = demo.profile("huadong")
    db = folder / "mart-test.sqlite3"
    with closing(sqlite3.connect(db)) as con:
        demo.populate(con)
        if large:
            large_batch(con)
    profile = dict(
        id="customer_test",
        project="huadong",
        vendor="中软融鑫适配演练",
        label="合成联测视图",
        orgs=demo.ORGS,
        views=p["views"],
    )
    cfg = dict(
        version=1,
        profiles=[profile],
        links=dict(memory=dict(engine="sqlite", file=str(db))),
    )
    with (folder / "mart-views.json").open("x", encoding="utf8") as out:
        json.dump(cfg, out, ensure_ascii=False)
    for layer in ("report", "wire"):
        header, data = demo.historical(layer, demo.ORGS)
        if layer == "report":
            rows = [header, *[v for _, v in data]]
            (folder / "indicators.xlsx").write_bytes(
                mapping_excel.write_workbook([dict(name="按机构汇总", rows=rows)])
            )
        else:
            with (folder / "records.dat").open(
                "x", encoding="gb18030", newline=""
            ) as out:
                w = csv.writer(out, delimiter="|")
                w.writerow(header)
                w.writerows(v for _, v in data)


if __name__ == "__main__":
    create(Path(sys.argv[1]).resolve(strict=True), large="--large" in sys.argv[2:])
