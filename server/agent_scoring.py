"""Score sealed drafts, without invoking predictors or sharing any answer with them."""

from collections import Counter
from functools import lru_cache

from .agent_reference import ident


def physical(r):
    return tuple(sorted(tuple(ident(x) for x in ref) for ref in r.get("refs", [])))


def signature(r):
    return (physical(r), r.get("kind", ""), r.get("value", ""))


def sources(group):
    # Only physical source tables, never columns, expressions or predicted hit counts.
    return Counter(ref[:2] for r in group["rows"].values() if not r["sourceNote"] for ref in physical(r))


def align(groups, branches):
    """Pair scenarios once per target by overlap of their main tables.

    Maximize number of pairs having evidence, then total count of reference
    fields on the proposed main tables. Break main-table ties by presence
    of the named side table (never by a correct column). A single scenario always gets rank 1.
    No oracle assignment per column. Break ties in stable proposal order, even
    for zero-overlap scenarios. Additional guesses incur a precision penalty.
    """
    if len(branches) > 12:
        raise ValueError("每张表最多预测 12 个场景")
    if len(groups) == 1:
        return [0 if branches else None]
    weights = [sources(g) for g in groups]
    if len(groups) > 32:
        raise ValueError("每张表最多核对 32 个场景")
    mains = [tuple(ident(x) for x in b["main"]) for b in branches]

    sides = [tuple(ident(x) for x in b.get("side", [])) for b in branches]

    @lru_cache(None)
    def solve(i, available):
        if i == len(weights):
            return (0, 0, 0), ()
        best = None
        choices = [j for j in range(len(branches)) if available & (1 << j)]
        if len(choices) < len(groups) - i:
            choices.append(None)
        for j in choices:
            n = weights[i][mains[j]] if j is not None else 0
            score, tail = solve(i + 1, available ^ (1 << j) if j is not None else available)
            extra = int(bool(j is not None and sides[j] and weights[i][sides[j]]))
            score = (score[0] + int(n > 0), score[1] + n, score[2] + extra)
            if best is None or score > best[0]:
                best = score, (j, *tail)
        return best

    try:
        return list(solve(0, (1 << len(branches)) - 1)[1])
    finally:
        solve.cache_clear()


def reason(r, p, main, available):
    if r["status"] != "明确":
        return r["status"]
    if signature(r) == signature(p):
        return "一致"
    if not main:
        return "漏场景"
    expected = physical(r)
    actual = physical(p)
    if r["kind"] == "当期日期":
        return "报告时点未识别"
    if r["kind"] in ("置空", "常量"):
        return "常量需口径" if r["kind"] == "常量" else "置空需确认"
    if available is not None and any(x not in available for x in expected):
        return "字典缺来源"
    if expected == actual:
        return "加工规则不符" if p.get("kind") else "未给加工规则"
    if expected and expected[0] in [tuple(map(ident, x)) for x in p.get("candidates", [])[:3]]:
        return "前3含正确来源"
    if expected and expected[0][:2] != tuple(main):
        return "来源表或跨表取数"
    if not actual:
        return "无首选来源"
    if actual[0][:2] != expected[0][:2]:
        return "误选跨表来源"
    return "同表串列"


