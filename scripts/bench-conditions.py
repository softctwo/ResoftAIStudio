"""Reproducible synthetic stress run for trigger coverage. Includes generation and SQLite alignment."""

import argparse
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import quality_core  # noqa:E402


def records(rows, stage):
    for i in range(rows):
        index = rows - 1 - i if stage % 2 == 0 else i
        active = index % 5 == 0
        status = "01" if active else "00"
        days = "10" if active and (index % 10 or stage != 1) else ""
        if stage in (2, 3) and not index % 100:
            status = "" if not index % 200 else "00"
            days = ""
        yield i + 2, [f"{index:012d}", status, days]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=100000)
    rows = parser.parse_args().rows
    if not 200 <= rows <= 1_000_000 or rows % 200:
        parser.error("请输入 200 至 1000000 之间 200 的整数倍")
    plan = dict(
        keys=["id"],
        rules=[dict(id="DAYS", field="days", check="required_if", arg="status=01", message="逾期需填天数")],
    )
    with TemporaryDirectory() as tmp:
        previous = prior = None
        for stage in range(1, 5):
            path = Path(tmp) / f"{stage}.sqlite"
            start = time.monotonic()
            current = quality_core.execute(
                path, ["id", "status", "days"], records(rows, stage), plan, lambda *_: None, previous, prior
            )
            elapsed = time.monotonic() - start
            s = current["conditions"][0]
            c = current["coverage"]
            print(
                stage,
                "检查",
                current["evaluated"],
                "问题",
                current["issues"],
                "待核",
                s["unknown"],
                "历史未重验",
                s["holds"],
                "复测覆盖",
                c["covered"],
                "耗时",
                round(elapsed, 2),
                flush=True,
            )
            shifted = stage in (2, 3)
            assert current["issues"] == (rows // 10 if stage == 1 else 0)
            assert s["unknown"] == (rows // 200 if shifted else 0)
            assert s["holds"] == (rows // 100 if shifted else 0)
            assert c["covered"] == (stage == 4)
            assert current["evaluated"] == rows // 5 - s["holds"]
            assert current["evaluated"] + current["counts"][0]["skipped"] == rows
            assert c["keyChain"]
            previous, prior = path, current


if __name__ == "__main__":
    main()
