"""Recompute an indicator from a pair of fixed detail populations without inferring causality."""

from collections import Counter
from decimal import Decimal
from functools import lru_cache
from itertools import groupby
from operator import itemgetter
import heapq
import json
from . import reconciliation as rec

ORG = {
    "机构号",
    "机构编码",
    "机构代码",
    "报送机构",
    "报送机构号",
    "填报机构",
    "org",
    "orgid",
    "orgcode",
    "branchid",
    "jgdm",
    "jgh",
    "bankcode",
}
ATTRS = {"k": "keys", "g": "groups", "f": "fields"}
MAX_EXAMPLES = 18
FILE = "file"
ZERO = Decimal(0)
BLOCKED = "待核实"
FLAT = "范围内等额"
ORDER = ["同键增加", "同键减少", "仅本次有", "仅基准有", "转入范围", "转出范围", FLAT, BLOCKED]
HEAD = [
    "原明细键 JSON",
    "归类",
    "对范围内差额的贡献",
    "本次纳入元",
    "基准纳入元",
    "本次源位置",
    "基准源位置",
    "本次范围",
    "基准范围",
    "本次笔数",
    "基准笔数",
    "明细核对结果",
    "待核实事项",
]
LABELS = {True: "纳入", False: "范围外", None: "未能确认"}


def columns(cfg):
    out = []
    for code, part in ATTRS.items():
        for n, p in enumerate(cfg[part]):
            names = {rec._canonical(s) for s in p.values()}
            currency = bool(rec.CURRENCY & names) or bool(cfg.get("wire") and code == "g")
            org = bool(ORG & names)
            out.append(dict(id=code + str(n), left=p["left"], right=p["right"], currency=currency, org=org))
    return out


def criteria(params, cfg, grid):
    all_cols = columns(cfg)
    available = {c["id"]: c for c in all_cols}
    conditions = {}
    plan = {}
    for role, label in (("currency", "币种"), ("org", "机构")):
        ident = params.get(role)
        if not isinstance(ident, str) or ident not in available and ident != FILE:
            raise ValueError(f"请指定{label}列，或声明整份材料均在本{label}范围内")
        known = [c for c in all_cols if c[role]]
        if known and not any(c["id"] == ident for c in known):
            raise ValueError(f"已识别到{label}列，请绑定对应字段")
        plan[role] = ident
        if ident == FILE:
            continue
        if ident in conditions or available[ident]["org" if role == "currency" else "currency"]:
            raise ValueError("机构和币种不能使用同一列或相互替换")
        conditions[ident] = {grid[role]}
        # Never silently mix a second currency even if the operator chose a different alias.
        if role == "currency":
            for c in known:
                conditions[c["id"]] = {grid[role]}
    extra = params.get("filters")
    if not isinstance(extra, list) or len(extra) > 8:
        raise ValueError("请核实附加范围，最多八列")
    plan["filters"] = []
    for item in extra:
        if not isinstance(item, dict) or set(item) != {"id", "values"}:
            raise ValueError("请检查筛选列和范围值")
        key = item["id"]
        values = item["values"]
        if not isinstance(key, str) or key not in available or key in conditions:
            raise ValueError("筛选列不存在或含重复列")
        if (
            not isinstance(values, list)
            or not 1 <= len(values) <= 100
            or any(
                not isinstance(x, str) or not x.strip() or not x.isprintable() or len(x) > 512 for x in values
            )
            or len(values) != len(set(values))
            or sum(map(len, values)) > 8192
        ):
            raise ValueError(
                "每列请给出 1 至 100 个不同的非空原值，每项不超过 512 字，每列合计不超过 8192 字"
            )
        plan["filters"].append(dict(id=key, values=values))
        conditions[key] = set(values)
    note = rec.required(params.get("note"), 500, "请注明指标口径及两份明细适用依据")
    if len(note) < 8 or not note.isprintable():
        raise ValueError("请至少用 8 个字说明取数期间、机构币种、明细口径和依据")
    plan["note"] = note
    return plan, conditions


def matcher(filters):
    tests = [("fields" if key[0] == "f" else key[0], int(key[1:]), values) for key, values in filters.items()]
    unpack = lru_cache(maxsize=256)(json.loads)

    def match(row):
        status = True
        for col, i, values in tests:
            v = unpack(row[col])[i]
            if not v.strip():
                status = None
            elif v not in values:
                return False
        return status

    return match


def category(left, right, counts):
    if right is None:
        return "转入范围" if counts[1] else "仅本次有"
    if left is None:
        return "转出范围" if counts[0] else "仅基准有"
    return "同键增加" if left > right else "同键减少" if left < right else FLAT


