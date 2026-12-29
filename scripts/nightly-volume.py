"""可选夜间体量基准。只跑字典、质量和报文的合成负载，不进入每次拉取请求。

作者：张彦龙
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROFILES = {
    "smoke": (
        dict(name="dictionary", rows=200, limit=30, command=["scripts/bench-dictionary.py", "--fields", "200"]),
        dict(name="quality", rows=20, limit=30, command=["scripts/bench-quality.py", "--rows", "20"]),
        dict(name="wire", rows=20, limit=30, command=["scripts/bench-wire.py", "--rows", "20"]),
    ),
    "nightly": (
        dict(
            name="dictionary",
            rows=100000,
            limit=120,
            command=["scripts/bench-dictionary.py", "--fields", "100000"],
        ),
        dict(name="quality", rows=100000, limit=60, command=["scripts/bench-quality.py", "--rows", "100000"]),
        dict(name="wire", rows=20000, limit=45, command=["scripts/bench-wire.py", "--rows", "20000"]),
    ),
}


def combined_output(stdout, stderr):
    parts = [part for part in (stdout, stderr) if part]
    return "\n".join(parts)[-2000:]


def run_one(item, timeout):
    start = time.monotonic()
    try:
        proc = subprocess.run(
            [sys.executable, *item["command"]],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        elapsed = round(time.monotonic() - start, 2)
        stdout = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return dict(
            name=item["name"],
            rows=item["rows"],
            seconds=elapsed,
            limitSeconds=item["limit"],
            ok=False,
            exitCode=None,
            timedOut=True,
            output=combined_output(stdout, stderr),
        )
    elapsed = round(time.monotonic() - start, 2)
    ok = proc.returncode == 0 and elapsed <= item["limit"]
    return dict(
        name=item["name"],
        rows=item["rows"],
        seconds=elapsed,
        limitSeconds=item["limit"],
        ok=ok,
        exitCode=proc.returncode,
        timedOut=False,
        output=combined_output(proc.stdout, proc.stderr),
    )


def run_profile(profile):
    if profile not in PROFILES:
        raise ValueError("未知基准配置")
    results = [run_one(item, item["limit"] + 30) for item in PROFILES[profile]]
    return dict(profile=profile, benches=results, passed=all(item["ok"] for item in results))


def main():
    parser = argparse.ArgumentParser(description="运行字典、质量和报文的合成体量基准，并按阈值判定。")
    parser.add_argument("--profile", choices=sorted(PROFILES), default="nightly")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    try:
        report = run_profile(args.profile)
    except ValueError as exc:
        print("夜间体量基准失败", str(exc), file=sys.stderr)
        return 1
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.report:
        args.report.write_text(text + "\n", encoding="utf-8")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
