"""Evidence requests for paired source records. Local ranking sees only category counts."""

from __future__ import annotations

from . import local_model

ACTIONS = {
    "同键换源": (
        "源系统负责人",
        "核实两路的流水键是否有相同业务含义，切换日和过滤条件是否一致。",
        "迁移对应表、切换审批、重叠期去重规则、两侧原始流水",
    ),
    "仅上轮": (
        "取数实施岗",
        "追查该流水是否转入其他客户或范围，核实本轮是否到数、被过滤或发生冲销。",
        "批次到数记录、业务归属、冲销凭据、本轮选外明细",
    ),
    "仅本轮": (
        "源系统负责人",
        "确认新出现的流水是新增业务、补录、迟到数据还是业务键变更。",
        "业务日期、入账时点、前后键对应、补录台账与审批",
    ),
    "贡献变化": (
        "业务核算岗",
        "按同一流水的账载金额复核单位、加减方向、还款冲正或账后调整。",
        "两轮原始借据、总账或分户账、调整前后凭证与授权",
    ),
    "原文变化": (
        "接口实施岗",
        "核实前导零、精度和格式。折算结果相同也应确认下游接口可接受。",
        "接口字段定义、原文、格式校验结果",
    ),
}


def checklist(counts):
    return [
        dict(category=name, count=counts[name], owner=owner, action=action, sources=sources)
        for name, (owner, action, sources) in ACTIONS.items()
        if counts.get(name)
    ]


def advise(report):
    order = checklist(report["counts"])
    mode = "按证据类型排序"
    warning = ""
    if len(order) > 1:
        allowed = {t["category"]: t["count"] for t in order}
        try:
            first = local_model._generate(
                "你是监管送测核验助理。只从已有变动类别中选择一项优先核实。优先核对数据归属、范围和来源变化，避免推断动机和责任。",
                {"各类核对项数": allowed},
                {"first": {"type": "string", "enum": list(allowed)}},
                48,
            )["first"]
            if not isinstance(first, str) or first not in allowed:
                raise ValueError("超出可选范围")
            order.sort(key=lambda t: t["category"] != first)
            mode = local_model.status()["model"] + " · 本机排序"
        except (KeyError, ValueError, TypeError):
            warning = "本机模型没有给出有效次序，保留按证据类型排列的清单。"
    return dict(mode=mode, items=order, warning=warning, comparison=report["comparison"])
