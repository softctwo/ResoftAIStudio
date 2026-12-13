"""Three disposable source rounds. Compare all affected keys with one shared review."""

from __future__ import annotations
import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import materials, quality, workbench  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=100000)
    n = parser.parse_args().rows
    if not 10000 <= n <= 1000000:
        parser.error("请输入 10000 到 1000000 行")
    os.environ["RESOFT_OLLAMA_PORT"] = "0"
    with tempfile.TemporaryDirectory() as tmp:
        service = workbench.Workbench(tmp)
        try:
            project = service.new_project("合成治理负载")["id"]

            def call(op, **data):
                return quality.handle(service, dict(op=op, project=project, actor="治理演练", **data))

            plan = dict(
                name="余额核查",
                keys=["id"],
                rules=[dict(id="Q01", field="amt", check="nonnegative", message="检查余额正负号")],
            )
            key = ""
            for i in range(3):
                with tempfile.TemporaryFile() as f:
                    f.write(b"id,org,amt\n")
                    for k in range(n):
                        err = (k % 97 == 0) if i == 0 else (k % 194 == 0 or k % 127 == 0) if i == 1 else False
                        f.write(f"{k:08d},{k % 100:04d},{'-' if err else ''}{k}.11\n".encode())
                    size = f.tell()
                    f.seek(0)
                    item = materials.store(service, project, f"round-{i + 1}.csv", size, f)
                data = dict(plan=plan, parent=key, source=dict(id=item["id"]))
                started = time.monotonic()
                token = call("check", **data)["digest"]
                key = call("submit", **data, digest=token, confirmed=True)["id"]
                while (run := call("detail", id=key))["state"] in ("running", "queued", "stopping"):
                    time.sleep(0.1)
                assert run["state"] == "ready", run["step"]
                proposal = call("govPreview", id=key, dimension="org")
                board = call("govSync", id=key, dimension="org", digest=proposal["digest"], confirmed=True)
                assert len(board["rows"]) == 100
                print(
                    json.dumps(
                        dict(
                            round=i + 1,
                            rows=n,
                            issues=run["issues"],
                            groups=len(board["rows"]),
                            seconds=round(time.monotonic() - started, 3),
                        )
                    ),
                    flush=True,
                )
                if i == 0:
                    call(
                        "govAssign",
                        id=key,
                        versions={t["code"]: t["version"] for t in board["rows"]},
                        owner="合成数据组",
                        due="2027-06-30",
                        confirmed=True,
                    )
                elif i == 1:
                    for t in board["rows"]:
                        call(
                            "govReply",
                            id=key,
                            code=t["code"],
                            version=t["version"],
                            cause="产品问题",
                            analysis="合成负号场景",
                            measure="重新计算并核实符号",
                            reference="DEMO-" + t["unit"],
                            confirmed=True,
                        )
            versions = {t["code"]: t["version"] for t in board["rows"]}
            started = time.monotonic()
            check = call("govAudit", id=key, versions=versions)
            scan = time.monotonic() - started
            expected = sum(i % 97 == 0 or i % 127 == 0 for i in range(n))
            assert check["ready"] == 100 and check["total"] == expected and check["passed"] == expected
            started = time.monotonic()
            signed = call(
                "govSign",
                id=key,
                versions=versions,
                confirmed=True,
                note="合成测试各组原记录及后续新增记录已受检",
                proofs={e["item"]["code"]: e["proof"]["digest"] for e in check["rows"]},
            )
            duration = time.monotonic() - started
            assert signed["updated"] == 100 and call("detail", id=key)["govern"]["pending"] == 0
            print(
                json.dumps(
                    dict(
                        unique=expected,
                        affected=check["total"],
                        signed=signed["updated"],
                        preflightSeconds=round(scan, 3),
                        recheckAndSignSeconds=round(duration, 3),
                    )
                )
            )
        finally:
            service.workers.shutdown()


if __name__ == "__main__":
    main()
