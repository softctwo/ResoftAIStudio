"""Allocate signed deviations to documented causes without cancelling open work across rows."""

from __future__ import annotations
from collections import Counter, defaultdict
from decimal import Decimal, localcontext
import re

from . import standard_spec as spec
from .reconciliation import text
from .workbench import checked

LABELS = {
    "current": "本次偏离",
    "past": "基准偏离",
    "manual": "调前减报送",
    "other": "非金额核查",
    "unverified": "缺独立复算",
}
COLUMNS = {"cause": 30, "value": 80, "owner": 64, "receipt": 200, "note": 300, "anchor": 64}
MONEY = re.compile(r"[+-]?(?:[0-9]{1,48}|[0-9]{1,3}(?:,[0-9]{3}){1,15})(?:\.[0-9]{1,12})?")
MAX_LINES = 3600
MAX_SPLITS = 12


def value(raw):
    if not raw:
        return None
    if not MONEY.fullmatch(raw):
        raise ValueError("拆分金额请填写带符号的元值，最多 48 位整数、12 位小数")
    return Decimal(raw.replace(",", ""))


def normalize(facts, raw, causes):
    if not isinstance(raw, dict) or len(raw) > 1200:
        raise ValueError("请核对逐笔归因的行和分段")
    allowed = {r["ref"] + "." + k for r in facts["items"] for k in LABELS if k != "unverified"}
    result = {}
    total = 0
    for k, rows in raw.items():
        if k not in allowed or not isinstance(rows, list) or len(rows) > MAX_SPLITS:
            raise ValueError("归因分段不在本次范围内，或单段超过 12 个原因")
        total += len(rows)
        if total > MAX_LINES:
            raise ValueError("一次调查最多 3,600 条拆分记录")
        items = []
        for row in rows:
            if not isinstance(row, dict) or set(row) - set(COLUMNS):
                raise ValueError("逐笔归因列与模板不符")
            entry = {field: checked(row.get(field, ""), n) for field, n in COLUMNS.items()}
            if any(v and not v.isprintable() for v in entry.values()):
                raise ValueError("逐笔归因请用单行文本")
            if entry["cause"] and entry["cause"] not in causes:
                raise ValueError("请选择归因目录中的原因")
            if entry["value"]:
                entry["value"] = text(value(entry["value"]))
            if entry["anchor"] and not re.fullmatch(r"[0-9a-f]{64}", entry["anchor"]):
                raise ValueError("分段标识有误，请重新核实")
            if any(v for field, v in entry.items() if field != "anchor"):
                items.append(entry)
        if items:
            result[k] = items
    return result


def choices(leg, scheme, causes):
    if leg == "unverified":
        return []
    if leg == "manual":
        return ["人工调整"]
    result = []
    for cause in causes:
        if cause == "人工调整" and leg != "other":
            continue
        if cause == "历史报送差错" and (leg == "current" or scheme != "历史报送"):
            continue
        result.append(cause)
    return result


def hint(leg, v, scheme):
    # These are areas to review, never classifications or allegations.
    if leg == "manual":
        return "核对调整记录、调前金额与授权，不以差额判断动机"
    if leg == "unverified":
        return "回到独立复算填写底数与凭据后，再分解两侧偏离"
    if leg == "other":
        return "核实业务键、属性、规则或单侧缺失，金额栏留空"
    if leg == "past":
        if scheme != "历史报送":
            return "比对基准版本、统计日期与制度范围"
        return "按调前底稿检查原取数" if v["before"] else "未给调前值，本段包含尚未区分的历史侧影响"
    if v["ledger"] not in ("", "0") and Decimal(v["current"]) == -Decimal(v["ledger"]):
        return "与账外应计净额方向相反、数值相等，核实系统覆盖边界"
    if v["scope"] not in ("", "0") and Decimal(v["current"]) == -Decimal(v["scope"]):
        return "与口径增减方向相反、数值相等，核对适用期间与例外"
    return "核实业务键、筛选、源数据、加工版本和单位"


def parts(r, v):
    if not v["comparable"]:
        return [("other", None)]
    if v["balanced"]:
        slots = [(k, v[k]) for k in ("current", "past", "manual") if v[k] not in (None, "", "0")]
    elif r["delta"] not in ("0", None, "") or v["manual"] not in (None, "0", ""):
        slots = [("unverified", r["delta"])]
    else:
        slots = []
    if not slots or r.get("changes") or r.get("checks"):
        slots.append(("other", None))
    return slots


