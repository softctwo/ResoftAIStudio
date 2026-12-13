"""Review explicit interview predicates, previous configuration and contrary examples."""

from __future__ import annotations
import re
from . import predicate_audit as compare, standard_spec, mapping_excel, standards
from .workbench import checked

CHANNELS = ("补访纪要", "需求变更单", "业务书面确认", "上游取数协议")
HEADING = re.compile(r"^\s*(取数过滤|过滤条件|筛选条件|补访过滤条件)\s*[:：]\s*(.*)$")
UNFILTERED = {"全部", "全量", "全量取数", "不筛选", "不限制", "无过滤条件", "不设过滤条件"}


def statements(a):
    for i, line in enumerate(a["lines"], 1):
        match = HEADING.fullmatch(line)
        if match:
            value = match[2].strip().rstrip("。；;").strip()
            yield dict(fromText=True, line=i, label="P" + str(i) + " · " + match[1], text=value)
    prior = a["target"]["predicate"]
    if a["source"].get("scene"):
        yield dict(
            fromText=False, line=0, label=f"工作簿 V{a['source']['version']}", text=prior or "全量取数"
        )


def context(a, plan):
    field = checked(plan.get("predicate", ""), 1200)
    full = plan.get("allRows") is True
    table = (a["origin"] or {}).get("table", "")
    names = {c.get("physical", c["field"]).casefold() for c in a["columns"] if c.get("table", table) == table}
    return dict(value=field, full=full, table=table, names=names)


def parse(a, plan):
    evidence = plan.get("boundary")
    if not evidence:
        return {}
    if not isinstance(evidence, dict):
        raise ValueError("请按核对结果记录取数范围依据")
    reference = checked(evidence.get("reference", ""), 120)
    reason = checked(evidence.get("reason", ""), 500)
    channel = checked(evidence.get("channel", ""), 32)
    stamp = checked(evidence.get("stamp", ""), 64)
    if (
        channel not in CHANNELS
        or not (reference + reason).isprintable()
        or len(reference) < 2
        or len(reason) < 8
        or evidence.get("confirmed") is not True
    ):
        raise ValueError("请确认取数范围变化，选择依据并填写编号和至少 8 字的处理说明")
    if stamp != fingerprint(a, plan):
        raise ValueError("原话或筛选条件变化，请重新核对本次取数范围")
    return dict(stamp=stamp, channel=channel, reference=reference, reason=reason, confirmed=True)


def fingerprint(a, plan):
    return standard_spec.digest(
        ["bound-v1", a["stamp"], plan["predicate"], plan["allRows"], plan.get("topics", {})]
    )


def inspect(a, plan):
    c = context(a, plan)
    raw, all_rows, table = c["value"], c["full"], c["table"]
    day = a["source"]["day"]
    proposed = None
    alerts = []
    blocked = []
    hints = []
    requested = list(statements(a))
    count = sum(i["fromText"] for i in requested)
    if len(requested) > 10:
        alerts.append(
            f"共有 {len(requested)} 份筛选依据，列出前 9 份和最后一份。请梳理后以补访材料确认生效范围。"
        )
        requested = requested[:9] + requested[-1:]
    if bool(raw) == all_rows:
        blocked.append("请填写过滤条件，或确认全部记录纳入。")
    else:
        try:
            proposed = compare.Filter(raw, table)
        except ValueError as exc:
            blocked.append("待审条件未能解析 · " + str(exc))
    records = []
    if proposed:
        own = compare.audit(proposed, proposed, day)
        if not own["possible"]:
            blocked.append("待审条件互斥，任意报告日都不会产出主表记录。请核实字段 " + "、".join(own["dead"]))
        elif own["emptyDate"]:
            alerts.append(
                f"报告日 {own['emptyDate']} 存在互斥条件，{'、'.join(own['dead'])} 无法同时满足。请核实适用期。"
            )
        missing = [n for k, n in proposed.names.items() if k not in c["names"]]
        if missing:
            alerts.append("待审条件引用未在当前访谈主表登记的列 · " + "、".join(missing[:8]))
    if not count:
        hints.append("未找到以「过滤条件」等标题明确记录的表达式，请依据业务范围核实纳入、排除和时点。")
    for src in requested:
        val = src["text"]
        try:
            if not val:
                raise ValueError("没有填写范围")
            before = compare.Filter("" if val in UNFILTERED else val, table)
        except ValueError as exc:
            records.append(src | dict(state="人工解释", examples=[], note=str(exc)))
            alerts.append(src["label"] + " 无法直接执行，请按原文确认取数口径。")
            continue
        src["expression"] = before.raw
        if not proposed:
            records.append(src | dict(state="待核对", examples=[], note="先补齐待审条件"))
            continue
        result = compare.audit(before, proposed, day)
        note = ""
        if not result["baselinePossible"]:
            note = "该依据的条件互相矛盾，不会产生记录。"
            alerts.append(src["label"] + " 本身包含互斥条件，请确认有效要求。")
        elif result["examples"]:
            if src["fromText"]:
                alerts.append(src["label"] + " 与当前取数不一致 · " + result["state"])
            else:
                hints.append(src["label"] + " 与新设计相比有差异，核实变更生效日期及历史重跑范围。")
        absent = [v for k, v in before.names.items() if k not in c["names"]]
        if absent:
            note += "参照字段未在本次主表登记 · " + "、".join(absent[:8])
        records.append(src | result | dict(note=note))
    if count > 1:
        hints.append(f"检测到 {count} 段取数条件，已分别对照。段落顺序不决定生效先后。")
    if (
        proposed
        and proposed.period
        and not any(r.get("fromText") and r.get("state") == "条件等价" for r in records)
    ):
        hints.append("已使用动态报告日。核实业务日期、入账日期与批次日期的选取。")
    reasons = list(dict.fromkeys(alerts))
    stamp = fingerprint(a, plan)
    evidence = parse(a, plan)
    return dict(
        stamp=stamp,
        day=day,
        raw=raw,
        full=all_rows,
        table=table,
        records=records,
        explicit=count,
        blocks=blocked,
        alerts=reasons,
        hints=hints,
        evidence=evidence,
        required=bool(reasons),
        resolved=not blocked and (not reasons or bool(evidence)),
        cases=sum(len(r["examples"]) for r in records),
    )


