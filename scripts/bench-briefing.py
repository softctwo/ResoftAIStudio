"""Synthetic interview before any transcript exists. Save and convert a full-width return."""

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


def measure(service, n):
    project = service.new_project("访谈提纲压力验证")["id"]

    def call(op, **opts):
        return meetings.handle(service, dict(project=project, actor="测试顾问", op=op) | opts)

    x = call("sample")
    x.update(title="项目样例提纲", text="")
    x["table"].update(
        table="RPT_BATCH",
        label="合成目标",
        sceneName="日终余额",
        fields=[
            [f"OUT_{i:03d}", f"业务项{i:03d}", "VARCHAR(32)", "Y" if not i else "N", "Y"] for i in range(n)
        ],
    )
    x["source"].update(
        table="ODS_BATCH",
        columns=[
            [f"IN_{i:03d}", f"业务项{i:03d}", "VARCHAR(32)", "N", "Y" if not i else "N"] for i in range(n)
        ],
    )
    start = time.monotonic()
    initial = call("briefCompose", input=x)
    overview = time.monotonic()
    saved = call("briefSave", input=x, tag=initial["packet"]["tag"])
    assert len(saved["packet"]["cards"]) == n + 6

    def ref(record):
        return {k: record["record"][k] for k in ("id", "digest")}

    with call("briefForm", **ref(saved)).stream as f:
        form = f.read()
    written = time.monotonic()

    def upload(raw):
        return dict(name="答复.xlsx", encoded=base64.b64encode(raw).decode())

    parts = mapping_excel.read_workbook(**upload(form))["sheets"]
    statements = [
        "每日按主键唯一",
        "当日全部业务",
        "日终当日",
        "缺失时补证",
        "独立逐格验收",
        "上游已筛选，全量取数",
    ]
    statements.extend(f"取自 ODS_BATCH.IN_{i:03d}，原样报送。" for i in range(n))
    for row, value in zip(parts[1]["rows"][1:], statements, strict=True):
        row[4:9] = ["已答复", value, "业务甲", x["day"], "确认单-01"]
    file = upload(mapping_excel.write_workbook(parts))
    filled = time.monotonic()
    preview = call("briefCheck", **ref(saved), file=file)
    updated = call(
        "briefMerge",
        **ref(saved),
        file=file,
        token=preview["token"],
        confirmed=True,
        selection=[v["key"] for v in preview["items"]],
    )
    merged = time.monotonic()
    plan = call("briefPreview", **ref(updated))
    assert plan["counts"]["candidates"] == n, plan["counts"]
    launched = call("briefLaunch", **ref(updated), confirmed=True, token=plan["token"])
    draft = call("detail", id=launched["record"]["meeting"])
    assert draft["record"]["state"] == "草稿"
    assert all(not v["ack"] and v["field"] == f"IN_{i:03d}" for i, v in enumerate(draft["plan"]["picks"]))
    end = time.monotonic()
    print(f"{n} targets, {n + 6} replies, {len(form)} byte blank form, {n} candidates, no field approved.")
    print(
        "compose %.2fs, save and template %.2fs, edit %.2fs, review and merge %.2fs, preview and draft %.2fs, total %.2fs"
        % (overview - start, written - overview, filled - written, merged - filled, end - merged, end - start)
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--fields", type=int, default=512)
    args = cli.parse_args()
    limit = volume_limits.scene_fields()
    if not 2 <= args.fields <= limit:
        cli.error(f"Use 2–{limit} target fields")
    os.environ["RESOFT_OLLAMA_PORT"] = "0"
    with tempfile.TemporaryDirectory() as tmp:
        service = workbench.Workbench(tmp)
        try:
            measure(service, args.fields)
        finally:
            service.workers.shutdown()