def segment(facts, r, v, leg, target, raw, causes, selected):
    key = r["ref"] + "." + leg
    scheme = facts["run"]["scheme"]
    allowed = choices(leg, scheme, causes)
    bound = [v[k] for k in ("base", "ledger", "scope", "before", "receipt")]
    anchor = spec.digest([facts["stamp"], key, target, bound])
    rows = raw.get(key, [])
    bad = []
    signed = Decimal(0)
    gross = Decimal(0)
    unique = set()
    noted = set()
    stale = False
    if leg == "unverified":
        bad.append("请先完成独立复算")
    elif not rows:
        bad.append("待登记归因与依据")
    for i, line in enumerate(rows, 1):
        reason = line["cause"]
        n = value(line["value"])
        if line["anchor"] != anchor:
            stale = True
            bad.append("复算依据有变，请重新核对本段")
        if reason not in allowed:
            bad.append(f"第 {i} 条原因与分段不符")
        elif reason not in selected:
            bad.append(f"请在调查原因中勾选{reason}")
        if not line["owner"] or len(line["receipt"]) < 2 or len(line["note"]) < 4:
            bad.append(f"第 {i} 条请填写责任人、凭据定位和说明（至少 4 字）")
        if leg == "other":
            if n is not None:
                bad.append("非金额差异不能填金额")
        elif n is None or n == 0:
            bad.append(f"第 {i} 条需填写非零金额")
        else:
            signed += n
            gross += abs(n)
        ident = reason, line["receipt"], n
        if ident in unique:
            bad.append(f"第 {i} 条原因、凭据及金额重复，请核实")
        unique.add(ident)
        if reason:
            noted.add(reason)
    gap = Decimal(target) - signed if target is not None else None
    if gap and rows:
        bad.append(f"仍差 {text(gap)} 元")
    if gross > abs(signed) and any(len(line["note"]) < 8 for line in rows):
        bad.append("同段存在正负抵消，请逐条写明抵消依据（至少 8 字）")
    return dict(
        id=key,
        ref=r["ref"],
        leg=leg,
        label=LABELS[leg],
        target=target,
        anchor=anchor,
        choices=allowed,
        hint=hint(leg, v, scheme),
        remaining=text(gap),
        allocated=text(signed) if target is not None else None,
        gross=text(gross) if target is not None else None,
        issues=list(dict.fromkeys(bad)),
        ready=not bad,
        count=len(rows),
        stale=stale,
        offset=gross > abs(signed),
        causes=sorted(noted),
    )


def summarize(currency, segments, raw, additive):
    amounts = Counter()
    counts = Counter()
    per = defaultdict(Counter)
    for item in segments:
        counts["segments"] += 1
        counts["ready"] += int(item["ready"])
        counts["other"] += int(item["leg"] == "other")
        counts["waiting"] += int(item["leg"] == "unverified")
        if item["target"] is not None:
            n = Decimal(item["target"])
            counts["money"] += 1
            amounts["net"] += n
            amounts["gross"] += abs(n)
            amounts["gap"] += abs(Decimal(item["remaining"]))
            if item["ready"]:
                amounts["explained"] += n
            else:
                amounts["open"] += n
                amounts["openAbs"] += abs(n)
        if not item["ready"]:
            continue
        for r in raw[item["id"]]:
            group = per[r["cause"]]
            group["items"] += 1
            if item["leg"] == "other":
                group["other"] += 1
                continue
            n = Decimal(r["value"])
            group["money"] += 1
            group["net"] += n
            group["gross"] += abs(n)
    by_cause = [
        dict(
            name=k,
            count=v["items"],
            other=v["other"],
            net=text(v["net"]) if additive and v["money"] else None,
            gross=text(v["gross"]) if additive and v["money"] else None,
        )
        for k, v in sorted(per.items())
    ]
    return dict(
        currency=currency,
        counts=dict(counts),
        causes=by_cause,
        amounts={
            k: text(amounts[k]) if additive and counts["money"] else None
            for k in ("net", "gross", "open", "openAbs", "gap", "explained")
        },
    )


def analyze(facts, math, raw, selected, causes):
    with localcontext() as ctx:
        ctx.prec = 92
        items = []
        used = set()
        groups = defaultdict(list)
        for r, v in zip(facts["items"], math["items"], strict=True):
            for leg, target in parts(r, v):
                entry = segment(facts, r, v, leg, target, raw, causes, selected)
                groups[r["currency"]].append(entry)
                used.update(entry["causes"])
                items.append(entry)
        pending = [z for z in items if not z["ready"]]
        orphaned = sorted(set(raw) - {s["id"] for s in items})
        unused = sorted(set(selected) - used)
        totals = [summarize(k, entries, raw, not math.get("nonAdditive")) for k, entries in groups.items()]
        return dict(
            items=items,
            groups=totals,
            orphaned=orphaned,
            unused=unused,
            ready=len(items) - len(pending),
            count=len(items),
            remaining=len(pending),
            lines=sum(len(rows) for rows in raw.values()),
            offset=sum(s["offset"] for s in items),
            complete=not (pending or orphaned or unused),
        )


def requirements(data, missing, alerts):
    if data["orphaned"]:
        missing.append("复算分段变化，请核实不再对应当前金额的归因记录")
    if data["unused"]:
        missing.append("已选原因缺少逐笔说明 · " + "、".join(data["unused"]))
    if data["remaining"]:
        first = next(v for v in data["items"] if not v["ready"])
        missing.append(
            f"逐笔归因尚有 {data['remaining']} 段待核实，{first['ref']} · {first['label']} · {first['issues'][0]}"
        )
    if data["offset"]:
        alerts.append(f"{data['offset']} 段原因含正负抵消。请分开核实，不以净额推断风险。")
