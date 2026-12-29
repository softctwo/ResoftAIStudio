"""Verify a full-width customer-defined control workbook at the 512-column interview limit."""

from __future__ import annotations
import argparse
import base64
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import workbench, meetings, mapping_excel, volume_limits


def bench(service, n, probes=False, all_pages=False, supplement=False):
    size = 14 if supplement else 20
    start = time.monotonic()
    project = service.new_project("合成大表验收")["id"]

    def call(op, **args):
        return meetings.handle(service, dict(project=project, actor="验算人员", op=op) | args)

    src = call("sample")
    src.update(
        title="大表访谈",
        text="\n".join(
            [
                "记录粒度：主表业务键唯一，一笔业务一行。",
                "统计范围：所有业务。",
                "取数时点：报告日日终。",
                "缺失与例外：关键缺失需要核实。",
                "核验方法：由业务逐项给值，准备二十笔。",
                *[f"OUT_{i:03d} 取自 ODS_INPUT.IN_{i:03d}，原样报送。" for i in range(n)],
            ]
        ),
    )
    src["table"].update(
        table="RPT_CONTROLS",
        label="大表验算",
        sceneName="全量验算",
        fields=[
            [f"OUT_{i:03d}", f"目标项{i:03d}", "VARCHAR(32)", "Y" if not i else "N", "Y"] for i in range(n)
        ],
    )
    src["source"].update(
        table="ODS_INPUT",
        columns=[
            [f"IN_{i:03d}", f"来源项{i:03d}", "VARCHAR(32)", "N", "Y" if not i else "N"] for i in range(n)
        ],
    )
    response = call("analyze", input=src)
    a, p = response["analysis"], response["plan"]
    p["allRows"] = True
    for f in p["picks"]:
        assert f["action"] == "采用", f["id"]
        f.update(ack=True, note="本次合成联调测试")
    data = dict(input=a["source"], plan=p, series=response["series"], revision=0, stamp=a["stamp"])
    at = time.monotonic()
    with call("trialTemplate", **data).stream as f:
        blank = mapping_excel.read_workbook("表.xlsx", base64.b64encode(f.read()).decode())["sheets"]
    before = time.monotonic()
    meta, cases, source, expected = [s["rows"] for s in blank]
    meta[1][1], meta[2][1], meta[3][1] = "2026-11-30", "合成练习", "业务确认合成用例"
    for j in range(size):
        cases[j + 1][1:4] = ["纳入", "正常", f"独立记录号 {j + 1}"]
        for i in range(n):
            for matrix in [source, expected]:
                row = matrix[i + 2]
                row.extend([""] * max(0, 24 - len(row)))
                row[j + 4] = f"{j:02d}-{i:04d}"
    encoded = base64.b64encode(mapping_excel.write_workbook(blank)).decode()
    data.update(file=dict(name="样例.xlsx", encoded=encoded), mode="upload")
    first = time.monotonic()
    check = call("trialInspect", **data)
    checked = time.monotonic()
    result = call("trialRun", **data, confirmed=True, token=check["token"])["trial"]
    finished = time.monotonic()
    stats = result["header"]["stats"]
    assert stats["checked"] == size * n and not stats["changed"] and stats["status"] == "通过"
    with call("trialReport", trialId=result["header"]["id"]).stream as f:
        workbook = f.read()
    end = time.monotonic()
    print(f"{n} fields; {stats['checked']} checked cells, no differences; evidence {len(workbook)} bytes")
    print(
        "analysis %.2fs template %.2fs fill %.2fs inspect %.2fs run %.2fs report %.2fs"
        % (at - start, before - at, first - before, checked - first, finished - checked, end - finished)
    )

    if not (probes or all_pages or supplement):
        return
    data.pop("file")
    data.pop("mode")
    data.update(trialId=result["header"]["id"], revision=result["header"]["revision"])
    first_page = call("trialProbe", **data)
    timestamp = time.monotonic()
    count = first_page["pages"]
    assert first_page["total"] == 2 * n - 1
    picked = range(1, count + 1) if all_pages else sorted({1, count})
    seen = set()
    for page in picked:
        review = first_page if page == 1 else call("trialProbe", **data, page=page)
        for v in review["items"]:
            assert v["number"] not in seen
            seen.add(v["number"])
            assert v["state"] == ("样例检出" if v["number"] <= n else "未检出")
            assert len(v["ids"]) == (size if v["number"] <= n else 0)
    if all_pages:
        assert len(seen) == 2 * n - 1
    field = call("trialProbe", **data, target=f"OUT_{n - 1:03d}")
    assert field["counts"] == dict(hit=1, gap=1, block=0)
    assert not list(service.root.glob(".trial-*"))
    print(
        f"复现基准和首批改动 {timestamp - end:.2f}s，已核对 {len(seen)} / {2 * n - 1} 项，选中末列并重跑，共 {time.monotonic() - end:.2f}s"
    )

    if supplement:
        verify_additions(call, n, size, data, review, result)


