"""Run controlled counterexamples against a pinned, independently specified acceptance workbook."""

from __future__ import annotations

from collections import Counter
from itertools import chain
from . import mapping_excel, standard_spec as spec, standards, trial_compute, trial_variants as variants
from .trial_report import render, page

SUPPLEMENT = {"trialSupplement", "trialSupplementFile"}
OPS = {"trialProbe", "trialProbeFile"} | SUPPLEMENT
SIZE = 24
HIT = "样例检出"
GAP = "未检出"
BLOCK = "联调拦截"


def detail(case, actual, design):
    def summary(record):
        problems = record["issues"]
        return record["actual"] + "".join(" · " + p["field"] + " " + p["reason"] for p in problems[:3])

    fields = actual["wrong"]
    name = where = ""
    observed = summary(actual)
    expected = case["expect"]
    if expected == "拦截":
        expected += " · " + case["field"] + " " + case["reason"]
    if fields:
        col = fields[0]
        name = design.plan.fields[col].target
        where = mapping_excel._label(4 + int(case["id"][1:])) + str(col + 3)
        expected += " · " + render(case["values"][col])
        observed += " · " + render(actual["values"][col])
    return dict(
        id=case["id"],
        problem=actual["issue"],
        name=name,
        position=where,
        expected=expected,
        actual=observed,
        more=max(0, len(fields) - 1),
    )


def exercise(root, design, impact, packet, seq, variant):
    result = trial_compute.evaluate(root, variant.apply(design), impact, packet["data"])
    blocked = result["problems"]
    evidence = []
    ids = []
    if blocked:
        state = BLOCK
        reason = "、".join(dict.fromkeys(f"{p['table']} {p['id']} · {p['reason']}" for p in blocked[:3]))
    else:
        state = GAP
        reason = "本轮独立预期未发现差异。也可能该改动在当前口径下等价，请先核实再补例。"
        for case, item in zip(packet["data"]["cases"], result["items"], strict=True):
            if item["issue"]:
                ids.append(item["id"])
                if len(evidence) < 3:
                    evidence.append(detail(case, item, design))
        if ids:
            state = HIT
            reason = f"共 {len(ids)} 笔与独立预期不符。列出前 3 笔，每笔显示首个差异字段或处置差别。"
    return dict(
        number=seq,
        group=variant.group,
        subject=variant.subject,
        title=variant.title,
        target=variant.target,
        change=variant.detail,
        action=variant.action,
        refs=variant.refs,
        state=state,
        reason=reason,
        ids=ids,
        evidence=evidence,
    )


def workbook(h, check):
    totals = check["counts"]
    meta = [
        ["适用场景", check["table"], "演练数据" if h["demo"] else "本项目内部"],
        [
            "使用限制",
            "临时副本，仅检查已选变体",
            "未检出可能来自口径等价。联调拦截单独统计。不改变验算结论，不据此批准 Mapping。",
        ],
        ["基准", f"第 {h['number']} 轮 · 已复现", f"{check['date']} · {h['stats']['total']} 笔独立预期"],
        [
            "检查范围",
            check["target"] or "全部方向",
            f"第 {check['page']} 页，本页 {len(check['items'])} 项，所选范围共 {check['total']} 项",
        ],
        ["本页", f"样例检出 {totals['hit']} 项", f"未检出 {totals['gap']} 项，联调拦截 {totals['block']} 项"],
        ["验算记录", h["id"], h["digest"]],
        ["检查摘要", "SHA-256", check["token"]],
    ]
    planned = []
    examples = []
    for item in check["items"]:
        n = str(item["number"])
        planned.append(
            [
                n,
                item["state"],
                item["group"],
                item["subject"],
                item["title"],
                item["change"],
                item["reason"],
                "、".join(item["ids"]),
                "、".join("P" + str(x) for x in item["refs"]),
                item["action"],
                "",
                "",
            ]
        )
        for v in item["evidence"]:
            examples.append(
                [
                    n,
                    v["id"],
                    v["problem"],
                    v["name"],
                    v["position"],
                    v["expected"],
                    v["actual"],
                    str(v["more"]),
                ]
            )
    pages = [
        page("复核说明", [18, 44, 88], ["检查依据", "摘要", "说明"], meta),
        page(
            "补测清单",
            [10, 15, 12, 25, 26, 50, 56, 34, 17, 62, 18, 40],
            [
                "序号",
                "本轮结果",
                "方向",
                "核查对象",
                "模拟错误",
                "变更",
                "判断依据",
                "样例编号",
                "访谈段落",
                "建议",
                "负责人",
                "补测记录",
            ],
            planned,
        ),
        page(
            "检出证据",
            [12, 12, 34, 20, 15, 40, 44, 20],
            ["序号", "样例", "差异", "首个字段", "预期格", "独立预期", "模拟结果", "其他差异字段数"],
            examples,
        ),
        page("原话索引", [12, 110], ["段落", "摘录"], [[k, v] for k, v in check["quotes"].items()]),
    ]
    raw = mapping_excel.write_workbook(pages)
    return standards.download(raw, "RegPilot-Probes-" + h["series"][:8] + f"-N{h['number']}-P{check['page']}")


def check(root, design, impact, analysis, packet, h, body):
    day = packet["data"]["date"]
    target = body.get("target", "")
    number = body.get("page", 1)
    if not isinstance(target, str) or target and target not in {f.target for f in design.plan.fields}:
        raise ValueError("请选择本次验算的目标字段")
    choices = [
        p
        for p in chain(
            variants.population(design, day, analysis),
            variants.relations(design, impact),
            variants.field_changes(design, impact, day),
        )
        if not target or p.target == target
    ]
    total = len(choices)
    pages = max(1, (total + SIZE - 1) // SIZE)
    if type(number) is not int or not 1 <= number <= pages:
        raise ValueError("请选择有效检查页")
    baseline = trial_compute.evaluate(root, design, impact, packet["data"])
    if baseline != packet["result"] or baseline["stats"]["status"] != "通过":
        raise ValueError("无法按原输入复现通过结果，请重新验算并核实差异")
    start = (number - 1) * SIZE
    items = [
        exercise(root, design, impact, packet, i, v)
        for i, v in enumerate(choices[start : start + SIZE], start + 1)
    ]
    groups = Counter(p["state"] for p in items)
    refs = sorted({r for p in items for r in p["refs"] if 1 <= r <= len(analysis["lines"])})
    result = dict(
        table=packet["schema"]["target"]["table"],
        date=day,
        total=total,
        page=number,
        pages=pages,
        target=target,
        items=items,
        counts=dict(hit=groups[HIT], gap=groups[GAP], block=groups[BLOCK]),
        quotes={"P" + str(r): analysis["lines"][r - 1] for r in refs},
    )
    result["token"] = spec.digest(["trial-probes-1", h["digest"], result])
    if body["op"] in SUPPLEMENT:
        from . import trial_supplement

        if body.get("probeToken") != result["token"]:
            raise ValueError("检查范围或结果已变化，请重新检查样例")
        return trial_supplement.prepare(root, design, packet, body, choices, result)
    if body["op"] == "trialProbeFile":
        if result["token"] != body.get("token"):
            raise ValueError("检查结果已变化，请重新预览")
        return workbook(h, result)
    return result
