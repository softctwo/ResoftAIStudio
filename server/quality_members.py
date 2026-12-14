"""Compare one authorized quality cell using both immutable sets of contributing records.

Physical row order, display labels and rounded outputs do not participate in identity.
The only permitted cross-source join uses a nonempty configured deduplication group.
"""

from __future__ import annotations

import json
from collections import defaultdict
from decimal import Decimal

from . import compose_proof, compose_sql as sql, extracts
from .standard_spec import digest

PAGE = 25
CAP = compose_proof.CAP
KEY_BYTES = 2_000_000
STATUSES = ("同键换源", "贡献变化", "仅本轮", "仅上轮", "原文变化", "未变")
FILTERS = ("有变化", "全部", *STATUSES)
SIDES = ("previous", "current")


def status(old, now, target):
    if not old or not now or not old["origin"] or not now["origin"]:
        return "需要两轮可定位的联调输出"
    for key, title in [
        ("table", "目标表"),
        ("scene", "场景"),
        ("date", "报告日"),
        ("digest", "工作簿"),
        ("where", "主表条件"),
        ("keys", "联调主键列"),
        ("key", "联调主键值"),
    ]:
        if old[key] != now[key]:
            return title + "有变化，请分别核对每轮组成"
    a, b = old["fields"][target], now["fields"][target]
    if not a.get("parts") or not b.get("parts") or a["signature"] != b["signature"]:
        return "两轮取法或绑定有变化，请分别核对组成"
    if not old.get("key") or not all(str(v).strip() for v in old["key"]):
        return "联调主键不完整"
    if any(sum(p["count"] for p in x["parts"]) > CAP for x in (a, b)):
        return "单轮超过 12,000 项贡献，请按来源分页核实"
    return ""


def scopes(terms):
    """Multiple operands from one lane can only be paired within the same operand."""
    groups = defaultdict(list)
    for t in terms:
        if t["group"]:
            groups[t["group"].casefold()].append(t)
    shared = {
        g
        for g, ts in groups.items()
        if len(ts) > 1
        and len({t["lane"] for t in ts}) == len(ts)
        and len({t["op"] for t in ts}) == 1
        and all(t["identity"] for t in ts)
    }
    return {t["row"]: t["group"].casefold() if t["group"].casefold() in shared else "" for t in terms}


def collect(service, project, round_, field, terms, scope):
    with service.db() as db:
        run = extracts._get(db, project, round_["run"])
    if run["sha"] != round_["etlSha"]:
        raise ValueError("联调依据已变化，请重新核验")
    with extracts.evidence(service, project, run) as db:
        return read_record(db, round_["key"], round_["keys"], round_["fields"][field]["output"], terms, scope)


class TooLarge(ValueError):
    pass


def read_record(db, record_key, field_names, sent, terms, scope):
    if sum(t["count"] for t in terms) > CAP:
        raise TooLarge("单轮超过 12,000 项贡献，请按来源分页核实")
    records = {}
    volume = 0
    total = 0
    has_blank = False
    for t in terms:
        ref = t["row"]
        subtotal = 0
        count = 0
        names = t["identity"] or t["foreign"] or field_names
        if t["count"]:
            cursor = db.execute(
                "SELECT line,identity,raw FROM rp_inputs WHERE lane=? AND anchor=? ORDER BY line",
                (t["lane"], t["anchor"]),
            )
            for line, identity, raw in cursor:
                count += 1
                if count > t["count"] or len(records) >= CAP:
                    raise ValueError("逐笔贡献超出已核数量")
                keys = json.loads(identity)
                if not t["identity"] and not t["foreign"] and not keys:
                    keys = record_key
                if (
                    len(keys) != len(names)
                    or not keys
                    or not all(isinstance(k, str) and k.strip() for k in keys)
                ):
                    raise ValueError("逐笔记录缺少完整的流水键或关联键")
                token = tuple(keys)
                address = (scope[ref] or ref, token)
                if address in records:
                    raise ValueError("同一匹配范围的贡献键重复，不能按行次序配对")
                value = json.loads(raw)[t["offset"]]
                if value is None:
                    raise ValueError("原始贡献值缺失，不能视作零")
                volume += len(identity.encode("utf-8")) + len(value.encode("utf-8"))
                if volume > KEY_BYTES or sum(len(v) for v in keys) > 2000:
                    raise TooLarge("逐笔键值超过单轮核对范围，请按单路核实原行")
                scaled = int(sql.amount(value, t["shift"], t["sign"]))
                subtotal += scaled
                records[address] = dict(
                    ref=ref, line=line, raw=value, amount=sql.display(scaled), scaled=scaled
                )
        if count != t["count"]:
            raise ValueError("组成笔数与归档原行不一致")
        if t["subtotal"] is None:
            if count or t["zero"]:
                raise ValueError("该路留空与实际笔数或缺行策略不一致")
            has_blank = True
        elif sql.display(subtotal) != t["subtotal"]:
            raise ValueError("逐笔复算与归档小计不一致")
        total += subtotal
    if (has_blank and sent != "") or (
        not has_blank and (not sent or Decimal(sent) != Decimal(sql.display(total)))
    ):
        raise ValueError("逐笔合计与送测值不一致")
    return records, total


def movement(a, b):
    if not a:
        return "仅本轮"
    if not b:
        return "仅上轮"
    if a["ref"] != b["ref"]:
        return "同键换源"
    if a["scaled"] != b["scaled"]:
        return "贡献变化"
    if a["raw"] != b["raw"]:
        return "原文变化"
    return "未变"


