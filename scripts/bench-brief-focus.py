"""Compare topic-specific role workbooks with the remaining open questions, including partial receipts."""

from argparse import ArgumentParser
from pathlib import Path
from runpy import run_path
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import mapping_store, test_brief_dispatch as kit  # noqa: E402

samples = run_path(str(Path(__file__).with_name("bench-survey.py")))


def exercise(t, tables, carry=False, mixed=False, drafts=False, bridge=False):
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

    if drafts:
        consume(t, book, size, raw)
        if bridge:
            align(t, raw, size)
        return
    if carry or mixed:
        drift(t, raw, size, out["record"]["id"])
    if mixed:
        separate(t, book, size, out["record"]["id"])


def drift(t, raw, size, dispatch):
    candidates = raw["sheets"][2]["rows"][5:]
    assert len(candidates) == size
    changed = {r[0] for r in candidates[::10]}
    for r in candidates[::10]:
        r[2] += " · 补充统计范围"
    mapping_store.save(t.s, t.p, raw, 1, "只改部分场景")
    moved = set()
    start = perf_counter()
    rounds = 0
    while len(moved) < size - len(changed):
        args = dict(version=1, demo=False)
        p = t.op("briefCarryPlan", t.eng, **args)
        ok = [r for r in p["items"] if not r["hold"]]
        assert ok and all((r["scene"] in changed) == bool(r["hold"]) for r in p["items"])
        ids = [r["id"] for r in ok]
        revised = t.op(
            "briefCarrySave",
            t.eng,
            **args,
            ids=ids,
            confirmed=True,
            token=p["token"],
            note="统计范围变更单 01",
        )
        assert revised["answered"] == len(ids)
        assert not moved.intersection(ids)
        moved.update(ids)
        rounds += 1
    state = t.op("briefDispatch", t.eng, id=dispatch)
    active = state["roles"][kit.BUS]
    assert active["unlinked"] == len(changed) * samples["WIDTH"]
    assert active["resolved"] == size - len(changed)
    assert [r["total"] for r in t.op("briefCarryIndex", t.eng)["groups"]] == [len(changed)]
    assert mapping_store.load(t.s, t.p)["book"] == raw
    print(
        f"换版 {size} 场 · {len(changed)} 场变化待核 · {rounds} 次衔接 {len(moved)} 场 · 保留 {active['resolved']} 项答复 · 复核与入档 {perf_counter() - start:.2f}s"
    )


def consume(t, book, size, raw):
    for n, r in enumerate(book[2]["rows"][1:], 2):
        text = kit.kit.reply(
            "通过本场独立核验，按业务编号确定粒度" if r[0].endswith("Q007") else f"按确认单第 {n} 行独立核实"
        )
        r[4:9] = [text[k] for k in kit.kit.forms.FIELDS]
    files = [kit.kit.file(book)]
    p = t.check(files)
    assert p["stats"]["fresh"] == size * (samples["WIDTH"] - 1)
    t.accept(files, p)
    drafts = set()
    seen = set()
    times = [0.0] * 3
    batches = 0
    while len(seen) < size:
        start = perf_counter()
        plan = t.op("briefDraftPlan", t.eng)
        ids = []
        for r in plan["items"]:
            assert not r["hold"], r
            assert not r["source"] and r["counts"]["fields"] == samples["WIDTH"]
            assert r["counts"]["pending"] == 6 and r["resolved"] == samples["WIDTH"]
            assert r["id"] not in seen
            ids.append(r["id"])
            seen.add(r["id"])
        assert ids
        a = perf_counter()
        args = dict(
            token=plan["token"], ids=ids, confirmed=True, note="演练核实回传，保留未答题", acceptOpen=True
        )
        with t.op("briefDraftSheet", t.eng, **args).stream as f:
            sheets = kit.opened(f.read())
        assert len(sheets[3]["rows"]) == len(ids) * samples["WIDTH"] + 1
        b = perf_counter()
        saved = t.op("briefDraftSave", t.eng, **args)
        assert len(saved["items"]) == len(ids)
        for row in saved["items"]:
            assert row["id"] not in drafts and row["origin"] in ids
            drafts.add(row["id"])
            d = t.op("detail", t.eng, id=row["id"])
            assert d["record"]["state"] == "草稿" and d["brief"]["id"] == row["origin"]
            assert not any(p["ack"] for p in d["plan"]["picks"])
        c = perf_counter()
        batches += 1
        times = [times[0] + a - start, times[1] + b - a, times[2] + c - b]
    assert size == len(drafts) == len(seen)
    assert t.op("briefDraftPlan", t.eng)["total"] == 0 and mapping_store.load(t.s, t.p)["book"] == raw
    print(
        f"{size} 场 · {size * samples['WIDTH']:,} 项字段答复 · {batches} 批 · 预检 {times[0]:.2f}s · 四页 Excel 重核与回读 {times[1]:.2f}s · 保存并逐份回读 {len(drafts)} 份独立草稿 {times[2]:.2f}s · 无确认，无 Mapping 改动"
    )


