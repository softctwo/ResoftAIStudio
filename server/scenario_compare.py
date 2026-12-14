"""Pair two frozen forecasts by reference scenario, including omissions and extras."""

from __future__ import annotations

from collections import Counter

from . import agent_scoring as scoring, agent_reference as reference

LABEL = ("不计严格分", "两版一致", "新增命中", "退步", "两版未中")


def brief(p):
    if not p:
        return None
    return {
        k: p.get(k, "") for k in ("refs", "kind", "value", "decision", "why", "risks")
    }


def describe(branches, index):
    if not index:
        return None
    b = branches[index - 1]
    return dict(
        index=index,
        main=b["main"],
        side=b.get("side", []),
        base=b.get("base", index),
        title=b.get("title", ""),
        scope=b.get("scope", ""),
    )


def raw_pair(fields, left, right, i, j):
    a = left[i - 1]["rows"] if i else {}
    b = right[j - 1]["rows"] if j else {}
    rows = []
    for fid in fields:
        x, y = a.get(fid), b.get(fid)
        changed = not x or not y or scoring.signature(x) != scoring.signature(y)
        rows.append(
            dict(
                fid=fid,
                before=brief(x),
                after=brief(y),
                changed=changed,
                state="新增分支"
                if not i
                else "移出分支"
                if not j
                else "取法变化"
                if changed
                else "取法相同",
            )
        )
    return dict(before=describe(left, i), after=describe(right, j), rows=rows)


def changes(fields, before, after):
    """No answer key. A change in scope and a change in correctness are separate facts."""
    left, right = before["branches"], after["branches"]
    seen = set()
    pairs = []
    for j, b in enumerate(right, 1):
        i = b["base"]
        pairs.append(raw_pair(fields, left, right, i if i not in seen else 0, j))
        seen.add(i)
    for i in range(1, len(left) + 1):
        if i not in seen:
            pairs.append(raw_pair(fields, left, right, i, 0))
    return dict(
        scored=False,
        groups=pairs,
        counts=Counter(r["state"] for p in pairs for r in p["rows"]),
    )


def distinct(left, right):
    """A duplicated population may cover a missing route without discovering a new column."""
    all_keys, old, new = set(), set(), set()
    for x, y in zip(left, right, strict=True):
        if not x["score"] or x["ref"]["kind"] != "直取":
            continue
        key = (x["fid"], scoring.physical(x["ref"]))
        all_keys.add(key)
        if x["hit"]:
            old.add(key)
        if y["hit"]:
            new.add(key)
    return Counter(
        distinct=len(all_keys),
        distinctBefore=len(old),
        distinctAfter=len(new),
        distinctGain=len(new - old),
        distinctLoss=len(old - new),
    )


def verdict(x, y):
    if not x["score"]:
        return LABEL[0]
    if y["exact"]:
        return LABEL[1] if x["exact"] else LABEL[2]
    return LABEL[3] if x["exact"] else LABEL[4]


def compare(gold, before, after, columns):
    if len(gold["groups"]) * len(gold["fields"]) > 10000:
        raise ValueError("一次最多对照 1 万个场景字段，请按目标分组")
    available = {tuple(map(reference.ident, rid)) for rid in columns}
    a, left = scoring.evaluate(gold, before, available)
    b, right = scoring.evaluate(gold, after, available)
    if not a["present"]:
        raise ValueError("已存版本还没有可对照的答案，已保留两版差异")
    return paired(gold, before, after, a, b, left, right)


def paired(gold, before, after, a, b, left, right):
    """Same whole-scene assignment as the original benchmark. Never optimize by hits."""
    counts = Counter()
    groups = []
    active = {}
    old, new = before["branches"], after["branches"]
    used_a, used_b = set(), set()
    for g in gold["groups"]:
        rows = []
        groups.append(
            dict(
                index=g["index"], title=g.get("title") or g.get("scene", ""), rows=rows
            )
        )
        active[g["index"]] = groups[-1]
    for x, y in zip(left, right, strict=True):
        if (x["group"], x["fid"], x["ref"]) != (y["group"], y["fid"], y["ref"]):
            raise ValueError("两版对照未按同一场景和字段对齐")
        group = active[x["group"]]
        i, j = x["branch"], y["branch"]
        if not group["rows"]:
            used_a.add(i)
            used_b.add(j)
            current = describe(new, j)
            rematch = bool(i and j and current["base"] != i)
            group.update(
                before=describe(old, i),
                after=current,
                rematch=rematch,
                anchorBefore=x["anchor"],
                anchorAfter=y["anchor"],
            )
            counts["rematched"] += rematch
        original, revised, ref = x["pred"], y["pred"], x["ref"]
        state = verdict(x, y)
        counts[state] += 1
        changed = bool(i) != bool(j) or scoring.signature(
            original
        ) != scoring.signature(revised)
        manual = bool(revised.get("decision"))
        gain = state == LABEL[2]
        lost = state == LABEL[3]
        entered_wrong = bool(
            y["score"]
            and revised.get("kind")
            and not y["exact"]
            and not (original.get("kind") and not x["exact"])
        )
        if x["score"]:
            counts["enteredWrong"] += entered_wrong
            counts["resolvedWrong"] += bool(
                original.get("kind") and not x["exact"] and y["exact"]
            )
            counts["gainedOnRematch"] += group["rematch"] and gain
            counts["lostOnRematch"] += group["rematch"] and lost
            counts["gainedOnMissing"] += not i and gain
            if ref["kind"] == "直取":
                counts["directGain"] += y["hit"] and not x["hit"]
                counts["directLoss"] += x["hit"] and not y["hit"]
            counts["fieldDecisions"] += manual
            counts["manualBefore"] += manual and x["exact"]
            counts["manualAfter"] += manual and y["exact"]
            counts["manualGain"] += manual and gain
            counts["manualLoss"] += manual and lost
        group["rows"].append(
            dict(
                fid=x["fid"],
                state=state,
                changed=changed,
                before=brief(original),
                after=brief(revised),
                ref={
                    k: ref.get(k, "")
                    for k in (
                        "refs",
                        "kind",
                        "value",
                        "rule",
                        "line",
                        "status",
                        "implicitAlias",
                        "rawSource",
                    )
                },
                direct=ref["kind"] == "直取" and x["score"],
                directBefore=x["hit"],
                directAfter=y["hit"],
                exactBefore=x["exact"],
                exactAfter=y["exact"],
                errorBefore=x["error"],
                errorAfter=y["error"],
                newWrong=entered_wrong,
            )
        )
    for i in range(1, len(old) + 1):
        if i not in used_a:
            groups.append(dict(raw_pair(gold["fields"], old, new, i, 0), extra=True))
    for j in range(1, len(new) + 1):
        if j not in used_b:
            groups.append(dict(raw_pair(gold["fields"], old, new, 0, j), extra=True))
    counts.update(distinct(left, right))
    return dict(scored=True, before=a, after=b, groups=groups, counts=counts)
