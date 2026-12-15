"""Reapply the selected indicator formula to independent detail layers, in base units.

These arithmetic identities describe measured differences only. Presence on just one
side is a coverage change; an invalid amount or duplicate is never silently netted.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from heapq import nlargest

from . import mart_checks as qc

ZERO = Decimal(0)
TITLES = {"source": "上游明细", "wire": "本次报文", "pastWire": "历史报文"}
EXAMPLES = 12


def _points(rows, m):
    field = m["where"]
    codes = set(m["codes"].split("|"))
    values = {}
    for key, row in rows.items():
        if field:
            v = row[field]
            if not v or not v.strip() or v.strip() != v:
                return {}, "筛选字段缺失或含首尾空白"
            if v not in codes:
                continue
        value = row["value"] if m["method"] == "sum" else Decimal(1)
        if value is None:
            return {}, "参与复算的金额无效"
        values[key] = value
    return values, ""


class DetailLayers:
    """Partition once, then compute deltas only for same-organisation and same-currency rows."""

    def __init__(self, cfg, layers, fields, merge):
        self.data = {}
        self.reasons = {}
        self.capacity = 20000
        enabled = {b["layer"] for b in cfg["bindings"]}
        if "wire" in cfg["history"]:
            enabled.add("pastWire")
        self.others = [s for s in ("pastWire", "source", "wire") if s in enabled]
        for stage in ("mart", *self.others):
            staged = defaultdict(list)
            reasons = {}
            groups = defaultdict(dict)
            for row in layers[stage]:
                key = qc.identity(row)
                if not qc.key_ok(key):
                    org, ccy = row["org"], row["currency"]
                    reasons[org, ccy if ccy and ccy.strip() == ccy else None] = (
                        "业务键缺失或存在空白"
                    )
                    continue
                staged[key].append(row)
            for key, rows in staged.items():
                pair = key[0], key[-1]
                total = rows[0] if len(rows) == 1 else None
                if (
                    not total
                    and stage == "source"
                    and cfg["options"]["combine"] == "sum"
                ):
                    total = merge(rows, fields)
                if not total:
                    reasons[pair] = "键重复或合并口径冲突"
                else:
                    groups[pair][key] = total
            self.data[stage] = groups
            self.reasons[stage] = reasons

    def _base(self, stage, pair, m):
        records = self.data[stage].get(pair, {})
        errors = self.reasons[stage]
        reason = errors.get(pair) or errors.get((pair[0], None))
        if not records or reason:
            return {}, reason or "该机构、币种无明细"
        return _points(records, m)

    def explain(self, pair, m, number, actual, history):
        result = []
        if not self.others:
            return result
        current, warning = self._base("mart", pair, m)
        if not warning and (number is None or sum(current.values(), ZERO) != number):
            warning = "与集市控制数不一致"
        for stage in self.others:
            baseline, err = self._base(stage, pair, m)
            info = dict(layer=stage, title=TITLES[stage], reason="", items=[])
            result.append(info)
            if warning or err:
                info["reason"] = (
                    ("集市 · " + warning) if warning else info["title"] + " · " + err
                )
                continue
            total = sum(baseline.values(), ZERO)
            changes = []
            inc = dec = ZERO
            for key in current.keys() | baseline.keys():
                d = current.get(key, ZERO) - baseline.get(key, ZERO)
                if d:
                    if d > 0:
                        inc += d
                    else:
                        dec += d
                    changes.append((abs(d), key, d))
            if number - total != inc + dec:
                raise ValueError("逐笔贡献合计与指标复算差额不一致，已停止出具结果")
            info.update(
                total=qc.text(total),
                selected=len(baseline),
                changes=len(changes),
                increase=qc.text(inc),
                decrease=qc.text(dec),
                delta=qc.text(inc + dec),
                remainder="",
                tied=False,
            )
            if stage == "pastWire" and history is not None:
                info["remainder"] = qc.text(total - history)
                if actual is not None:
                    if actual - history != (actual - number) + (inc + dec) + (
                        total - history
                    ):
                        raise ValueError("本次指标与历史指标分解未闭合")
                    info["tied"] = True
            for _, key, d in nlargest(min(EXAMPLES, self.capacity), changes):
                a = self.data["mart"][pair].get(key)
                b = self.data[stage][pair].get(key)

                def entry(values, r):
                    if r is None:
                        return "缺行"
                    if key not in values:
                        return "未纳入"
                    return qc.text(values[key])

                info["items"].append(
                    dict(
                        key=qc.key_label(key),
                        group=qc.track_id("mart", key),
                        mart=entry(current, a),
                        other=entry(baseline, b),
                        delta=qc.text(d),
                        refs=" ↔ ".join(
                            (a["ref"] if a else "缺行", b["ref"] if b else "缺行")
                        ),
                    )
                )
                self.capacity -= 1
        return result
