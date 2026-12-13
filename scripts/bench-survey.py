"""Exercise a whole workbook before any interviews. No customer inputs needed."""

import argparse
import base64
from pathlib import Path
import sys
import tempfile
from time import perf_counter
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import blueprint, workbench, meetings, mapping_store, local_model, runtime, mapping_excel  # noqa:E402

WIDTH = 50


def fixture(tables):
    sheets = blueprint.empty()
    for n in range(1, tables + 1):
        tid = f"T{n:03d}"
        sheets["目标表目录"].append([tid, "OUT_" + tid, f"主题 {n}", "信贷", "合成岗位"])
        for j in range(WIDTH):
            sheets["目标字段"].append(
                [
                    tid,
                    tid + f"_F{j:02d}",
                    f"BAL_{j:02d}",
                    f"合成本金余额{j:02d}",
                    "DECIMAL(18,2)" if n % 2 else "DECIMAL(20,2)",
                    "Y" if not j else "N",
                    "Y",
                ]
            )
        for mode in ("A", "B"):
            sid = f"S{n:03d}" + mode
            sheets["取数场景"].append([sid, tid, "代理" if mode == "B" else "自营"])
            for j in range(WIDTH):
                sheets["字段映射"].append(
                    [
                        sid,
                        tid + f"_F{j:02d}",
                        mode,
                        f"LOAN_{mode}",
                        f"COL_{j:02d}",
                        "分转元" if mode == "A" else "直取",
                    ]
                )
    return dict(name="多表合成工作簿.xlsx", sheets=blueprint.sheets(sheets))


def exercise(x, tables, model, examples=False):
    project = x.new_project("跨场景核实")["id"]
    raw = fixture(tables)
    if examples:
        # Two reference tables cover both field definitions, the other scenes need independent answers.
        for r in raw["sheets"][3]["rows"][WIDTH * 4 + 1 :]:
            del r[2:]
    mapping_store.save(x, project, raw, 0, "合成演练")

    def action(op, **kwargs):
        return meetings.handle(x, dict(project=project, op=op, actor="合成岗位", **kwargs))

    start = perf_counter()
    with patch.object(local_model, "_request", wraps=local_model._request) as spy:
        data = action("briefSurvey", model=model)
        if model:
            calls = [v.args[2]["messages"] for v in spy.call_args_list if v.args[1] == "/api/chat"]
            assert len(calls) == 1 and not any(
                s in str(calls) for s in ["合成", "BAL_", "LOAN", "OUT_", "COL_", "岗位", "DECIMAL"]
            )
            print("本机模型建议", data["lead"]["flag"], data["lead"]["mode"])
    scan = perf_counter()
    n = tables * WIDTH * 2
    assert data["stats"]["scenes"] == 2 * tables and data["stats"]["shared"] == WIDTH
    assert data["stats"]["joint"] == n and data["stats"]["contrasts"] == WIDTH
    ids = [s["id"] for s in data["scenes"]]
    with action("briefSurveySheet", stamp=data["stamp"]).stream as file:
        sheets = mapping_excel.read_workbook("internal.xlsx", base64.b64encode(file.read()).decode())[
            "sheets"
        ]
    rows = [r for s in sheets if s["name"].startswith("逐字段核对") for r in s["rows"][1:]]
    assert len(rows) == n
    assert len({tuple(r[1:3]) for r in rows}) == n
    if examples:
        expected = (tables - 2) * WIDTH * 2
        consult = data["stats"]["consult"]
        assert consult["pending"] == consult["blank"] == expected
        assert consult["states"]["同定义多种取法"] == expected
        missing = [row for row in rows if row[25] == "同定义多种取法"]
        assert len(missing) == expected and all(r[26] == "2" and "条件" in r[28] for r in missing)
        assert len([r for r in rows if r[25].startswith("R")]) == 4 * WIDTH
        print(f"参照位置 {4 * WIDTH} · 多配置待追问 {len(missing):,} · 逐行检查全部提示")
    export = perf_counter()
    selected = ids[:30]
    args = dict(scenes=selected, stamp=data["stamp"], day="2026-11-30", owner="合成业务")
    plan = action("briefPlan", **args)
    out = action("briefPlanSave", token=plan["token"], confirmed=True, **args)
    assert len(out["items"]) == len(selected)
    assert out["total"] == (WIDTH + 6) * len(selected)
    assert action("briefSurvey")["stats"]["available"] == len(ids) - len(selected)
    assert mapping_store.load(x, project)["book"] == raw
    print(
        f"{len(ids)} 场 · {n:,} 个位置 · {WIDTH} 组，盘点 {scan - start:.2f}s，Excel 往返 {export - scan:.2f}s，为 {len(selected)} 场预检、建档及重查 {perf_counter() - export:.2f}s"
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tables", type=int, default=100)
    parser.add_argument("--model", action="store_true")
    parser.add_argument("--examples", action="store_true")
    args = parser.parse_args()
    if args.examples and args.tables < 3:
        parser.error("取数参照演练至少三张表")
    if not 1 <= args.tables <= 240:
        parser.error("请提供 1 至 240 的表数")
    p = runtime.start() if args.model else None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            x = workbench.Workbench(Path(tmp))
            try:
                exercise(x, args.tables, args.model, args.examples)
            finally:
                x.workers.shutdown()
    finally:
        if p:
            p.terminate()
            p.wait(timeout=12)


if __name__ == "__main__":
    main()
