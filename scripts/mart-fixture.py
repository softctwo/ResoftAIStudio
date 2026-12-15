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


def create(folder):
    if any(folder.iterdir()):
        raise ValueError("浏览器测试需使用空的临时文件夹")
    publish_for_test(folder)
    p = demo.profile("huadong")
    db = folder / "mart-test.sqlite3"
    with closing(sqlite3.connect(db)) as con:
        demo.populate(con)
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
    create(Path(sys.argv[1]).resolve(strict=True))
