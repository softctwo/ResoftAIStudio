"""Offline return desk capacity and idempotence. All work lives in a disposable project."""

from pathlib import Path
import sys
from time import perf_counter
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import test_briefings as kit, brief_returns as intake  # noqa:E402


def check(case):
    x = case.input
    x.update(text="", title="合成回收", source={})
    x["table"]["fields"] = [
        [f"ITEM_{i:03d}", f"业务字段{i}", "VARCHAR(20)", "Y" if i == 0 else "N", "Y"] for i in range(94)
    ]
    files = []
    for i in range(60):
        brief = case.build(x | dict(title=f"合成工作簿 {i + 1}"))
        sheets = case.workbook(brief)
        for row in sheets[1]["rows"][1:]:
            value = kit.reply(
                answer=f"业务口径待核对，测试位置 {i:02d}-{row[0]}",
                status="需补证" if i % 5 == 0 else "已答复",
            )
            kit.fill(sheets, row[0], value)
        files.append(kit.file(sheets))
    started = perf_counter()
    review = case.op("briefReceive", case.eng, files=files)
    mid = perf_counter()
    assert review["stats"]["fresh"] == intake.MAX_ROWS
    batch = dict(
        files=files,
        confirmed=True,
        token=review["token"],
        selection=[dict(id=r["id"]) for r in review["items"]],
    )
    length = len(json.dumps(batch, ensure_ascii=False).encode())
    assert length < 32_000_000
    record = case.op("briefAdopt", case.eng, **batch)
    commit = perf_counter()
    assert record["record"]["applied"] == 6000 and record["detail"]["resolved"] == 4800
    assert len(record["detail"]["applied"]) == 60
    assert case.op("briefReceipt", id=record["record"]["id"]) == record
    assert case.op("briefReceive", files=files)["stats"]["same"] == 6000
    print(
        f"60 份 · 6000 项 · JSON {length:,} B · 预检 {mid - started:.2f}s · 重核并采纳 {commit - mid:.2f}s · 重传新增 0"
    )


if __name__ == "__main__":
    case = kit.Kit()
    try:
        case.setUp()
        check(case)
    finally:
        case.doCleanups()
