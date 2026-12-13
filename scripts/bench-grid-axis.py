"""Check 250 items over 1,000 raw values, permuted baseline, and independent rounding errors."""

from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryFile
from time import perf_counter, sleep
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import (
    batches,
    materials,
    mapping_excel,
    reconciliation as rec,
    test_report_grids as g,
    test_grid_breakdown as fixture,
    test_brief_dispatch as reader,
)  # noqa: E402


def make(t, n):
    pair = fixture.pair
    day = fixture.DAY
    plan = dict(
        name="项目列复算",
        scheme="历史报送",
        date=day,
        org="0017",
        currency="CNY",
        report="EX01",
        units=pair("元"),
        layouts={},
    )
    config = dict(
        name="指标明细",
        scheme=plan["scheme"],
        date=day,
        mode="detail",
        keys=[pair("key")],
        groups=[pair("org"), pair("ccy"), pair("class")],
        value=pair("amt"),
        units=pair("元"),
    )
    for side in rec.SIDES:
        current = side == "left"
        sheet = [["合成明细核实"], ["列名称", "行码", "期末"], ["", "行次", "01"]]
        for code in range(250) if current else reversed(range(250)):
            offset = 1 if code % (50 if current else 100) == 0 else 0
            sheet.append(
                ["业务类型 " + str(code), f"{code:03d}", str(n // 250 * (11 if current else 10) + offset)]
            )
        content = mapping_excel.write_workbook(
            [dict(name="指标", rows=sheet, freeze="C4", widths=[30, 15, 20], headerRow=3)]
        )
        plan[side] = dict(id=t.upload(content, side + ".xlsx")["id"], sheet="指标")
        plan["layouts"][side] = dict(
            kind="area", area="C4:C253", rowCode="B", rowName="A", colCode=3, colName=2
        )
        with TemporaryFile() as f:
            f.write(b"key,org,ccy,class,amt\n")
            for i in range(n):
                f.write(f"{i:08},0017,CNY,P{i % 1000:04d},{11 if current else 10}\n".encode())
            size = f.tell()
            f.seek(0)
            config[side] = dict(id=materials.store(t.s, t.p, side + ".csv", size, f)["id"])
    grid = t.run_grid(plan=plan, note="合成练习按统一行码和报告期核对")
    started = perf_counter()
    ref = t.call("submit", config=config)
    while (detail := t.call("detail", **ref))["state"] in batches.RUNNING:
        sleep(0.04)
    assert detail["state"] == "ready", detail["step"]
    print(f"明细各 {n:,} 行 · 核对 {perf_counter() - started:.2f}s", flush=True)
    return dict(
        id=grid["id"],
        detail=detail["id"],
        k=rec.dump(["0017", "EX01", "000", "01", "CNY"]),
        org="g0",
        currency="g1",
        axis="g2",
        filters=[],
        note="合成练习按明细分类与指标行码对照",
    )


def run(t, n):
    args = make(t, n)
    start = perf_counter()
    view = t.call("gridAxis", **args)
    profile = perf_counter()
    assert len(view["codes"]) == 1000 and len(view["targets"]) == 250
    req = args | dict(
        stamp=view["stamp"],
        confirmed=True,
        assign=[dict(value=f"P{i:04d}", code=f"{i // 4:03d}", reason="") for i in range(1000)],
    )
    out = t.call("gridAxisRun", **req)
    stop = perf_counter()
    assert out["selected"] == 250 and out["stats"] == {"两侧偏离": 3, "本次偏离": 2, "两侧对平": 245}
    for i, r in enumerate(out["outcomes"]):
        assert r["code"] == f"{i:03d}" and r["counts"] == [n // 250, n // 250]
        assert r["initialGap"] == str(int(i % 50 == 0)) and r["priorGap"] == str(-int(i % 100 == 0))
        assert r["net"] == str(n // 250)
    print(
        f"读取 1,000 个分类 {profile - start:.2f}s · 复算 250 个分项 {stop - profile:.2f}s · {out['stats']}",
        flush=True,
    )
    with t.call("gridAxisFile", **req, token=out["token"]).stream as f:
        _, form, detail = reader.opened(f.read())
        assert len(form["rows"]) == 251 and len(detail["rows"]) == 1001
        assert all(r[5] == f"{i // 4:03d}" for i, r in enumerate(detail["rows"][1:]))
    print(f"导出重核并回读全部归类 {perf_counter() - stop:.2f}s", flush=True)


if __name__ == "__main__":
    p = ArgumentParser()
    p.add_argument("--rows", type=int, default=20000)
    n = p.parse_args().rows
    if not 1000 <= n <= 1000000 or n % 1000:
        p.error("每侧行数须为 1,000 的倍数且不超过一百万")
    t = g.Matrices()
    try:
        t.setUp()
        run(t, n)
    finally:
        t.doCleanups()