def verify_additions(call, n, size, data, review, before):
    gaps = [v for v in review["items"] if v["state"] == "未检出"][-6:]
    selected = [v["number"] for v in gaps]
    assert selected
    args = data | dict(page=review["page"], probeToken=review["token"], numbers=selected)
    at = time.monotonic()
    plan = call("trialSupplement", **args)
    assert len(plan["rows"]) == len(gaps)
    prepared = time.monotonic()
    with call("trialSupplementFile", **args, token=plan["token"]).stream as f:
        raw = f.read()
    saved = time.monotonic()
    book = mapping_excel.read_workbook("补测.xlsx", base64.b64encode(raw).decode())["sheets"]
    meta, cases, source, expected = [s["rows"] for s in book]
    assert not meta[2][1] and not meta[3][1]
    meta[2][1], meta[3][1] = "合成练习", "人工独立核实全表必填约束"
    for index, g in enumerate(gaps, size):
        col = index + 4
        assert not cases[index + 1][1]
        missing = [r[0] for r in source[2:] if r[col] == "【空】"]
        assert len(missing) == 1
        target = missing[0].replace("IN_", "OUT_")
        assert target == g["target"], (target, g["target"])
        assert all(not any(r[col:]) for r in expected[2:])
        cases[index + 1][1:] = ["拦截", "空值", "约定所有值必填，逐列核实缺失", target, "必填字段为空"]
    file = dict(name="业务确认.xlsx", encoded=base64.b64encode(mapping_excel.write_workbook(book)).decode())
    upload = data | dict(file=file, mode="upload")
    confirmed = call("trialInspect", **upload)
    second = call("trialRun", **upload, token=confirmed["token"], confirmed=True)["trial"]
    assert second["header"]["state"] == "通过"
    assert second["comparison"]["preserved"] == size
    assert second["result"]["items"][:size] == before["result"]["items"]
    args = data | dict(trialId=second["header"]["id"], revision=second["header"]["revision"])
    again = call("trialProbe", **args, page=review["page"])
    observed = [v for v in again["items"] if v["number"] in selected]
    assert len(observed) == len(selected)
    for i, v in enumerate(observed, size + 1):
        assert v["ids"] == [f"A{i:02d}"] and v["state"] == "样例检出"
    print(
        f"{n} 目标字段 · 保留 {size} 笔 · 追加 {len(gaps)} 笔 · {prepared - at:.2f}s 生成 · {saved - prepared:.2f}s 复算和导出 · {time.monotonic() - saved:.2f}s 独立回填、执行及再次验证"
    )


if __name__ == "__main__":
    options = argparse.ArgumentParser()
    options.add_argument("--fields", type=int, default=512)
    options.add_argument("--probe", action="store_true", help="验证模拟错取与漏检的首页、末页和末列")
    options.add_argument("--probe-all", action="store_true", help="验证每一页的每一种模拟改动")
    options.add_argument(
        "--supplement", action="store_true", help="核实缺值补测、保留原输入预期和新样例检出结果"
    )
    args = options.parse_args()
    limit = volume_limits.scene_fields()
    if not 2 <= args.fields <= limit:
        options.error(f"Use 2–{limit} target fields")
    os.environ["RESOFT_OLLAMA_PORT"] = "0"
    with tempfile.TemporaryDirectory() as tmp:
        s = workbench.Workbench(tmp)
        try:
            bench(s, args.fields, args.probe, args.probe_all, args.supplement)
        finally:
            s.workers.shutdown()
