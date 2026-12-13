"""Two exact quality audits on streamed synthetic rows. Expected events come from row positions."""

import argparse
from collections import Counter
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import quality_core, rule_parse  # noqa: E402

COLUMNS = ["ID", "BAL", "LIM", "NUM_DAYS", "MAX_AGE", "RESERVE", "MINIMUM", "DUE", "PAID"]
NAMES = [
    "合同号",
    "贷款余额",
    "授信额度",
    "实际天数",
    "限制天数",
    "计提金额",
    "最低金额",
    "应收利息",
    "已收利息",
]
DOC = [
    "贷款余额不得超过授信额度。",
    "实际天数小于限制天数。",
    "计提金额不低于最低金额。",
    "应收利息高于已收利息。",
]


def plan():
    fields = [
        dict(field=k, name=label, type="CHAR(9)" if i == 0 else "INT" if i in (3, 4) else "DECIMAL(38,2)")
        for i, (k, label) in enumerate(zip(COLUMNS, NAMES, strict=True))
    ]
    tokenize = rule_parse.tokenise(fields)
    rules = []
    for i, text in enumerate(DOC, 1):
        hints = rule_parse.infer(dict(id=f"P00{i}", text=text), fields, tokenize)
        assert len(hints["rules"]) == 1, hints
        rules.append(hints["rules"][0] | dict(id=str(i)))
    return quality_core.prepare(dict(name="四类数值界限", keys=["ID"], rules=rules), COLUMNS)


def records(size, rerun, expected):
    for pos in range(size):
        sample = pos % 1000
        base = pos + 2
        code = "9" * 29 + f"{pos:07d}"
        a, b = code + ".98", code + ".99"
        days, limit = "29", "30"
        reserve, floor = "40.00", "40"
        due, paid = "50", "49.99"
        # Expected findings are chosen explicitly, without calling the bound implementation.
        if sample == 0:
            if rerun:
                a = ""
            else:
                a, b = b, a
                expected.add(("1", base))
        elif sample == 1:
            if not rerun:
                days = limit
                expected.add(("2", base))
        elif sample == 2:
            reserve = "39.99" if not rerun else "40.00"
            if not rerun:
                expected.add(("3", base))
        elif sample == 3:
            due = paid
            expected.add(("4", base))
        elif sample == 4:
            b = ""
            expected.add(("1", base))
        elif sample == 5:
            if rerun:
                limit = "NaN"
                expected.add(("2", base))
        elif sample == 6:
            a = b
        yield base, [f"L{pos:08d}", a, b, days, limit, reserve, floor, due, paid]


def run(n):
    setup = plan()
    previous = prior = None
    with TemporaryDirectory(prefix="loan-order-") as root:
        for round_id in (1, 2):
            path = Path(root) / f"R{round_id}.db"
            expected = set()
            start = perf_counter()
            stats = quality_core.execute(
                path, COLUMNS, records(n, round_id == 2, expected), setup, lambda *_: None, previous, prior
            )
            duration = perf_counter() - start
            with closing(sqlite3.connect(path)) as db:
                actual = set(db.execute("SELECT rule,line FROM hits WHERE line IS NOT NULL"))
                assert expected == actual and len(actual) == stats["issues"], (len(expected), len(actual))
                if round_id == 2:
                    status = {"本轮跳过": 1, "本轮未检出": 2, "持续": 2, "新增": 1}
                    assert Counter(stats["changes"]) == {k: v * (n // 1000) for k, v in status.items()}, (
                        stats["changes"]
                    )
                    assert not stats["coverage"]["covered"] and stats["coverage"]["skipped"] == n // 1000
                print(
                    f"R{round_id} · {n:,} 行 · 实查 {stats['evaluated']:,} · 异常 {len(actual):,} · {duration:.2f}s",
                    stats["changes"],
                    flush=True,
                )
            previous, prior = path, stats


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--rows", type=int, default=10000)
    value = cli.parse_args().rows
    if not 1000 <= value <= 1000000 or value % 1000:
        cli.error("行数须为 1,000 至 1,000,000 的整千数")
    run(value)
