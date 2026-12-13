"""Three isolated reconciliations, one frozen baseline. Reordered keys and exact monetary values."""

import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import batches, materials, workbench  # noqa: E402


def source(service, project, count, stage):
    with tempfile.TemporaryFile() as f:
        f.write(b"id,org,amt,state,days\n")
        for n in range(count):
            i = count - n if stage == 2 else n + 1
            status = "01" if not i % 5 else "00"
            days = str(i % 23 + 1) if status == "01" else ""
            if not i % 10:
                if stage == 1:
                    days = ""
                elif stage == 2 and not i % 100:
                    status = "" if not i % 200 else "00"
                    days = ""
                elif stage == 3:
                    days = "9"
            amount = str(9007199254740993 + i) + ".01"
            f.write(f"{i:010},{i % 80:04},{amount},{status},{days}\n".encode())
        size = f.tell()
        f.seek(0)
        doc = materials.store(service, project, f"v{stage}.csv", size, f)
        return {"id": doc["id"]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=100000)
    n = parser.parse_args().rows
    if not 200 <= n <= 1_000_000 or n % 200:
        parser.error("请指定 200 到 1000000 之间 200 的整数倍")
    os.environ["RESOFT_OLLAMA_PORT"] = "0"
    with tempfile.TemporaryDirectory() as root:
        service = workbench.Workbench(root)
        try:
            project = service.new_project("压测条件覆盖")["id"]
            request = dict(right=source(service, project, n, 0))

            def pair(x):
                return dict(left=x, right=x)

            cfg = dict(
                **request,
                name="对照历史报送",
                date="2026-11-30",
                mode="detail",
                scheme="历史报送",
                keys=[pair("id")],
                groups=[pair("org")],
                value=pair("amt"),
                units=pair("元"),
                rules=[dict(id="D", field="days", check="required_if", arg="state=01", message="逾期天数")],
            )
            parent = None
            for stage in (1, 2, 3):
                left = source(service, project, n, stage)
                body = dict(parent=parent, left=left) if parent else dict(config=cfg | {"left": left})
                start = time.monotonic()
                parent = batches.handle(service, dict(project=project, op="submit", actor="核对员", **body))[
                    "id"
                ]
                while (run := batches.detail(service, project, parent))["state"] in batches.RUNNING:
                    time.sleep(0.1)
                elapsed = time.monotonic() - start
                assert run["state"] == "ready", run["step"]
                s = run["summary"]
                r = s["conditions"][0]
                assert s["total"] == n and s["diff"] == (n // 10 if stage == 1 else 0)
                assert r["holds"] == (n // 100 if stage == 2 else 0)
                assert r["unknown"] == (n // 200 if stage == 2 else 0)
                if stage == 2:
                    assert s["changes"] == {"条件待核": n // 100, "未再检出": n // 10 - n // 100}, s[
                        "changes"
                    ]
                    page = batches.handle(
                        service,
                        dict(
                            project=project,
                            op="records",
                            view="conditions",
                            kind="holds",
                            rule="D",
                            id=parent,
                            size=1,
                            page=n // 100,
                        ),
                    )
                    assert page["items"][0]["key"] == [f"{n:010}"] and page["items"][0]["line"] == 2
                print(
                    stage,
                    n,
                    "diff",
                    s["diff"],
                    "held",
                    r["holds"],
                    "unknown",
                    r["unknown"],
                    "seconds",
                    round(elapsed, 2),
                    "MiB",
                    round(batches.result(service, project, parent).stat().st_size / 1048576, 2),
                    flush=True,
                )
        finally:
            service.workers.shutdown()


if __name__ == "__main__":
    main()
