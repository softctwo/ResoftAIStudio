"""Cross all supported operators and verify that comparing B to A inverts A to B."""

import itertools
from pathlib import Path
import sys
import tempfile
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import quality_plan, quality_core, rule_examples, rule_effects  # noqa:E402


def main():
    rows = [
        dict(
            id="R" + str(i),
            field="检查列",
            check=k,
            arg="" if arg == "留空" else arg,
            message=label,
            skipBlank=k
            not in (
                "blank",
                "blank_when",
                "required",
                "required_if",
                "required_when",
                "unique",
                "unique_with",
            ),
        )
        for i, (k, label, arg, _) in enumerate(quality_plan.TYPES)
    ]
    headers = ["检查列", *sorted({f for r in rows for f in rule_examples.dependencies(r)})]
    # Each row is a distinct revision, including mutually exclusive versions.
    rules = [quality_core.normalize([row], headers)[0] for row in rows]
    start = perf_counter()
    results = {}
    for a, b in itertools.product(rules, repeat=2):
        with tempfile.TemporaryDirectory() as directory:
            results[a["check"], b["check"]] = rule_effects.compare(Path(directory), a, b)
    for (a, b), v in results.items():
        reverse = results[b, a]
        assert (v["fewer"], v["more"], v["scope"], v["tested"]) == (
            reverse["more"],
            reverse["fewer"],
            reverse["scope"],
            reverse["tested"],
        ), (a, b)
        if a == b:
            assert not v["samples"], a
        assert sum(v[k] for k in ("fewer", "more", "scope")) <= v["tested"]
    print(
        len(rules),
        "种检查",
        len(results),
        "对",
        sum(x["tested"] for x in results.values()),
        "样例，耗时",
        round(perf_counter() - start, 2),
        "秒",
    )


if __name__ == "__main__":
    main()
