"""Measure 200 interviews from one project, four returned workbooks, no client data."""

from io import BytesIO
import json
from pathlib import Path
import sys
from time import perf_counter
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import test_brief_dispatch as fixture  # noqa: E402


def check(case):
    x = case.input | dict(text="", source={})
    x["table"]["fields"] = [
        [f"ITEM_{i:03d}", f"金额{i}", "DECIMAL(16,2)", "Y" if i == 0 else "N", "Y"] for i in range(24)
    ]
    briefs = [case.build(x | dict(title=f"合成场次 {i + 1}")) for i in range(200)]
    t0 = perf_counter()
    pool = case.op("briefPool", case.eng)
    assert not pool["more"] and len(pool["items"]) == 200
    saved = case.create(briefs)
    assert saved["record"]["total"] == 6000
    t1 = perf_counter()
    raw = case.export(saved, "全部岗位")
    t2 = perf_counter()
    files = []
    with ZipFile(BytesIO(raw)) as z:
        assert len(z.namelist()) == 4
        for name in z.namelist():
            book = fixture.opened(z.read(name))
            for row in book[2]["rows"][1:]:
                row[4:9] = [
                    "需补证" if row[0].startswith("S001-") else "已答复",
                    row[0] + " · 请按业务确认单取数",
                    "合成甲",
                    "2026-01-01",
                    "证据-01",
                ]
            files.append(fixture.kit.file(book))
    t3 = perf_counter()
    preview = case.check(files)
    assert preview["stats"]["fresh"] == 6000
    assert len({r["brief"] for r in preview["items"]}) == 200
    t4 = perf_counter()
    receipt = case.accept(files, preview)
    t5 = perf_counter()
    assert receipt["record"]["records"] == 200 and receipt["detail"]["resolved"] == 5970
    current = case.op("briefDispatch", id=saved["record"]["id"])
    assert sum(v.get("need", 0) for v in current["roles"].values()) == 30
    assert case.check(files)["stats"]["same"] == 6000
    print(
        f"200 场 · 6000 题 · 4 个岗位 · ZIP {len(raw):,} B · 回传 {len(json.dumps(files)):,} B · 盘点预检与冻结 {t1 - t0:.2f}s · 出表 {t2 - t1:.2f}s · 回收核对 {t4 - t3:.2f}s · 采纳 {t5 - t4:.2f}s · 需补证 30 · 重传新增 0"
    )


if __name__ == "__main__":
    case = fixture.Dispatch()
    try:
        case.setUp()
        check(case)
    finally:
        case.doCleanups()
