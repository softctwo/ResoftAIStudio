"""Compare original clause suggestions to the proposed checks using the real rule engine.

The parser is a reference, not a source of authority. A difference does not
mean the draft is wrong. Proofs record the paired inputs and outcomes so a
reviewer can verify what changed without relying on an LLM or a customer file.
"""

from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

from . import quality_core, rule_examples as examples

FEWER = "减少命中"
MORE = "增加命中"
SCOPE = "适用变化"
LABELS = (FEWER, MORE, SCOPE)
SIGNATURE = ("field", "check", "arg", "level", "skipBlank")


def signature(rule):
    return tuple(rule[k] for k in SIGNATURE)


def pairs(proposed, current):
    # Keep an unchanged check linked even when the author replaced or reordered IDs.
    a, b = list(proposed), list(current)
    for r in list(a):
        match = next((v for v in b if signature(v) == signature(r)), None)
        if match:
            a.remove(r)
            b.remove(match)
    for key in (lambda r: r["id"], lambda r: (r["field"], r["check"]), lambda r: r["field"]):
        for r in list(a):
            same = [t for t in b if key(t) == key(r)]
            if len(same) == 1 and sum(key(x) == key(r) for x in a) == 1:
                a.remove(r)
                b.remove(same[0])
                yield r, same[0]
    for r in a:
        yield r, None
    for r in b:
        yield None, r


def group(rule):
    rows = examples.fixtures(rule)
    if rule["check"] == "enum":
        rows.extend(dict(name="逐码核实", values={rule["field"]: v}) for v in rule["arg"].split("|"))
    return rows


def inputs(a, b, grouped):
    first, second = group(a), group(b)
    seed = first[0]["values"] | second[0]["values"]
    batches = []
    known = set()
    for tag, fixtures in (("初选", first), ("拟定", second)):
        rows = []
        for item in fixtures:
            vals = seed | item["values"]
            values = tuple(vals.values())
            if not grouped and values in known:
                continue
            known.add(values)
            rows.append(dict(name=tag + " · " + item["name"], values=vals, want="", custom=True))
        if rows:
            batches.append(rows)
    if not grouped:
        rows = [v for batch in batches for v in batch]
        # Force blank coverage when changing a skip policy or a required rule.
        # Try both triggering baselines, keeping a common order of columns.
        # Reversing a pair must exchange fewer/more without changing the sample set.
        for baseline in (seed, seed | first[0]["values"]):
            for name in dict.fromkeys([a["field"], b["field"]]):
                for v in ("", " "):
                    vals = baseline | {name: v}
                    if tuple(vals.values()) not in known:
                        rows.append(dict(name=name + " · 空值核实", values=vals, want="", custom=True))
                        known.add(tuple(vals.values()))
        batches = [rows]
    return batches


def outcome(item):
    if item["actual"] == examples.SKIP:
        return item["reason"] or "空值跳过"
    return item["actual"]


def clipped(values):
    return {
        k: v if len(v) <= 300 else f"共 {len(v)} 个字符，显示首尾 · {v[:8]}…{v[-4:]}"
        for k, v in values.items()
    }


def compare(folder, a, b):
    grouped = any(r["check"] in quality_core.UNIQUE for r in (a, b))
    counts = Counter()
    samples = defaultdict(list)
    total = 0
    for seq, rows in enumerate(inputs(a, b, grouped)):
        total += len(rows)
        before, after = (examples.run(folder / f"{seq}-{i}.sqlite", r, rows) for i, r in enumerate((a, b)))
        for ix, (old, new) in enumerate(zip(before, after, strict=True)):
            left, right = outcome(old), outcome(new)
            if left == right:
                continue
            change = FEWER if left == examples.FAIL else MORE if right == examples.FAIL else SCOPE
            counts[change] += 1
            if len(samples[change]) >= 3:
                continue
            vals = old["values"]
            # Show the full small group for uniqueness. A single line cannot
            # demonstrate a duplicate and must not be reused in isolation.
            peers = (
                [clipped(t["values"]) for n, t in enumerate(rows) if n != ix]
                if grouped and len(rows) <= 6
                else []
            )
            reusable = not grouped and all(
                len(v) <= 300 and (not v or v.isprintable()) for v in vals.values()
            )
            samples[change].append(
                dict(
                    label=old["name"],
                    kind=change,
                    before=left,
                    after=right,
                    values=clipped(vals),
                    others=peers,
                    reusable=reusable,
                )
            )
    return dict(
        tested=total,
        fewer=counts[FEWER],
        more=counts[MORE],
        scope=counts[SCOPE],
        grouped=grouped,
        samples=[x for kind in LABELS for x in samples[kind]],
    )


def summarize(rule):
    return {k: rule[k] for k in ("id", *SIGNATURE)} if rule else None


def audit(a, d):
    entries = []
    with TemporaryDirectory(prefix="rp-effects-") as tmp:
        for c, action in zip(a["items"], d["items"], strict=True):
            final = action["rules"] if action["mode"] == "执行" else []
            for old, new in pairs(c["hints"]["rules"], final):
                entry = dict(
                    ref=c["id"],
                    mode=action["mode"],
                    candidate=summarize(old),
                    proposed=summarize(new),
                    status="已修改" if old and new else "移出自动检查" if old else "新增自动检查",
                )
                if old and new:
                    dest = Path(tmp) / str(len(entries))
                    dest.mkdir()
                    entry["result"] = compare(dest, old, new)
                entries.append(entry)
    if not entries:
        return None
    return dict(
        items=entries,
        modified=sum("result" in e for e in entries),
        removed=sum(not e["proposed"] for e in entries),
        added=sum(not e["candidate"] for e in entries),
        **{
            k: sum(e.get("result", {}).get(k, 0) for e in entries)
            for k in ("tested", "fewer", "more", "scope")
        },
    )
