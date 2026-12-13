"""Independent workbooks, role files, replies and review evidence, all based on generated examples."""

from argparse import ArgumentParser
from io import BytesIO
from pathlib import Path
from runpy import run_path
import sys
from time import perf_counter
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import local_model, runtime, mapping_store, brief_consistency as flags, test_brief_dispatch as kit  # noqa:E402

samples = run_path(str(Path(__file__).with_name("bench-survey.py")))


def exercise(t, n, model):
    source = samples["fixture"](n)
    width = samples["WIDTH"]
    mapping_store.save(t.s, t.p, source, 0, "答复核查练习")
    packets = []
    t0 = perf_counter()
    while True:
        data = t.op("briefSurvey", t.eng)
        ids = [s["id"] for s in data["scenes"] if s["state"] == "未安排"][:25]
        if not ids:
            break
        args = dict(scenes=ids, stamp=data["stamp"], day="2026-01-01", owner="合成业务")
        plan = t.op("briefPlan", t.eng, **args)
        saved = t.op("briefPlanSave", t.eng, token=plan["token"], confirmed=True, **args)
        packets.extend(dict(record=x) for x in saved["items"])
        assert len(packets) <= 2 * n
    assert len(packets) == 2 * n
    group = t.create(packets)
    files = []
    raw = t.export(group, "全部岗位")
    with ZipFile(BytesIO(raw)) as archive:
        for name in archive.namelist():
            form = kit.opened(archive.read(name))
            for row in form[2]["rows"][1:]:
                scene = row[1].split(" / ")[0]
                k = int(row[0].split("-Q")[-1]) - 7
                value = "按业务确认单核实范围"
                if k >= 0:
                    a = scene.endswith("A")
                    value = f"取自 LOAN_{scene[-1]}.COL_{k:02d}，" + ("按分转元。" if a else "直取。")
                    if k == 0:
                        value = "余额直接取值。"
                    if k == 1 and a:
                        value = "手工台账是否进系统待确认。"
                row[4:9] = [
                    "需补证" if k == 1 and scene.endswith("A") else "已答复",
                    value,
                    "合成岗位",
                    "2026-01-01",
                    row[0],
                ]
            files.append(kit.kit.file(form))
    preview = t.check(files)
    total = 2 * n * (width + 6)
    assert preview["stats"]["fresh"] == total
    t.accept(files, preview)
    t1 = perf_counter()
    with patch.object(local_model, "_request", wraps=local_model._request) as spy:
        board = t.op("briefReplyBoard", t.eng, model=model)
        if model:
            messages = [r.args[2]["messages"] for r in spy.call_args_list if r.args[1] == "/api/chat"]
            assert len(messages) == 1 and not any(
                s in str(messages)
                for s in ["LOAN_", "COL_", "余额", "岗位", "合成", "手工台账", "UTF", "S001", "答复核查练习"]
            )
            print(board["lead"]["mode"], board["lead"]["flag"])
    assert board["stats"]["replies"] == 2 * n * width and board["stats"]["resolved"] == 2 * n * width - n
    counts = board["counts"]
    assert counts[flags.MIXED] == width - 2 and all(
        counts[f] == 1 for f in (flags.CLONE, flags.LEDGER, flags.NEED, flags.DRIFT)
    ), counts
    t2 = perf_counter()
    ref = dict(stamp=board["stamp"], token=board["token"])
    tid = next(x["id"] for x in board["topics"] if x["field"] == "BAL_02")
    rows = []
    while len(rows) < 2 * n:
        detail = t.op("briefReplyRows", t.eng, topic=tid, offset=len(rows), **ref)
        assert detail["entries"]
        rows.extend(detail["entries"])
    assert len({r["scene"] for r in rows}) == 2 * n
    assert all(r["key"] == "Q009" and r["action"] == r["rule"] and not r["flags"] for r in rows)
    t3 = perf_counter()
    with t.op("briefReplySheet", t.eng, topics=[x["id"] for x in board["topics"]], **ref).stream as f:
        result = kit.opened(f.read())[2]["rows"][1:]
    assert len(result) == len({(r[3], r[6]) for r in result}) == 2 * n * width
    assert all(r[21].endswith(r[15]) for r in result)
    assert mapping_store.load(t.s, t.p)["book"] == source
    print(
        f"{len(packets)} 场 {len(files)} 个岗位文件 {total:,} 题 · 建档至回收 {t1 - t0:.2f}s · 核对 {len(result):,} 个字段位置 {t2 - t1:.2f}s · 逐页核实一个议题 {t3 - t2:.2f}s · 内部底稿往返 {perf_counter() - t3:.2f}s"
    )
    print(counts)
    challenge(t, ref, tid, rows)
    assert mapping_store.load(t.s, t.p)["book"] == source


def challenge(t, ref, tid, rows):
    # Choose one recurring field across every scene, then accept only alternating replies.
    from server import interviews

    args = dict(
        title="单位核实",
        owner="复核负责人",
        due=interviews._today(),
        mode="topic",
        ids=[r["packet"]["id"] for r in rows],
        review=ref | dict(topic=tid, prompt="请补充合成输入、换算方法和独立应报结果。"),
    )
    count = len(rows)
    t0 = perf_counter()
    draft = t.op("briefDispatchPlan", t.eng, **args)
    batch = t.op("briefDispatchSave", t.eng, token=draft["token"], confirmed=True, **args)
    assert batch["record"]["total"] == batch["review"]["prior"] == count
    assert sum(v.get("blank", 0) for v in batch["roles"].values()) == count
    raw = t.export(batch, "全部岗位")
    files = []
    selected = set()
    with ZipFile(BytesIO(raw)) as archive:
        for name in archive.namelist():
            form = kit.opened(archive.read(name))
            for r in form[2]["rows"][1:]:
                assert r[0].endswith("-Q009") and not any(r[4:9]) and "【本次补访】" in r[3]
                assert r[0] not in selected
                selected.add(r[0])
                if int(r[0][1:4]) % 2:
                    r[4:9] = [
                        "已答复",
                        "合成样例和单位说明见补访签认单。",
                        "确认岗",
                        "2026-01-20",
                        r[0] + "补件",
                    ]
            if any(r[4] for r in form[2]["rows"][1:]):
                files.append(kit.kit.file(form))
    assert len(selected) == count
    t1 = perf_counter()
    review = t.check(files)
    assert review["stats"]["changes"] == count // 2
    t.accept(files, review, [dict(id=x["id"], reason="据本轮补件签认") for x in review["items"]])
    old = t.op("briefDispatch", t.eng, id=batch["record"]["id"])
    assert all(
        next(iter(m["roles"].values())).get("resolved" if (i + 1) % 2 else "blank") == 1
        and m["version"] == m["revision"] + (i + 1) % 2
        for i, m in enumerate(old["members"])
    )
    print(
        f"单项补访 {len(selected)} 题 · 预检、冻结、分发与回读 {t1 - t0:.2f}s · 采纳 {len(review['items'])} 题、逐场核对 {perf_counter() - t1:.2f}s"
    )


if __name__ == "__main__":
    p = ArgumentParser()
    p.add_argument("--tables", type=int, default=6)
    p.add_argument("--model", action="store_true")
    args = p.parse_args()
    if not 1 <= args.tables <= 53:
        p.error("单批往返按 1 至 53 张目标表")
    model = runtime.start() if args.model else None
    t = kit.Dispatch()
    try:
        t.setUp()
        exercise(t, args.tables, args.model)
    finally:
        t.doCleanups()
        if model:
            model.terminate()
            model.wait(timeout=12)
