"""Excel import, scope publishing, audit export and re-import on a disposable project."""

from __future__ import annotations

import base64
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import dossiers, mapping_excel, scope_plan as plan, workbench


def bench(service):
    project = service.new_project("范围压力验证")["id"]
    values = dict(actor="实施组", project=project, confirmed=True, date="2026-11-30", version=0)

    def run(op, **kw):
        return dossiers.handle(service, values | dict(op="scope" + op) | kw, None)

    def preview(data):
        return run("Preview", source=dict(name="范围.xlsx", encoded=base64.b64encode(data).decode()))

    rows = [
        dict(
            code=f"R{i // 20:03d}",
            title=f"报送项目{i // 20:03d}",
            unit=f"{i % 20:05d}",
            owner=f"实施组{i % 8 + 1}",
            due="2026-12-09",
            regime="演练制度",
            stages=list(plan.STAGES),
            note="",
        )
        for i in range(plan.LIMIT)
    ]
    data = mapping_excel.write_workbook([plan.sheet(rows)])
    t = time.monotonic()
    incoming = preview(data)
    u = time.monotonic()
    assert len(incoming["rows"]) == plan.LIMIT and incoming["rows"][0]["unit"] == "00000"
    saved = run("Publish", rows=incoming["rows"], stamp=incoming["digest"], note="范围导入压力演练")
    values["version"] = saved["version"]
    v = time.monotonic()
    board = run("Board")
    w = time.monotonic()
    assert board["summary"]["tasks"] == plan.LIMIT * len(plan.STAGES) and board["summary"]["done"] == 0
    with run("Excel", digest=board["digest"]).stream as f:
        snapshot = f.read()
    x = time.monotonic()
    assert not preview(snapshot)["changes"]
    y = time.monotonic()
    next_period = run("Preview", version=0, copy=values["date"], date="2026-12-31")
    assert next_period["summary"] == {"新增": plan.LIMIT} and next_period["rows"][0]["due"] == "2027-01-09"
    print(
        f"{plan.LIMIT} reports, {board['summary']['tasks']} cells, {len(snapshot)} bytes, no unexpected changes"
    )
    print(
        "import %.2fs publish %.2fs read %.2fs export %.2fs re-import %.2fs copy %.2fs"
        % (u - t, v - u, w - v, x - w, y - x, time.monotonic() - y)
    )


if __name__ == "__main__":
    os.environ["RESOFT_OLLAMA_PORT"] = "0"
    with tempfile.TemporaryDirectory() as tmp:
        s = workbench.Workbench(tmp)
        try:
            bench(s)
        finally:
            s.workers.shutdown()
