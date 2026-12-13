"""Compare topic-specific role workbooks with the remaining open questions, including partial receipts."""

from argparse import ArgumentParser
from pathlib import Path
from runpy import run_path
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import mapping_store, test_brief_dispatch as kit  # noqa: E402

samples = run_path(str(Path(__file__).with_name("bench-survey.py")))


def exercise(t, tables):
    raw = samples["fixture"](tables + 2)
    width = samples["WIDTH"]
    # Two complete definitions, both with different choices. Blank only the remaining interfaces.
    for row in raw["sheets"][3]["rows"][4 * width + 1 :]:
        del row[2:]
    mapping_store.save(t.s, t.p, raw, 0, "合成演练")
    packets = []
    for i in range(0, tables * 2, 30):
        scan = t.op("briefSurvey", t.eng)
        ids = sorted(r["id"] for r in scan["scenes"])[4 + i : 4 + i + 30]
        args = dict(scenes=ids, stamp=scan["stamp"], day="2026-01-26", owner="合成业务")
        plan = t.op("briefPlan", t.eng, **args)
        records = t.op("briefPlanSave", t.eng, token=plan["token"], confirmed=True, **args)["items"]
        packets.extend(dict(record=r) for r in records)
    size = tables * 2
    assert len(packets) == size
    start = perf_counter()
    pool = t.op("briefPool", t.eng, subject="multiple")["items"]
    total = sum(sum(s["pending"].values()) for s in pool)
    assert total == size * (width + 6)
    assert sum(sum(s["matched"].values()) for s in pool) == size * width
    out = t.create(packets, mode="multiple")
    assert out["record"]["total"] == size * width
    book = kit.opened(t.export(out))
    assert all(r[-1].count("请指出业务分支") == 1 for r in book[3]["rows"][1:])
    assert not any(v in str(book) for v in ["LOAN_A", "LOAN_B", "COL_00", "分转元"])
    expected = {f"S{i:03d}-Q{j:03d}" for i in range(1, size + 1) for j in range(7, 7 + width)}
    assert {r[0] for r in book[2]["rows"][1:]} == expected
    split = perf_counter()
    keys = t.create(packets, mode="keyFields")
    single = kit.opened(t.export(keys))
    assert len(single[2]["rows"]) == size + 1
    for row in single[2]["rows"][1:]:
        assert row[0].endswith("Q007")
        kit.fill(single, row[0], kit.kit.reply("通过本场独立核验，按业务编号确定粒度"))
    files = [kit.kit.file(single)]
    result = t.check(files)
    assert result["stats"]["fresh"] == size
    t.accept(files, result)
    updated = t.op("briefDispatch", t.eng, id=out["record"]["id"])
    assert updated["roles"][kit.BUS]["resolved"] == size and updated["roles"][kit.BUS]["blank"] == size * (
        width - 1
    )
    again = t.op("briefPool", t.eng, subject="keyFields")
    assert not any(x["matched"] for x in again["items"])
    assert mapping_store.load(t.s, t.p)["book"] == raw
    print(
        f"{size} 场 · {total} 道待答中筛出 {len(expected)} 道多取法 · 预检、冻结和岗位文件核对 {split - start:.2f}s"
    )
    print(
        f"另按业务键独立核实 {size} 题 · 回收、交叉核对与排重 {perf_counter() - split:.2f}s · 未改变 Mapping"
    )


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--tables", type=int, default=6)
    args = parser.parse_args()
    if not 1 <= args.tables <= 60:
        parser.error("请选择 1 到 60 张待核实的表")
    t = kit.Dispatch()
    try:
        t.setUp()
        exercise(t, args.tables)
    finally:
        t.doCleanups()
