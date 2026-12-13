"""Interpret observations as questions to investigate. Local ranking never receives customer data."""

from __future__ import annotations
import json
from . import delta_store, local_model
from .delta_review import CAUSES
from .reconciliation import TIPS


def similar(db, project, facts):
    run = facts["run"]
    recent = db.execute(
        """SELECT id,title,current,updated,causes FROM delta_reports
        WHERE project=? AND run<>? AND state='已验证' AND high=0 ORDER BY updated DESC,rowid DESC LIMIT 80""",
        (project, run["id"]),
    )
    marks = {c["reason"] for c in facts["cues"]}
    items = []
    for r in recent:
        saved = delta_store.packet(db, r["id"], r["current"])
        other = saved["facts"]
        if other["run"]["demo"] != run["demo"] or other["run"]["grain"] != run["grain"]:
            continue
        common = marks.intersection(c["reason"] for c in other["cues"])
        if not common:
            continue
        field = other["run"]["value"] == run["value"]
        plan = saved["proof"]["form"]
        items.append(
            dict(
                id=r["id"],
                title=r["title"],
                revision=r["current"],
                causes=json.loads(r["causes"]),
                reasons=sorted(common),
                field=field,
                action=plan["action"],
                retest=plan["retest"],
                control=plan["control"],
            )
        )
    return sorted(items, key=lambda v: (v["field"], len(v["reasons"])), reverse=True)[:5]


def rank(facts, proof, prior, model):
    tips = proof["suggestions"]
    names = [r["name"] for r in tips]
    warnings = []
    mode = "规则研判"
    if model and len(names) > 1:
        counts = proof["math"]["counts"]
        safe = dict(
            候选环节=names,
            粒度=facts["run"]["grain"],
            现象=[c for c in facts["cues"] if c["reason"] in TIPS],
            统计=counts,
        )
        try:
            selected = local_model._generate(
                "你在拟定监管实施核查顺序。仅选择一个值得优先查证的环节，先核实身份与取数来源。不得猜测动机或认定责任。",
                safe,
                {"first": {"type": "string", "enum": names}},
                80,
            )["first"]
            if selected not in names:
                raise ValueError("不在候选项中")
            tips = sorted(tips, key=lambda x: x["name"] != selected)
            mode = local_model.status()["model"] + " · 本地排序"
        except (ValueError, KeyError):
            warnings.append("本地模型没有返回可核实的优先级，保留证据顺序。")
    counts = proof["math"]["counts"]
    if counts["matched"] != counts["rows"]:
        warnings.append("先核对缺失与不可比记录，不能将缺失金额补成零。")
    if counts["balanced"] < counts["matched"]:
        warnings.append("仍有可比金额缺少独立复算。请先补凭据，再判断是否历史错误。")
    if counts["manual"]:
        warnings.append("核实审批人与调整依据。模型只作排序，不作合规判断。")
    checklist = [
        dict(**v, step=CAUSES[v["name"]][1], team=CAUSES[v["name"]][0], evidence=CAUSES[v["name"]][2])
        for v in tips
    ]
    return dict(mode=mode, tips=checklist, prior=prior, warnings=warnings)