def evaluate(a, b, available=None):
    """Return auditable counters plus a row for every field of every reference group."""
    groups = a["groups"]
    branches = b["branches"]
    pairs = align(groups, branches)
    field_ids = set(a["fields"])
    for branch in branches:
        if set(branch["rows"]) != field_ids:
            raise ValueError("预测字段 ID 集合不等于目标定义")
    if not groups:
        raise ValueError("目标定义缺少场景")
    stats = Counter(
        tables=1,
        fields=len(field_ids),
        groups=len(groups),
        pred=len(branches),
        extra=max(0, len(branches) - len(groups)),
        missing=max(0, len(groups) - len(branches)),
        relaxed=int(b.get("relaxed", False)),
        same_count=int(len(groups) == len(branches)),
    )
    audit = []
    for grp, j in zip(groups, pairs):
        branch = branches[j] if j is not None else {}
        main = list(map(ident, branch.get("main", [])))
        freq = sources(grp)
        stats["anchored"] += bool(freq)
        stats["matched"] += bool(main and freq[tuple(main)])
        stats["dominant"] += bool(main and freq and freq[tuple(main)] == max(freq.values()))
        stats["aligned"] += bool(main)
        for fid, r in grp["rows"].items():
            p = branch.get("rows", {}).get(fid, {})
            expected = physical(r)
            actual = physical(p)
            src = bool(expected and not r["sourceNote"])
            comparable = r["status"] == "明确"
            direct = comparable and r["kind"] == "直取"
            proposed = bool(p.get("kind"))
            exact = comparable and signature(r) == signature(p)
            hit = src and expected == actual
            top3 = (
                src
                and len(expected) == 1
                and expected[0] in [tuple(map(ident, x)) for x in p.get("candidates", [])[:3]]
            )
            covered = bool(src and (available is None or all(x in available for x in expected)))
            error = reason(r, p, main, available)
            stats["rows"] += 1
            stats["present"] += r["present"]
            stats["ref_source"] += src
            stats["src_available"] += covered
            stats["src_hit"] += hit
            stats["src_top3"] += top3
            stats["source_output"] += bool(src and actual)
            stats["direct"] += direct
            stats["strict_alias_free"] += comparable and not r.get("implicitAlias")
            stats["strict_alias_free_hit"] += exact and not r.get("implicitAlias")
            stats["explicit"] += direct and not r.get("implicitAlias")
            stats["explicit_hit"] += direct and not r.get("implicitAlias") and hit
            stats["computed"] += src and not comparable
            stats["computed_hit"] += hit and not comparable
            stats["unanswered"] += bool(comparable and not proposed)
            stats["wrong"] += bool(comparable and proposed and not exact)
            stats["direct_available"] += direct and covered
            stats["direct_hit"] += direct and hit
            stats["direct_top3"] += direct and top3
            stats["direct_main"] += direct and expected[0][:2] == tuple(main)
            stats["direct_output"] += bool(direct and actual)
            stats["strict"] += comparable
            stats["strict_hit"] += exact
            stats["strict_output"] += comparable and proposed
            if p.get("checks"):
                stats["priority_paired"] += 1
                stats["priority_answered"] += comparable and proposed
                stats["priority_wrong"] += comparable and proposed and not exact
            stats["wrong_source_guess"] += bool(comparable and actual and not hit)
            stats["guessed_source"] += bool(comparable and actual)
            stats["excluded"] += bool(r["present"] and not comparable)
            if comparable:
                stats["n:" + r["kind"]] += 1
                stats["hit:" + r["kind"]] += exact
            if r["present"]:
                stats["reason:" + error] += 1
            audit.append(
                dict(
                    fid=fid,
                    group=grp["index"],
                    branch=j + 1 if j is not None else 0,
                    anchor=bool(main and freq[tuple(main)]),
                    main=main,
                    ref=r,
                    pred=p,
                    error=error,
                    source=src,
                    score=comparable,
                    hit=hit,
                    top3=top3,
                    exact=exact,
                    available=covered,
                )
            )
    # Most conservative test: the *entire* multiset, no extra scenarios allowed.
    for fid in field_ids:
        gold = [g["rows"][fid] for g in groups]
        preds = [v["rows"][fid] for v in branches]
        if all(r["status"] == "明确" for r in gold):
            stats["whole"] += 1
            stats["whole_hit"] += sorted(map(signature, gold)) == sorted(map(signature, preds))
            if all(r["kind"] == "直取" for r in gold):
                stats["whole_direct"] += 1
                stats["whole_direct_hit"] += sorted(map(physical, gold)) == sorted(map(physical, preds))
    for j, branch in enumerate(branches):
        if j not in pairs:
            stats["extra_fields"] += len(field_ids)
            stats["extra_output"] += sum(bool(p.get("kind")) for p in branch["rows"].values())
    marked = [p for br in branches for p in br["rows"].values() if p.get("checks")]
    if marked:
        stats["priority_total"] = len(marked)
        stats["priority_rules"] = sum(bool(p["kind"]) for p in marked)
    stats["penalty_den"] = stats["strict"] + stats["extra_fields"]
    stats["precision_den"] = stats["strict_output"] + stats["extra_output"]
    return stats, audit


def collect(gold, partition, results, selected=("dev",), available=None):
    out = {}
    for code, a in sorted(gold.items()):
        if partition[code] not in selected:
            continue
        scope = available.get(code) if isinstance(available, dict) else available
        stats, audit = evaluate(a, results[code], scope)
        out[code] = dict(
            split=partition[code],
            group="multi" if len(a["groups"]) > 1 else "single",
            stats=stats,
            audit=audit,
        )
    return out


def summary(out, category, partition=None):
    stats = Counter()
    for item in out.values():
        if item["group"] == category and (not partition or item["split"] == partition):
            stats.update(item["stats"])
    return stats
