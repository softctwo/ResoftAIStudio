"""Suggest scope and follow-up actions without sending free text, field names or identifiers to a model."""

from collections import Counter
from . import local_model
from .dossier_sources import TYPES
from .dossiers import PROFILES

RECOMMENDED = {
    "联调移交": {"dictionary", "interview", "meeting", "mapping", "extract", "pg"},
    "测试交付": {"test", "compliance", "cross", "batch", "diagnosis", "rulebook", "delta", "ledger"},
    "项目验收": set(TYPES) - {"report"},
    "部署移交": {"release", "test", "batch", "compliance", "cross"},
    "专项交接": set(TYPES) - {"report"},
}
ACTIONS = {
    "policy": "重验受影响的要求并补齐签收意见",
    "dictionary": "确认最新字典版本和影响字段",
    "meeting": "逐字段复核依据，补访未决口径并确认入版",
    "rulebook": "确认发文依据、规则用例、适用期和发布状态",
    "delta": "按调查范围核实原始凭据，独立复核并逐键验证",
    "ledger": "复核补录来源、查重及材料有效期",
    "mapping": "按场景处理阻断项，重新预检工作簿",
    "interview": "跟进业务答复，记录访谈结论",
    "pg": "核实外部工程来源、版本与本地联调结论，阻断项需修正后重新执行",
    "extract": "绑定当前工作簿重新联调，核对输出行及业务键覆盖",
    "test": "复核失败规则，补齐问题记录和全量复测",
    "compliance": "确认校验口径与实际覆盖范围，复测后签收",
    "cross": "逐组回查来源贡献，核实缺失分组及金额差异",
    "batch": "确认两侧基准独立，补齐差异处置和签收",
    "diagnosis": "核对问题最新版本和归因依据，提交独立复核",
    "release": "核实发布依据、健康回执及回退安排",
}


def draft(stage, items, ledger, model):
    choices = [x for x in items if x["kind"] in RECOMMENDED[stage] and not x["sample"]]
    choices.sort(key=lambda x: (-x["updated"], x["key"]))
    actions = []

    def add(label, count, task):
        actions.append(dict(label=label, amount=count, action=task))

    if ledger["open"]:
        add("问题闭环", ledger["open"], f"核实 {ledger['high']} 项高优先级问题，确认负责人和复测计划")
    for group in PROFILES[stage]:
        if not any(x["kind"] in group for x in choices):
            add("或".join(TYPES[g] for g in group), 0, "补充本阶段可用于复核的项目成果")
    for k, n in Counter(x["kind"] for x in choices if x["blocks"] or x["warnings"]).items():
        add(TYPES[k], n, ACTIONS[k])
    mode = "按阶段和证据状态整理"
    if model and len(actions) > 1:
        board = [dict(类别=r["label"], 数量=r["amount"]) for r in actions]
        try:
            value = local_model._generate(
                "你是项目交接负责人。只从候选类别中选出当前最应优先补齐的一项，优先解决上游证据缺失和高优先级问题。数量为零代表缺少成果。",
                {"阶段": stage, "高优先级": ledger["high"], "核对事项": board},
                {"priority": {"type": "string", "enum": [x["类别"] for x in board]}},
                64,
            )["priority"]
            idx = next(n for n, x in enumerate(actions) if x["label"] == value)
            actions.insert(0, actions.pop(idx))
            mode = local_model.status()["model"] + " · 本地优先级建议"
        except (ValueError, KeyError, StopIteration):
            mode = "本地模型未给出有效结果，按阶段和证据状态整理"
    rows = [f"{x['label']}（{x['amount']}）　{x['action']}" for x in actions]
    return dict(
        mode=mode,
        selected=[r["key"] for r in choices[:200]],
        total=len(choices),
        actions=actions,
        note="\n".join(rows),
        skipped=sum(x["kind"] in RECOMMENDED[stage] and x["sample"] for x in items),
    )
