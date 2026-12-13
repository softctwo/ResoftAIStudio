"""Reproducible synthetic stress run for trigger coverage. Includes generation and SQLite alignment."""

import argparse
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import quality_core  # noqa:E402


def records(rows, stage, compound=False):
    for i in range(rows):
        index = rows - 1 - i if stage % 2 == 0 else i
        active = index % 5 == 0
        status = "01" if active else "00"
        days = "10" if active and (index % 10 or stage != 1) else ""
        if stage in (2, 3) and not index % 100:
            status = "" if not index % 200 else "00"
            days = ""
        if compound:
            kind = "B" if index % 5 == 2 else "A"
            wo = "Y" if index % 5 == 1 else "N"
            if stage in (2, 3) and not index % 100:
                wo = "" if index % 200 else "Y"
            code = "02" if index % 5 in (1, 2) else "01" if active else "00"
            yield i + 2, [f"{index:012d}", code, days, kind, wo]
        else:
            yield i + 2, [f"{index:012d}", status, days]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=100000)
    parser.add_argument("--compound", action="store_true")
    args = parser.parse_args()
    rows = args.rows
    if not 200 <= rows <= 1_000_000 or rows % 200:
        parser.error("请输入 200 至 1000000 之间 200 的整数倍")
    plan = dict(
        keys=["id"],
        rules=[dict(id="DAYS", field="days", check="required_if", arg="status=01", message="逾期需填天数")],
    )
    columns = ["id", "status", "days"]
    if args.compound:
        columns += ["kind", "wo"]
        plan["rules"][0].update(check="required_when", arg="status=01|02&kind=A!wo=Y")
    with TemporaryDirectory() as tmp:
        previous = prior = None
        for stage in range(1, 5):
            path = Path(tmp) / f"{stage}.sqlite"
            start = time.monotonic()
            current = quality_core.execute(
                path, columns, records(rows, stage, args.compound), plan, lambda *_: None, previous, prior
            )
            elapsed = time.monotonic() - start
            s = current["conditions"][0]
            c = current["coverage"]
            print(
                stage,
                "检查",
                current["evaluated"],
                "符合例外",
                s["exempt"],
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
            assert s["exempt"] == ((rows // 5 + (rows // 200 if shifted else 0)) if args.compound else 0)
            assert sum(s[k] for k in ("triggered", "unknown", "exempt", "inactive")) == rows
            assert c["keyChain"]
            previous, prior = path, current


if __name__ == "__main__":
    main()
