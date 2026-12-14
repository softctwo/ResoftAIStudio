"""Interpret observations as questions to investigate. Local ranking never receives customer data."""

from __future__ import annotations
import json
from . import delta_store, local_model
from .delta_review import CAUSES
from .reconciliation import TIPS


def _fields(facts):
    return {
        c["field"].casefold().strip()
        for row in facts["items"]
        for c in row.get("changes", [])
        if c["field"].strip()
    }


def _pins(proof):
    trace = proof.get("mapTrace")
    if not trace:
        return {}
    return {
        (trace["config"]["scene"], x["mapping"]["id"]): x["mapping"]["fingerprint"] for x in trace["items"]
    }


def similar(db, project, facts, proof=None):
    run = facts["run"]
    recent = db.execute(
        """SELECT id,title,current,updated,causes FROM delta_reports
        WHERE project=? AND run<>? AND state='已验证' AND high=0 ORDER BY updated DESC,rowid DESC LIMIT 80""",
        (project, run["id"]),
    )
    marks = {c["reason"] for c in facts["cues"]} - {"一致"}
    changed = _fields(facts)
    pins = _pins(proof or {})
    items = []
    for r in recent:
        saved = delta_store.packet(db, r["id"], r["current"])
        other = saved["facts"]
        if other["run"]["demo"] != run["demo"] or other["run"]["grain"] != run["grain"]:
            continue
        common = marks.intersection(c["reason"] for c in other["cues"])
        if "同口径质量命中" in common:

            def signatures(run):
                return {
                    (r["left"]["check"], r["left"]["field"], r["left"]["arg"])
                    for r in run.get("quality", {}).get("rules", [])
                }

            if not signatures(run).intersection(signatures(other["run"])):
                common.remove("同口径质量命中")
        if not common:
            continue
        field = (
            bool(run["value"]["left"])
            and not run.get("matrix")
            and not other["run"].get("matrix")
            and other["run"]["value"] == run["value"]
        )
        common_fields = len(changed & _fields(other))
        previous = _pins(saved["proof"])
        overlap = pins.keys() & previous.keys()
        matched = sum(pins[k] == previous[k] for k in overlap)
        drift = len(overlap) - matched
        plan = saved["proof"]["form"]
        items.append(
            dict(
                id=r["id"],
                title=r["title"],
                revision=r["current"],
                causes=json.loads(r["causes"]),
                reasons=sorted(common),
                field=field,
                commonFields=common_fields,
                definitions=matched,
                changed=drift,
                action=plan["action"],
                retest=plan["retest"],
                control=plan["control"],
            )
        )
    return sorted(
        items,
        key=lambda v: (v["definitions"], v["changed"], v["commonFields"], v["field"], len(v["reasons"])),
        reverse=True,
    )[:5]


