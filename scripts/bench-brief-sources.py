"""Reconcile a real multi-scene Excel response through project metadata to independent drafts."""

from argparse import ArgumentParser
from pathlib import Path
from runpy import run_path
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import mapping_store, test_brief_dispatch as kit, test_brief_sources  # noqa: E402

samples = run_path(str(Path(__file__).with_name("bench-survey.py")))
WIDTH = samples["WIDTH"]


def exercise(t, tables):
    raw = samples["fixture"](tables + 2)
    for r in raw["sheets"][3]["rows"][WIDTH * 4 + 1 :]:
        del r[2:]
    mapping_store.save(t.s, t.p, raw, 0, "合成空白场景与参照")
    packets = []
    count = tables * 2
    for i in range(0, count, 30):
        scan = t.op("briefSurvey", t.eng)
        ids = sorted(r["id"] for r in scan["scenes"])[i + 4 : i + 34]
        args = dict(scenes=ids, stamp=scan["stamp"], day="2026-01-26", owner="合成业务")
        p = t.op("briefPlan", t.eng, **args)
        saved = t.op("briefPlanSave", t.eng, token=p["token"], confirmed=True, **args)
        packets.extend(dict(record=r) for r in saved["items"])
    export = t.create(packets, mode="multiple")
    book = kit.opened(t.export(export))
    rows = book[2]["rows"]
    assert len(rows) == count * WIDTH + 1
    assert "ODS_" not in str(rows)
    header = "table,field,type,name,nullable,pk\n"
    active = [header]
    duplicate = [header]
    for i in range(1, count + 1):
        for j in range(WIDTH):
            row = f'ODS_{i:03d},AMT_{j:02d},"DECIMAL(16,2)",合成本金余额{j:02d},N,{"N" if j else "Y"}\n'
            active.append(row)
            if i % 5 == 0:
                duplicate.append(row)
    asset = test_brief_sources.Sources.asset(t, system="信贷", data="".join(active))
    if count >= 5:
        test_brief_sources.Sources.asset(t, system="历史", data="".join(duplicate))
    # A respondent sorts the rows. The original row number is never a key.
    for row in rows[1:]:
        i = int(row[0][1:4])
        j = int(row[0].split("Q")[1]) - 7
        field = f"AMT_{j:02d}" if j != WIDTH - 1 or i % 7 else "ABSENT"
        rule = "分转元" if i % 2 else "直取"
        ans = kit.kit.reply(f"取自 ODS_{i:03d}.{field}，{rule}。")
        row[4:9] = [ans[k] for k in kit.kit.forms.FIELDS]
    rows[1:] = rows[:0:-1]
    files = [kit.kit.file(book)]
    start = perf_counter()
    checked = t.check(files)
    assert checked["stats"]["fresh"] == count * WIDTH
    t.accept(files, checked)
    print(f"{count} 场，{count * WIDTH:,} 项独立答复，逆序 Excel 核对回收 {perf_counter() - start:.2f}s")
    seen = set()
    refs = automatic = missing = ambiguous = 0
    times = [0.0] * 3
    while len(seen) < count:
        start = perf_counter()
        p = t.op("briefDraftPlan", t.eng)
        selected = {}
        for r in p["items"]:
            assert not r["hold"] and not r["source"] and not r["counts"]["grounded"], r
            lookup = r["lookup"]
            assert lookup["total"] == WIDTH
            opt = next(o for o in lookup["options"] if o["asset"] == asset)
            i = int(opt["table"].split("_")[1])
            assert i not in seen
            seen.add(i)
            assert opt["single"] == bool(i % 5 and i % 7), opt
            automatic += opt["single"]
            missing += lookup["missed"]
            ambiguous += lookup["ambiguous"]
            selected[r["id"]] = opt["token"]
        assert selected
        plan = t.op("briefDraftPlan", t.eng, bindings=selected)
        for item in plan["items"]:
            assert item["counts"]["grounded"] == WIDTH - item["lookup"]["missed"], item
        a = perf_counter()
        args = dict(
            bindings=selected,
            ids=list(selected),
            confirmed=True,
            acceptSources=True,
            acceptOpen=True,
            note="逐场选择业务确认的信贷系统",
            token=plan["token"],
        )
        with t.op("briefDraftSheet", t.eng, **args).stream as f:
            sheets = kit.opened(f.read())
        assert len(sheets) == 5
        assert (
            len(sheets[-1]["rows"])
            == len(selected) * WIDTH + sum(r["lookup"]["ambiguous"] for r in plan["items"]) + 1
        )
        b = perf_counter()
        output = t.op("briefDraftSave", t.eng, **args)
        for row in output["items"]:
            doc = t.op("detail", t.eng, id=row["id"])
            origin = doc["analysis"]["origin"]
            assert origin["id"] == asset == doc["sourceBrief"]["binding"]["asset"]
            i = int(origin["table"].split("_")[1])
            for j, pick in enumerate(doc["plan"]["picks"]):
                assert not pick["ack"]
                if i % 7 == 0 and j == WIDTH - 1:
                    assert pick["action"] == "待追问"
                else:
                    assert pick["action"] == "采用" and pick["field"] == f"AMT_{j:02d}"
                    assert pick["rule"] == ("分转元" if i % 2 else "直取")
                    refs += 1
        times[0] += a - start
        times[1] += b - a
        times[2] += perf_counter() - b
    assert missing == count // 7 and refs == WIDTH * count - missing
    assert ambiguous == count // 5 * WIDTH - count // 35
    assert not t.op("briefDraftPlan", t.eng)["total"]
    assert mapping_store.load(t.s, t.p)["book"] == raw
    print(
        f"唯一无警示 {automatic} 场 · 跨系统重名 {ambiguous:,} 处 · 缺列 {missing} · 确认主表后本题候选 0 → {refs:,}，逐条回读字段及单位，无确认或 Mapping 写入"
    )
    print(f"反查和重算 {times[0]:.2f}s · 五页核实表重核回读 {times[1]:.2f}s · 批量保存与回读 {times[2]:.2f}s")


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--tables", type=int, default=6)
    args = parser.parse_args()
    if not 1 <= args.tables <= 60:
        parser.error("请选择 1 到 60 张待核实的表")
    case = kit.Dispatch()
    try:
        case.setUp()
        exercise(case, args.tables)
    finally:
        case.doCleanups()
