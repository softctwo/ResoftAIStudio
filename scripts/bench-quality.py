"""Two runs of the real single-material rule service over generated, disposable inputs."""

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
    parser.add_argument("--population", action="store_true")
    parser.add_argument("--roster", action="store_true")
    args = parser.parse_args()
    count = args.rows
    joint = args.roster
    bounded = args.population or joint
    if not 10 <= count <= 1_000_000:
        parser.error("请输入 10 到 1000000 行")
    os.environ["RESOFT_OLLAMA_PORT"] = "0"
    with tempfile.TemporaryDirectory() as folder:
        service = workbench.Workbench(folder)
        try:
            project = service.new_project("合成单表负载")["id"]
            plan = dict(
                name="明细校验",
                keys=["id"],
                rules=[
                    dict(id=str(i + 1), field=f, check=k, arg=a, message=k)
                    for i, (f, k, a) in enumerate(
                        [
                            ("id", "required", ""),
                            ("id", "unique", ""),
                            ("ccy", "enum", "CNY|USD"),
                            ("amt", "decimal", "18|2"),
                            ("amt", "sum", "base|fee"),
                        ]
                    )
                ],
            )
            limit = min(80, count)
            if bounded:
                plan["population"] = dict(
                    mode="select",
                    field="day",
                    format="date8",
                    asOf="2026-11-30",
                    groups=[
                        dict(
                            field="branch", codes=[f"{i:03d}" for i in range(limit)], requireAll=count >= 2000
                        )
                    ],
                )

            def chosen(i):
                return not bounded or (i % 100 < limit and (i + 1) % 19 != 0)

            included = sum(chosen(i) for i in range(count))
            if joint:
                # Use source-order arithmetic as independent controls, without the engine's membership logic.
                bins = [[0] * 25 for _ in range(limit)]
                for n in range(count):
                    if chosen(n):
                        bins[n % 100][n // 100 % 25] += 1
                expected_bins = [
                    dict(codes=[f"{i:03d}", f"{j:02d}"], expected=amount)
                    for i, area in enumerate(bins)
                    for j, amount in enumerate(area)
                ]
                plan["population"].update(
                    groups=[],
                    roster=dict(
                        fields=["branch", "product"], basis="合成应报清单 20261130", entries=expected_bins
                    ),
                )
            parent = ""
            for stage in (1, 2):
                with tempfile.TemporaryFile() as f:
                    f.write(
                        b"id,branch,ccy,base,fee,amt,day,product\n"
                        if joint
                        else b"id,branch,ccy,base,fee,amt,day\n"
                        if bounded
                        else b"id,branch,ccy,base,fee,amt\n"
                    )
                    for n in range(count):
                        delta = 1 if stage == 1 and n % 137 == 0 else 0
                        day = (",20261130" if (n + 1) % 19 else ",20261129") if bounded else ""
                        if joint:
                            day += f",{n // 100 % 25:02d}"
                        f.write(f"{n:08d},{n % 100:03d},CNY,{n}.10,0.35,{n + delta}.45{day}\n".encode())
                    size = f.tell()
                    f.seek(0)
                    material = materials.store(service, project, f"synthetic-{stage}.csv", size, f)
                args = dict(
                    project=project, plan=plan, actor="压测", source=dict(id=material["id"]), parent=parent
                )
                start = time.monotonic()
                audit = quality.handle(service, dict(op="check", **args))
                inspected = time.monotonic()
                if bounded:
                    args["populationProof"] = audit["populationProof"]
                    assert (
                        audit["population"]["included"] == included
                        and audit["population"]["outside"] == count - included
                    )
                if joint:
                    groups = audit["population"]["roster"]
                    assert groups["totals"]["ok"] == len(expected_bins)
                    assert [x["rows"] for x in groups["counts"]] == [x["expected"] for x in expected_bins]
                digest = audit["digest"]
                key = quality.handle(service, dict(op="submit", confirmed=True, digest=digest, **args))["id"]
                while (run := quality.handle(service, dict(project=project, op="detail", id=key)))[
                    "state"
                ] in ("queued", "running", "stopping"):
                    time.sleep(0.1)
                assert run["state"] == "ready", run["step"]
                elapsed = time.monotonic() - start
                expected = sum(chosen(i) for i in range(0, count, 137))
                summary = run["summary"]
                assert summary["issues"] == (expected if stage == 1 else 0) and summary[
                    "evaluated"
                ] == included * len(plan["rules"])
                assert summary["rows"] == included
                if bounded:
                    assert summary["population"] == audit["population"]
                assert len(run["tickets"]) == 1
                if stage == 2:
                    assert summary["coverage"]["covered"] and summary["changes"] == {"本轮未检出": expected}
                    assert run["tickets"][0]["status"] == "待复测"
                proof = Path(folder) / project / "quality" / (key + ".sqlite3")
                print(
                    json.dumps(
                        dict(
                            stage=stage,
                            inputRows=count,
                            **({"combinations": len(expected_bins)} if joint else {}),
                            included=included,
                            precheckSeconds=round(inspected - start, 2),
                            runSeconds=round(start + elapsed - inspected, 2),
                            checks=summary["evaluated"],
                            changes=summary["changes"],
                            seconds=round(elapsed, 2),
                            proofMiB=round(proof.stat().st_size / 1024**2, 2),
                        ),
                        ensure_ascii=False,
                    ),
                    flush=True,
                )
                parent = key
        finally:
            service.workers.shutdown()


if __name__ == "__main__":
    main()
