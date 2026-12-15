"""Constrained follow-up requests over a confirmed aggregate.

Only the server-side plan supplies the view, binding, scope, groups and
predicates. A follow-up changes one aspect and is a new, independent read.
"""

from __future__ import annotations

import re

from . import mart_language as language, mart_query as query


MAX_STEPS = 4
SUPPORTED = query.PRESENCE | query.TOTALS | {"count", "badAmount"}
HELP = "每次追问只做一件事，例如“只看产品 P1”“再按产品细分”或“改看笔数”。更换范围请新建问题"


def available(plan):
    return (
        plan["operation"] in SUPPORTED
        and not plan.get("control")
        and plan.get("follow", {}).get("step", 0) < MAX_STEPS
    )


def _narrow(view, old, raw):
    proof = query._evidence(view, raw)
    if not proof.filters or proof.tagged.strip() != "的":
        raise ValueError(
            "请明确新增条件，例如“只看产品 P1 且币种为 CNY”。原筛选仍然有效"
        )
    # query.plan rechecks conflicts, types, limits and authorized agencies.
    return dict(filters=[*query.conditions(old), *proof.filters])


def _group(view, old, raw):
    s = query._replace(view, raw)
    if not re.fullmatch(r"@\d+@(?:\s*(?:和|与|、)\s*@\d+@)*", s):
        raise ValueError("请从当前视图中选择细分列，例如“再按产品和风险分类细分”")
    new = [view["columns"][int(i)] for i in re.findall(language.SLOT, s)]
    roles = query.roles(view)
    choices = {roles[k] for k in ("org", "currency", "product", "state") if k in roles}
    if not set(new) <= choices:
        raise ValueError("追问只支持按已绑定的机构、币种、产品或风险分类细分")
    if set(new) & set(old["groups"]) or len(set(new)) != len(new):
        raise ValueError("该维度已在分组中，请选择其他列")
    if any(c["field"] in new and c["operator"] == "=" for c in query.conditions(old)):
        raise ValueError("该列已按单值筛选，请按其他列细分")
    return dict(groups=[*old["groups"], *new])


def _measure(view, old, raw):
    # A short “改看已填率” can inherit a quality column, never a guessed one.
    wanted = language.spoken(raw)
    known = {
        "空值率": "nullRate",
        "空值笔数": "nullCount",
        "已填率": "filledRate",
        "已填笔数": "filledCount",
    }
    if wanted in known:
        if old["operation"] not in query.PRESENCE:
            raise ValueError("请写明要检查的字段，例如“改看风险分类已填率”")
        field, kind = old["field"], known[wanted]
    else:
        new = query.interpret(view, raw, False)
        field, kind = new["field"], new["operation"]
        if (
            kind not in SUPPORTED
            or new["groups"]
            or query.conditions(new)
            or new["limit"] != 100
        ):
            raise ValueError(HELP)
    if (field, kind) == (old["field"], old["operation"]):
        raise ValueError("本次与上一问的统计口径相同")
    return dict(operation=kind, field=field)


def change(profile, view, scope, old, question):
    if not available(old):
        raise ValueError("仅已确认的整份汇总支持连续追问，最多 4 次。请发起新查询")
    s = language.question(question)
    s = re.sub(r"^(?:请帮我|请|帮我)\s*", "", s).rstrip("？?。").strip()
    if m := re.fullmatch(r"(?:只看|只查|仅看|限定为|再筛选|再加条件)\s*(.+)", s):
        action = "追加筛选"
        update = _narrow(view, old, m[1].strip())
    elif m := re.fullmatch(
        r"(?:再|继续)?按(?:照)?\s*(.+?)\s*(?:细分|分组|拆分|分开看)", s
    ):
        action = "追加分组"
        update = _group(view, old, m[1].strip())
    elif m := re.fullmatch(r"(?:改看|换成|改查|再看)\s*(.+)", s):
        action = "切换统计"
        update = _measure(view, old, m[1].strip())
    else:
        raise ValueError(HELP)
    intent = {k: old[k] for k in ("operation", "field", "groups", "limit")}
    intent["filters"] = query.conditions(old)
    plan = query.plan(profile, view, scope, intent | update)
    if len(plan["groups"]) > 4:
        raise ValueError("含币种和报表指标在内最多支持四个分组维度")
    plan["follow"] = dict(
        step=old.get("follow", {}).get("step", 0) + 1,
        action=action,
        previous=old["summary"],
        inherited=len(intent["filters"]),
    )
    return plan