def align(t, raw, size):
    candidates = raw["sheets"][2]["rows"][5:]
    assert len(candidates) == size
    changed = {r[0] for r in candidates[::10]}
    for r in candidates[::10]:
        r[2] += " · 口径发生变化"
    mapping_store.save(t.s, t.p, raw, 1, "仅修改一成场景")
    start = perf_counter()
    ids = set()
    fields = 0
    cycles = 0
    while len(ids) < size - len(changed):
        p = t.op("bridgePlan", t.eng, version=1)
        valid = []
        for r in p["items"]:
            scene = r["title"].split(" · ")[0]
            assert (scene in changed) == bool(r["hold"]), r
            if not r["hold"]:
                valid.append(r["id"])
        assert valid
        batch = t.op(
            "bridgeSave",
            t.eng,
            version=1,
            ids=valid,
            token=p["token"],
            note="未改动字段，按原题逐场衔接",
            confirmed=True,
        )
        assert len(batch["items"]) == len(valid)
        cycles += 1
        for item in batch["items"]:
            row = item["row"]
            assert row["revision"] == 2 and row["series"] not in ids
            ids.add(row["series"])
            d = t.op("detail", t.eng, id=row["id"])
            assert d["latestBridge"]["kept"] == 0 and d["sourceBrief"]["batch"]
            assert d["analysis"]["source"]["version"] == 2 and not any(x["ack"] for x in d["plan"]["picks"])
            fields += len(d["analysis"]["fields"])
    assert t.op("bridgeIndex", t.eng)["groups"][0]["total"] == len(changed)
    assert fields == samples["WIDTH"] * (size - len(changed)) and mapping_store.load(t.s, t.p)["book"] == raw
    print(
        f"换版核实 {size} 场，{len(changed)} 场有变化待核 · {cycles} 批衔接 {len(ids)} 份草稿，逐份回读 {fields:,} 个字段、原题和换版摘要 · {perf_counter() - start:.2f}s"
    )


def separate(t, book, size, dispatch):
    hold = set()
    for n, r in enumerate(book[2]["rows"][1:], 2):
        ix = int(r[0][1:4]) - 1
        if ix % 10 == 0:
            hold.add((str(n), r[0]))
            answer = "只作暂缓检查，不应进入候选"
        elif r[0].endswith("Q007"):
            answer = "通过本场独立核验，按业务编号确定粒度"
        else:
            answer = f"按确认单第 {n} 行独立核实"
        text = kit.kit.reply(answer)
        r[4:9] = [text[k] for k in kit.kit.forms.FIELDS]
    files = [kit.kit.file(book)]
    start = perf_counter()
    strict = t.check(files)
    assert strict["stats"]["failed"] == 1 and not strict["items"]
    sha = strict["files"][0]["sha"]
    review = t.op("briefReceive", t.eng, files=files, separate=[sha])
    stats = review["stats"]
    assert stats["deferred"] == len(hold)
    assert stats["same"] == (size - (size + 9) // 10)
    assert stats["fresh"] + stats["same"] + len(hold) == size * samples["WIDTH"]
    assert "只作暂缓检查" not in str(review)
    receipt = t.accept(files, review, separate=[sha], confirmDeferred=True, deferNote="已登记代理变更待核")
    assert receipt["record"]["applied"] == stats["fresh"]
    with t.op("briefDeferredFile", t.eng, **kit.kit.identity(receipt)).stream as file:
        result = kit.opened(file.read())
    assert {(r[1], r[2]) for r in result[1]["rows"][1:]} == hold
    assert all(r[9] == sha for r in result[1]["rows"][1:])
    check = t.op("briefReceive", t.eng, files=files, separate=[sha])
    assert not check["stats"]["fresh"] and check["stats"]["same"] == stats["replies"]
    assert t.op("briefDispatch", t.eng, id=dispatch)["roles"][kit.BUS]["resolved"] == stats["replies"]
    print(
        f"原件 {size * samples['WIDTH']} 题 · 暂缓清单核实 {len(hold)} 行 · 与存档相同 {stats['same']} · 采纳 {stats['fresh']} · 重传新增 0 · 共 {perf_counter() - start:.2f}s"
    )


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--tables", type=int, default=6)
    parser.add_argument("--carry", action="store_true")
    parser.add_argument("--mixed", action="store_true")
    parser.add_argument("--drafts", action="store_true")
    parser.add_argument("--bridge", action="store_true")
    args = parser.parse_args()
    if args.bridge:
        args.drafts = True
    if args.drafts and (args.carry or args.mixed):
        parser.error("批量草稿和提纲衔接请分开运行")
    if not 1 <= args.tables <= 60:
        parser.error("请选择 1 到 60 张待核实的表")
    t = kit.Dispatch()
    try:
        t.setUp()
        exercise(t, args.tables, args.carry, args.mixed, args.drafts, args.bridge)
    finally:
        t.doCleanups()