class Summary:
    def __init__(self):
        self.sides = [Counter(), Counter()]
        self.buckets = {key: Counter() for key in ORDER}
        self.examples = {key: [] for key in ORDER}
        self.blockers = Counter()
        self.count = 0

    def add(self, key, first, counts, values, issues):
        lv, rv = values
        kind = BLOCKED if issues else category(lv, rv, counts)
        delta = None if issues else (lv or ZERO) - (rv or ZERO)
        self.count += 1
        b = self.buckets[kind]
        b["count"] += 1
        if issues:
            self.blockers.update(issues)
        else:
            if lv is not None:
                self.sides[0]["usable"] += 1
            if rv is not None:
                self.sides[1]["usable"] += 1
            b["left"] += lv or ZERO
            b["right"] += rv or ZERO
            b["net"] += delta
            b["gross"] += abs(delta)
        heap = self.examples[kind]
        rank = abs(delta or ZERO)
        if len(heap) < MAX_EXAMPLES or rank > heap[0][0]:
            if len(heap) == MAX_EXAMPLES:
                heapq.heappop(heap)
            heapq.heappush(heap, (rank, -self.count, key, tuple(first), counts, values, delta, issues))
        return kind, delta

    def finish(self, cell):
        reasons = []
        sides = []
        for i, c in enumerate(self.sides):
            if not c["included"]:
                reasons.append(rec.NAMES[rec.SIDES[i]] + "无可纳入的明细，不能按零核算")
            sides.append(
                dict(rows=c["rows"], included=c["included"], excluded=c["excluded"], unknown=c["unknown"])
            )
        blocks = self.buckets[BLOCKED]["count"]
        if blocks:
            reasons.append(f"{blocks} 个键需核实，以下只汇总可计算的键")
        left, right = (sum((b[s] for b in self.buckets.values()), ZERO) for s in ("left", "right"))
        delta = left - right
        gross = sum((b["gross"] for b in self.buckets.values()), ZERO)
        sheet_l, sheet_r = Decimal(cell["left"]["amount"]), Decimal(cell["right"]["amount"])
        first = sheet_l - left
        last = right - sheet_r
        if first + delta + last != sheet_l - sheet_r or delta != sum(b["net"] for b in self.buckets.values()):
            raise ValueError("明细复算分解未能核平，请核实金额范围")
        buckets = []
        for key, b in self.buckets.items():
            if not b["count"]:
                continue
            items = []
            for _, _, k, pair, counts, amounts, d, problems in sorted(self.examples[key], reverse=True):
                items.append(
                    dict(
                        k=k,
                        key=json.loads(k),
                        lines=[v[0] for v in pair],
                        counts=counts,
                        states=[v[1] for v in pair],
                        amounts=list(map(rec.text, amounts)),
                        delta=rec.text(d),
                        reason=next(v[2] for v in pair if v[2]),
                        flag=any(v[3] for v in pair),
                        issues=sorted(problems),
                    )
                )
            buckets.append(
                dict(
                    label=key,
                    count=b["count"],
                    net=rec.text(b["net"]) if key != BLOCKED else None,
                    gross=rec.text(b["gross"]) if key != BLOCKED else None,
                    items=items,
                )
            )
        return dict(
            sides=sides,
            keys=self.count,
            blocked=blocks,
            blockers=dict(self.blockers),
            warnings=reasons,
            left=rec.text(left) if self.sides[0]["usable"] else None,
            right=rec.text(right) if self.sides[1]["usable"] else None,
            net=rec.text(delta) if self.count > blocks else None,
            gross=rec.text(gross) if self.count > blocks else None,
            report=rec.text(sheet_l - sheet_r),
            initialGap=None if reasons else rec.text(first),
            priorGap=None if reasons else rec.text(last),
            balanced=not reasons and not first and not last,
            buckets=buckets,
            limit=MAX_EXAMPLES,
        )


def rows(db, filters, summary, export):
    """The index orders one key at a time. Even repeated keys consume bounded memory."""
    match = matcher(filters)
    it = db.execute("""SELECT a.k,a.side,a.line,a.g,a.fields,a.amount,a.miss,r.flag,r.reason
    FROM raw AS a INDEXED BY raw_key CROSS JOIN results AS r ON r.k=a.k ORDER BY a.k,a.side,a.line""")
    for key, bunch in groupby(it, itemgetter(0)):
        counts = [0, 0]
        values = [None, None]
        refs = [(None, "无记录", "", False)] * 2
        issues = set()
        touched = False
        for row in bunch:
            side = row["side"]
            counts[side] += 1
            c = summary.sides[side]
            c["rows"] += 1
            active = match(row)
            refs[side] = (row["line"], LABELS[active], row["reason"], row["flag"])
            if active is False:
                c["excluded"] += 1
                continue
            touched = True
            if active is None:
                c["unknown"] += 1
                issues.add("范围字段缺失")
                continue
            c["included"] += 1
            if row["miss"]:
                issues.add("业务键缺失")
            if row["amount"] is None:
                issues.add("明细金额无效")
            else:
                values[side] = Decimal(row["amount"])
        if not touched:
            continue
        if max(counts) > 1:
            issues.add("业务键重复")
            for side in range(2):
                if counts[side] > 1:
                    refs[side] = (None, "多行待查", refs[side][2], refs[side][3])
        if issues:
            values = [None, None]
        kind, diff = summary.add(key, refs, counts, values, issues)
        if export:
            yield [
                key,
                kind,
                rec.text(diff),
                *map(rec.text, values),
                *[v[0] for v in refs],
                *[v[1] for v in refs],
                *counts,
                row["reason"],
                "、".join(sorted(issues)),
            ]