def rank(facts, proof, prior, model):
    tips = proof["suggestions"]
    names = [r["name"] for r in tips]
    warnings = []
    mode = "规则研判"
    grounded = []
    signals = proof.get("fieldTrace", {}).get("signals", {})
    if signals.get("核实规则适用性"):
        grounded.append("统计口径差异")
    if signals.get("调前与报送不一致"):
        grounded.append("人工调整")
    replay = proof.get("replayTrace")
    same = False
    reproduced = 0
    if replay:
        n = replay["counts"]
        reproduced = n.get("关联版本吻合基准", 0) + n.get("关联版本吻合本次", 0)
        same = n.get("两版无变化", 0) == len(replay["results"]) and not replay["skipped"]
        if reproduced:
            warnings.append(
                f"同一快照下有 {reproduced} 处分别重现两侧取值。请核对当期运行版本、发布记录及独立应报值。"
            )
        elif same:
            warnings.append(
                "两版在已回放字段上的输出一致。请排查快照差异、后续装载及手工变动，其他时点或字段需另行查证。"
            )
        else:
            warnings.append("按此次输入尚未同时复现两侧取值，不能据此确定程序或历史报送有误。")
    if reproduced or (proof.get("mapTrace", {}).get("changed") and not same):
        grounded.append("日期或版本差异")
    for hint, stage in [
        ("台账有值而本次为空", "手工台账缺口"),
        ("源值偏离", "源数据质量"),
        ("加工后偏离", "系统加工逻辑"),
        ("装载后偏离", "系统加工逻辑"),
        ("加工产出偏离", "系统加工逻辑"),
    ]:
        if signals.get(hint) and stage not in grounded:
            grounded.append(stage)
    trial = proof.get("trialTrace")
    if trial:
        c = trial["counts"]
        component = trial.get("component", {})
        out = c["outsideChanged"] + c["unverifiedChanged"]
        other = component.get("otherMembersChanged", 0)
        cancelled = component.get("offsetGroups", 0)
        warnings.append(
            f"取数试算核实 {c['verified']} 笔。消除偏离 {c['fixed']}，新增偏离 {c['regressed']}，未获验证的变动 {out}。"
            + trial["advice"]
            + "。"
        )
        if cancelled or other:
            warnings.append(
                f"正负变化相抵 {cancelled} 组，选中业务键以外的原行变动 {other} 行。请核实来源明细与覆盖范围。"
            )
        if (
            c["fixed"]
            and not any([c["regressed"], c["still"], out, other, cancelled, trial["skipped"]])
            and c["verified"] == len(trial["rows"])
            and "系统加工逻辑" not in grounded
        ):
            grounded.append("系统加工逻辑")
    grounded = [k for k in grounded if k in names]
    if model and len(names) > 1:
        counts = proof["math"]["counts"]
        safe = dict(
            候选环节=names,
            粒度=facts["run"]["grain"],
            现象=[c for c in facts["cues"] if c["reason"] in TIPS],
            统计=counts,
        )
        # Send fixed categories and counts, never project columns, aliases, source values or quotes.
        if facts["run"].get("quality"):
            from .delta_quality import aggregate

            safe["双侧质量命中"] = aggregate(facts)
        if proof.get("mapTrace"):
            t = proof["mapTrace"]
            safe["映射核对"] = dict(
                已核列数=len(t["items"]),
                与访谈一致=t["matched"],
                定义变化=t["changed"],
                结构已通过=t["ready"],
                涉及关联=sum(bool(i["mapping"]["join"]) for i in t["items"]),
                涉及码表=sum(bool(i["mapping"]["dictionary"]) for i in t["items"]),
            )
        if trial:
            safe["取数试算"] = dict(
                可核实=c["verified"],
                消除偏离=c["fixed"],
                保持相符=c["held"],
                新增偏离=c["regressed"],
                仍有偏离=c["still"],
                选外变动=c["outsideChanged"],
                缺证变动=c["unverifiedChanged"],
                其他调查项=trial["skipped"],
                正负相抵=cancelled,
                其他原行变动=other,
            )
        if replay:
            safe["同源回放"] = dict(
                版本数=len(replay["editions"]),
                可核实=replay["ready"],
                分项=replay["counts"],
                未覆盖=replay["skipped"],
            )
        if proof.get("fieldTrace"):
            t = proof["fieldTrace"]
            safe["字段底稿"] = dict(偏离侧=t["counts"], 线索=t["signals"])
        try:
            selected = local_model._generate(
                "你在拟定监管实施核查顺序。仅选择一个值得优先查证的环节，有直接观察到的变化时优先查变化环节，再核实其他可能性。不得猜测动机或认定责任。",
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
    if grounded:
        # A documented change always remains visible ahead of generic hypotheses.
        tips = sorted(
            tips, key=lambda x: grounded.index(x["name"]) if x["name"] in grounded else len(grounded)
        )
        warnings.append("根据已核材料优先查证" + "、".join(grounded) + "，其余方向按候选顺序排查。")
        if mode != "规则研判":
            mode += " · 证据优先"
    counts = proof["math"]["counts"]
    if proof.get("mapTrace", {}).get("changed") and not (same or reproduced):
        warnings.append("工作簿取数定义有变化，先核实本次和基准采用的实际作业版本。")
    if proof.get("fieldTrace") and not proof["fieldTrace"]["coverage"]["full"]:
        warnings.append("字段底稿只覆盖部分调查事项，不能将已核实的线索推至其他业务键。")
    if counts["matched"] != counts["rows"] and facts["run"]["value"]["left"]:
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