def compare(previous, current):
    """Report gross increases, decreases and the amount they offset. Never net before matching."""
    rows = []
    counts = dict.fromkeys(STATUSES, 0)
    up = down = paired_up = paired_down = added = removed = 0
    for scope, key in previous.keys() | current.keys():
        a = previous.get((scope, key))
        b = current.get((scope, key))
        state = movement(a, b)
        delta = (b["scaled"] if b else 0) - (a["scaled"] if a else 0)
        counts[state] += 1
        if a and b:
            paired_up += max(0, delta)
            paired_down += min(0, delta)
        elif a:
            removed += delta
        else:
            added += delta
        up += max(0, delta)
        down += min(0, delta)
        rows.append(
            dict(
                status=state,
                keys=list(key),
                group=scope if isinstance(scope, str) else "",
                previous=a,
                current=b,
                change=sql.display(delta),
                sort=-abs(delta),
            )
        )
    rows.sort(
        key=lambda x: (
            x["status"] == "未变",
            x["sort"],
            STATUSES.index(x["status"]),
            (x["current"] or x["previous"])["ref"],
            x["keys"],
        )
    )
    for x in rows:
        del x["sort"]
        for s in SIDES:
            if x[s]:
                x[s] = {k: v for k, v in x[s].items() if k != "scaled"}
    from .quality_questions import checklist

    if paired_up + paired_down + added + removed != up + down:
        raise ValueError("同键与单侧变动无法还原贡献差")
    return (
        rows,
        dict(
            counts=counts,
            checklist=checklist(counts),
            matchedOffset=sql.display(min(paired_up, -paired_down)),
            matchedNet=sql.display(paired_up + paired_down),
            added=sql.display(added),
            removed=sql.display(removed),
            positive=sql.display(up),
            negative=sql.display(down),
            net=sql.display(up + down),
            offset=sql.display(min(up, -down)),
            paired=len(rows),
            changed=len(rows) - counts["未变"],
        ),
        up + down,
    )


def evidence(service, project, proof, routes, target):
    if not isinstance(target, str) or target not in proof["pairing"]:
        raise ValueError("请选择本条检查引用的组合字段")
    if reason := proof["pairing"][target]:
        raise ValueError(reason)
    first, last = [routes[s][target] for s in SIDES]
    scope = scopes(first)
    if scope != scopes(last) or len(first) != len(last):
        raise ValueError("两轮的组成项或流水匹配范围不同")
    prior, value_a = collect(service, project, proof["previous"], target, first, scope)
    current, value_b = collect(service, project, proof["current"], target, last, scope)
    rows, summary, net = compare(prior, current)
    if net != value_b - value_a:
        raise ValueError("逐笔变化无法还原两轮贡献差")
    totals = [proof[s]["fields"][target]["output"] for s in SIDES]
    refs = []
    for a, b in zip(first, last, strict=True):
        if a["row"] != b["row"]:
            raise ValueError("字段组成行不一致")
        refs.append(
            dict(
                ref=a["row"],
                alias=a["alias"],
                system=a["system"],
                physical=a["physical"],
                op=a["op"],
                unit=a["unit"],
                column=a["columnHeader"],
                sign=a["sign"],
                group=scope[a["row"]],
                role=a["role"],
                keys=a["identity"] or a["foreign"] or proof["previous"]["keys"],
                counts=[a["count"], b["count"]],
                totals=[a["subtotal"], b["subtotal"]],
                states=[a["status"], b["status"]],
                sources=[dict(name=t["name"], sheet=t["sheet"], sha=t["sha"]) for t in (a, b)],
            )
        )
    summary.update(
        target=target,
        unit=first[0]["targetUnit"],
        totals=totals,
        refs=refs,
        revisions=[proof[k]["revision"] for k in SIDES],
        day=proof["current"]["date"],
        full=all(v != "" for v in totals),
        scope=proof["stamp"],
    )
    summary["comparison"] = digest([summary, rows])
    return summary, rows


def page(data, rows, body):
    idx = body.get("page", 1)
    screen = body.get("filter", "有变化")
    key = body.get("query", "")
    ref = body.get("ref", 0)
    if type(idx) is not int or idx < 1 or screen not in FILTERS:
        raise ValueError("请核对分页或变动筛选")
    if type(ref) is not int or ref and not any(t["ref"] == ref for t in data["refs"]):
        raise ValueError("请选择本次核验的组成行")
    if not isinstance(key, str) or len(key) > 120 or not key.isprintable():
        raise ValueError("请使用不超过 120 个可见字符的键值")
    query = key.casefold()

    def match(row):
        if screen == "有变化" and row["status"] == "未变":
            return False
        if screen in STATUSES and row["status"] != screen:
            return False
        if ref and not any(row[s] and row[s]["ref"] == ref for s in SIDES):
            return False
        return not query or any(query in v.casefold() for v in row["keys"])

    view = [r for r in rows if match(r)]
    if idx > max(1, (len(view) + PAGE - 1) // PAGE):
        raise ValueError("当前筛选没有这一页")
    return data | dict(items=view[PAGE * (idx - 1) : PAGE * idx], size=PAGE, total=len(view), page=idx)


def handle(service, project, proof, routes, body, op):
    if proof["stamp"] != body.get("stamp"):
        raise ValueError("取数核验摘要已变化，请返回原行重新核实")
    data, rows = evidence(service, project, proof, routes, body.get("target"))
    if op == "traceMoves":
        return page(data, rows, body)
    if op == "traceOrder":
        if body.get("comparison") != data["comparison"]:
            raise ValueError("请先按最新证据重新核实两轮逐笔对照")
        from .quality_questions import advise

        return advise(data)
    if body.get("confirmed") is not True or body.get("comparison") != data["comparison"]:
        raise ValueError("请先重新核实两轮逐笔对照与内部导出范围")
    from .quality_member_file import workbook

    return workbook(proof, data, rows)
