"""Choose unanswered field questions from a verified, current outline, without copying a peer's answer."""

from __future__ import annotations

from . import brief_examples, brief_inventory, brief_questions

GAPS = {
    "gap": "全部加工空缺",
    "example": "加工空缺 · 有参照",
    "multiple": "加工空缺 · 同定义多种取法",
    "different": "加工空缺 · 目标定义待核",
    "alone": "加工空缺 · 暂无参照",
}
TAGS = {
    "keyFields": "业务键",
    "amountFields": "金额与精度",
    "ledgerFields": "台账与调整",
    "dateFields": "时点",
    "domainFields": "值域",
    "conditional": "条件必填",
}
MODES = GAPS | TAGS


def index(db, project, mode):
    if mode not in GAPS:
        return None
    data = brief_inventory.survey(db, project)
    brief_examples.annotate(data)
    return data.version, {
        (r["scene"], r["id"]): r
        for group in data.fields.values()
        for r in group
        if not r["defect"] and not r["rule"]
    }


def select(packet, mode, indexed):
    """No answer text, original logic, source names or other scenes in the returned projection."""
    selected = {}
    src = packet["source"]
    for c in packet["cards"]:
        key = c["keyId"]
        if (
            c["kind"] != brief_questions.FIELD
            or c.get("defect")
            or packet["answers"].get(key, {}).get("resolved")
        ):
            continue
        extra = ""
        if mode in TAGS:
            reason = TAGS[mode]
            if reason not in c["tags"]:
                continue
        else:
            version, gaps = indexed
            r = gaps.get((src.get("scene"), c.get("fieldId")))
            if src["version"] != version or not r or r["line"] != c["row"] or r["field"] != c["field"]:
                continue
            ref = r.get("consult", {})
            reason = ref.get("state", "暂无参照")
            if (
                mode == "example"
                and not ref
                or mode == "multiple"
                and reason != brief_examples.MULTI
                or mode == "different"
                and reason not in (brief_examples.DIFFERENT, brief_examples.INCOMPLETE)
                or mode == "alone"
                and ref
            ):
                continue
            prompt = ref.get("question", "")
            if prompt and prompt not in c["sample"]:
                extra = prompt
        selected[key] = dict(
            role=c["role"], field=c["field"], label=c["label"], reason=reason, line=c["row"], extra=extra
        )
    return selected


def narrow(scope, entries):
    if "selected" not in scope:
        return {}
    return dict(selected={k: scope["selected"][k] for keys in entries.values() for k in keys})
