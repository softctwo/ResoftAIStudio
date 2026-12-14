"""Compare real ETL + QA evidence with a separate integer-cent reference for 2 revisions, 3 units and 2 currencies."""

import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path
from random import Random

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import (
    compose_practice as p,
    mapping_store,
    test_quality_sweep as sweep,
    test_quality_trace as trace,
)  # noqa: E402


def pretty(n, d):
    return f"{Decimal(n) / d:f}" if d > 1 else str(n)


def verify(seed, customers):
    rng = Random(seed)
    full, after = {}, {}
    # One unit in each input corresponds to this many cents. Keep the oracle integral.
    amounts = (1, 100, 1_000_000)
    for j in range(customers):
        customer = f"{j:09d}"
        for curr in ["CNY", "USD"]:
            key = ("029", customer, p.DAY, curr)
            before = {}
            # Use identical loan numbers in two currencies and varying input order in both editions.
            for k in range(rng.randint(6, 10)):
                i = k % 3
                identity = f"LN-{customer}-{k}"
                value = rng.randint(5 * 100, 30 * 100)
                before[identity] = (i, value, pretty(value, amounts[i]))
            full[key] = before
            new = before.copy()
            after[key] = new
            if j % 10 == 0:
                continue
            for name, (i, cents, raw) in before.items():
                event = rng.randrange(9)
                if event == 0:
                    del new[name]
                if event == 1:
                    moved = (i + 1) % 3
                    new[name] = (moved, cents, pretty(cents, amounts[moved]))
                if event == 2:
                    new[name] = (i, cents, "0" + raw)
                if event == 3:
                    v = cents + rng.choice([10, 20, 100, -70])
                    new[name] = (i, v, pretty(v, amounts[i]))
                if event == 4:
                    new["O" + name] = new.pop(name)
            if not new:
                new.update(before)

    def encode(pools):
        by_src = [[], [], [], [], []]
        for k, loans in pools.items():
            by_src[0].append([*k, "零售"])
            if k[-1] == "CNY":
                by_src[1].append([*k[:2], "个人", p.DAY])
            for loan, (i, _, raw) in loans.items():
                by_src[i + 2].append([*k, loan, raw])
        for d in by_src:
            rng.shuffle(d)
        return [p.csv_bytes([h, *d]) for h, d in zip(p.COLUMNS, by_src, strict=True)]

    testcase = sweep.Sweep()
    testcase.setUp()

    def start(pools, parent=""):
        doc = trace.compose(testcase.service, testcase.project, inputs=encode(pools))
        return testcase.start(dict(id=doc["id"]), None if parent else sweep.scope(), parent=parent)

    try:
        mapping_store.save(testcase.service, testcase.project, p.workbook(), 0, "合成样本独立复核")
        first = start(full)
        second = start(after, first["id"])
        assert first["issues"] == second["issues"] == 0
        audit = second["summary"]["sweep"]
        assert audit["checked"] == customers * 2 * 2
        observed = {}
        for page in range(1, (audit["rows"] + 24) // 25 + 1):
            result = testcase.call("sweepRows", id=second["id"], page=page)
            for row in result["items"]:
                addr = tuple(row["key"]), row["field"]
                assert addr not in observed
                observed[addr] = row
        assert len(observed) == audit["changes"]
        all_types = Counter()
        changed = set()
        for key, loans in full.items():
            for field in ("principal", "loan_count"):
                monetary = field == "principal"
                new = after[key]

                def get(obj):
                    if not obj:
                        return 0
                    return obj[1] if monetary else 1

                both = loans.keys() & new.keys()
                scope = loans.keys() | new.keys()
                diff = {item: get(new.get(item)) - get(loans.get(item)) for item in scope}

                def classify(i):
                    if i not in both:
                        return "仅上轮" if i in loans else "仅本轮"
                    if loans[i][0] != new[i][0]:
                        return "同键换源"
                    if diff[i]:
                        return "贡献变化"
                    if monetary and loans[i][2] != new[i][2]:
                        return "原文变化"
                    return "未变"

                types = Counter(map(classify, scope))
                all_types.update(types)
                n = len(scope) - types["未变"]
                assert (n != 0) == ((key, field) in observed)
                if not n:
                    continue
                r = observed.pop((key, field))
                changed.add(key)
                assert Counter(r["counts"]) == types
                assert r["changed"] == n and r["paired"] == len(scope)
                factor = Decimal(100 if monetary else 1)

                def check(label, value):
                    assert Decimal(r[label]) * factor == value, (seed, key, label, r[label], value)

                check("previous", sum(map(get, loans.values())))
                check("current", sum(map(get, new.values())))
                check("net", sum(diff.values()))
                for label, ids in [("offset", scope), ("matchedOffset", both)]:
                    check(label, min(sum(max(diff[i], 0) for i in ids), sum(max(-diff[i], 0) for i in ids)))
                assert "quiet" in r["flags"]
                assert ("same" in r["flags"]) == (sum(diff.values()) == 0)

                def group(v):
                    amounts_by_source = [[], [], []]
                    for loan in v.values():
                        amounts_by_source[loan[0]].append(get(loan))
                    return [(len(items), sum(items)) for items in amounts_by_source]

                assert ("stable" in r["flags"]) == (group(loans) == group(new))
        assert not observed
        assert len(changed) == audit["affected"]
        assert len(all_types) == 6
        print(
            f"种子 {seed}，{customers} 户 × 2 币种 × 2 字段，核对 {audit['checked']} 项，有变化 {audit['changes']} 项。"
        )
        print("逐项核实分类、净额、正负抵消、同键抵消及各路小计", dict(sorted(all_types.items())))
    finally:
        testcase.doCleanups()


if __name__ == "__main__":
    for i in (107, 118, 119, 120):
        verify(i, 150)