def apply(analysis, plan, impact, submit=False, legacy=False):
    result = inspect(analysis, plan)
    if submit and impact["summary"]["ready"]:
        if result["blocks"]:
            raise ValueError(result["blocks"][0])
        if not result["resolved"]:
            raise ValueError("筛选口径存在未核实的变化，请返回业务口径逐项核对，或退回补证")
    if legacy:
        return
    impact["boundary"] = result
    if result["alerts"] or result["blocks"]:
        impact["risk"].append(
            "取数范围有需复核事项 · " + ("已有补充依据" if result["resolved"] else "待核实")
        )
    impact["proof"] = standard_spec.digest([impact["proof"], result])


def summary(result):
    if not result:
        return ""
    if result["blocks"]:
        return "待修正范围"
    if result["alerts"]:
        return "已补充说明" if result["resolved"] else "待确认差异"
    if result["cases"]:
        return "原版范围有变"
    return "明确条件等价" if result["explicit"] else "未提供明确条件"


def description(result):
    if not result:
        return ""
    evidence = result["evidence"]
    ref = "　" + evidence["channel"] + " " + evidence["reference"] if evidence else ""
    return f"{summary(result)} · {result['explicit']} 段明确条件，{result['cases']} 个差异反例" + ref


def sheets(result):
    rows = [["来源", "纪要或原版条件", "待审条件", "比对结果", "核对说明"]]
    examples = [["来源", "反例", "测试报告日", "参照", "待审", "主表字段", "构造值", "取值说明", "导致差异"]]
    for r in result["records"]:
        rows.append(
            [
                r["label"],
                r["text"],
                result["raw"] or ("全量取数" if result["full"] else "未确认"),
                r["state"],
                r["note"],
            ]
        )
        for s in r["examples"]:
            for item in s["values"]:
                examples.append(
                    [
                        r["label"],
                        s["kind"],
                        s["day"],
                        "纳入" if s["was"] else "不纳入",
                        "纳入" if s["now"] else "不纳入",
                        item["field"],
                        "【空】" if item["value"] is None else item["value"],
                        "清单外的任意非空文本" if item["other"] else "合成值",
                        "是" if item["decisive"] else "否",
                    ]
                )
    return [
        dict(name="范围条件对照", headerRow=1, freeze="B2", widths=[24, 51, 51, 18, 55], rows=rows),
        dict(
            name="范围反例",
            headerRow=1,
            freeze="D2",
            widths=[21, 15, 18, 14, 14, 32, 43, 29, 13],
            rows=examples,
        ),
    ]


def export(result):
    rows = [
        ["项目内核对项", "说明"],
        ["核对结论", description(result)],
        ["参照日", result["day"]],
        ["主表", result["table"]],
        ["待审条件", result["raw"] or ("全量取数" if result["full"] else "未确认")],
        ["校验标识", result["stamp"]],
        [
            "构造说明",
            "仅比较明确的文本筛选表达式，按联调规则将源表空字段作为空值。反例未核实业务可达性、源列类型和码表，请核对真实授权材料。",
        ],
    ]
    for k, label in (("blocks", "待修正"), ("alerts", "待确认"), ("hints", "核实建议")):
        rows.extend([label, x] for x in result[k])
    if result["evidence"]:
        rows.append(["核实依据", result["evidence"]["reason"]])
    return standards.download(
        mapping_excel.write_workbook(
            [dict(name="业务范围核实", rows=rows, headerRow=1, freeze="B2", widths=[22, 98]), *sheets(result)]
        ),
        "RegPilot-Scope-Review",
    )
