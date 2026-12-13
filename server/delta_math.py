"""Reconstruct the reconciliation gap without changing either submission or guessing human intent."""

from __future__ import annotations
from decimal import Decimal, localcontext
from collections import Counter
import re

from .reconciliation import text
from .workbench import checked

MONEY = re.compile(r"[+-]?(?:[0-9]{1,38}|[0-9]{1,3}(?:,[0-9]{3}){1,11})(?:\.[0-9]{1,10})?")
VALUES = ("base", "ledger", "scope", "before")
LABELS = dict(base="独立复算底数", ledger="账外应计净额", scope="口径增减", before="历史调前值")
UNSAFE = {"币种不符", "主键重复", "主键缺失", "金额无效", "分组缺失", "已移除", "币种不同，未计算金额差"}


def number(v):
    s = checked(v, 64)
    if not s:
        return None
    if not MONEY.fullmatch(s):
        raise ValueError("请按元填写带符号十进制数，最多 38 位整数、10 位小数，不能用百分号或科学计数法")
    return Decimal(s.replace(",", ""))


def amount(v):
    return Decimal(v) if v is not None and v != "" else None


def one(row, raw):
    # No silent zero-fill. Only optional components of an explicit independent figure can be absent.
    parts = {k: number(raw.get(k, "")) for k in VALUES}
    before, base, ledger, scope = (parts[k] for k in ("before", "base", "ledger", "scope"))
    lv, rv, delta = (amount(row[k]) for k in ("lv", "rv", "delta"))
    if (ledger is not None or scope is not None) and base is None:
        raise ValueError("请同时填写独立复算底数，明确不存在的部分可填 0")
    labels = {row["reason"], *row["tags"]}
    unsafe = bool(labels & UNSAFE) or row.get("amountBlocked", False)
    expected = None
    if base is not None:
        expected = base + (ledger or 0) + (scope or 0)
    if unsafe and any(v is not None for v in parts.values()):
        raise ValueError("主键、金额或币种不具备可比性，请先核实业务身份、币种和数据质量")
    if before is not None and rv is None:
        raise ValueError("历史侧没有可核验金额，不应填写历史调前值")
    possible = not unsafe and delta is not None and lv is not None and rv is not None
    if possible and delta != lv - rv:
        raise ValueError("记录差额与核对金额不一致，请重新核查底稿")
    current = lv - expected if expected is not None and lv is not None and not unsafe else None
    prior = before if before is not None else rv
    past = expected - prior if expected is not None and prior is not None and not unsafe else None
    manual = before - rv if before is not None else None
    rest = None
    if possible:
        rest = delta - sum(v for v in (current, past, manual) if v is not None)
    balanced = possible and expected is not None and rest == 0
    if possible and expected is not None and not balanced:
        raise ValueError("复算分解未能还原原始差额")
    signals = []
    if unsafe:
        signals.append("先核实可比性")
    elif not possible:
        signals.append("单侧缺失，未按零处理")
    if expected is not None:
        if ledger and lv == expected - ledger:
            signals.append("本次未体现台账净额")
        if scope and lv == expected - scope:
            signals.append("本次与复算相差口径增减")
        if current is not None and past is not None:
            if current and past:
                signals.append("两侧均偏离独立复算" if before is None else "本次和历史调前均偏离独立复算")
            elif current:
                signals.append("先查本次加工")
            elif past:
                signals.append("先查历史基准" if before is None else "先查历史调前取数")
            else:
                signals.append("复算与可比两侧一致" if before is None else "复算与本次及历史调前一致")
        elif current is not None or past is not None:
            signals.append("仅可核对已有一侧")
    elif possible:
        signals.append("缺少独立复算")
    if manual is not None and manual:
        signals.append("调前与报送不一致，需核实审批")
    if delta == 0 and row["flag"]:
        signals.append("金额相同仍有非金额差异")
    return dict(
        **{k: text(v) or "" for k, v in parts.items()},
        expected=text(expected),
        current=text(current),
        past=text(past),
        manual=text(manual),
        residual=text(rest),
        comparable=possible,
        balanced=balanced,
        signals=signals,
    )


def _compare(rows, answers):
    if not isinstance(answers, dict) or set(answers) - {r["ref"] for r in rows}:
        raise ValueError("存在不在本次核对范围的行")
    items = []
    counts = Counter()
    sums = Counter()
    with localcontext() as ctx:
        ctx.prec = 80
        for r in rows:
            ref = r["ref"]
            raw = answers.get(ref, {})
            if not isinstance(raw, dict) or set(raw) - set(VALUES) - {"receipt", "note"}:
                raise ValueError("复算列名与模板不一致")
            try:
                fact = one(r, raw)
                note = checked(raw.get("note", ""), 300)
                receipt = checked(raw.get("receipt", ""), 180)
                if (receipt and not receipt.isprintable()) or (note and not note.isprintable()):
                    raise ValueError("凭证、核实说明请使用单行文字")
                entry = dict(ref=ref, receipt=receipt, note=note, **fact)
            except ValueError as e:
                raise ValueError(ref + " · " + str(e)) from None
            items.append(entry)
            comparable = fact["comparable"]
            counts["rows"] += 1
            counts["matched"] += int(comparable)
            counts["balanced"] += int(fact["balanced"])
            counts["evidence"] += int(bool(receipt))
            counts["manual"] += int(fact["manual"] not in (None, "0"))
            counts["ledger"] += int(fact["ledger"] not in ("", "0"))
            counts["numbers"] += int(any(fact[k] for k in VALUES))
            if comparable:
                sums["net"] += Decimal(r["delta"])
                sums["gross"] += abs(Decimal(r["delta"]))
            if fact["balanced"]:
                counts["before"] += int(fact["manual"] is not None)
                for k in ("current", "past", "manual"):
                    sums[k] += Decimal(fact[k] or 0)
                sums["covered"] += Decimal(r["delta"])
        return dict(
            items=items,
            counts=dict(counts),
            totals={
                k: text(sums[k]) if counts[n] else None
                for k, n in (
                    ("net", "matched"),
                    ("gross", "matched"),
                    ("current", "balanced"),
                    ("past", "balanced"),
                    ("manual", "before"),
                    ("covered", "balanced"),
                )
            },
        )


def compare(rows, answers):
    global_result = _compare(rows, answers)
    groups = {}
    for row in rows:
        groups.setdefault(row["currency"], []).append(row)
    subtotals = []
    for ccy, subset in groups.items():
        group = (
            global_result
            if len(groups) == 1
            else _compare(subset, {r["ref"]: answers[r["ref"]] for r in subset if r["ref"] in answers})
        )
        subtotals.append(dict(currency=ccy, counts=group["counts"], totals=group["totals"]))
    if len(rows) > 1 and any("leftAddr" in row or "rightAddr" in row for row in rows):
        # A section, its subtotals, and opening and closing figures are not additive.
        global_result["nonAdditive"] = True
        for sub in subtotals:
            sub["totals"] = {k: None for k in sub["totals"]}
    if len(groups) > 1 or global_result.get("nonAdditive"):
        global_result["totals"] = {k: None for k in global_result["totals"]}
    global_result["groups"] = subtotals
    return global_result
