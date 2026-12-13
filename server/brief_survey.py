"""A cross-scene agenda can open independent blank packets, never apply a Mapping."""

from __future__ import annotations
from collections import Counter
from . import (
    brief_inventory as inv,
    brief_examples,
    brief_questions,
    briefings,
    local_model,
    meeting_context,
    standard_spec,
    standards,
)
from .workbench import checked
from .reconciliation import required

BATCH = 30
FIELDS = 1500
PEERS = 120
LABELS = [
    inv.FIELD,
    inv.DEFINITION,
    inv.SOURCE,
    inv.RULE,
    inv.MANUAL,
    inv.GAP,
    inv.KEY,
    inv.MONEY,
    inv.TYPE,
    inv.LOGIC,
]


def lead(data, model):
    counts = Counter(f for t in data.topics.values() for f in t["flags"] if f in LABELS)
    choices = [f for f in LABELS if counts[f]]
    if not choices:
        return None
    chosen = choices[0]
    mode = "按核名、定义和来源风险排序"
    if model and len(choices) > 1:
        try:
            # No filenames, table or column names, source formulas, owners, or answers.
            result = local_model._generate(
                "在现有取数工作簿中选择最应跨场景访谈核实的一类议题。仅选择现有分类。",
                {
                    "场景数": data.stats["scenes"],
                    "字段位置": data.stats["fields"],
                    "同名且设置不同的组数": data.stats["contrasts"],
                    "议题数": dict(counts),
                },
                {"focus": {"type": "string", "enum": choices}},
                48,
            )
            if result.get("focus") not in choices:
                raise ValueError
            chosen = result["focus"]
            mode = local_model.status()["model"] + " · 仅使用分类计数"
        except (ValueError, KeyError, AttributeError, TypeError):
            mode = "模型未选定有效分类，按风险排序"
    return dict(flag=chosen, mode=mode, count=counts[chosen], question=inv.GUIDE[chosen])


def overview(data, model):
    topics = [
        t
        | dict(
            scenes=[x["scene"] for x in data.fields[tid]],
            gaps=[x["scene"] for x in data.fields[tid] if inv.GAP in x["flags"]],
        )
        for tid, t in data.topics.items()
    ]
    topics.sort(key=lambda t: (not t["distinct"], not t["first"], -t["count"], t["name"], t["id"]))
    rows = sorted(
        data.scenes.values(), key=lambda s: (s["state"] != "未安排", -s["contrasts"], -s["urgent"], s["line"])
    )
    return dict(
        version=data.version,
        stamp=data.stamp,
        stats=data.stats,
        scenes=rows,
        topics=topics,
        limits=dict(scenes=BATCH, fields=FIELDS),
        issues=data.book.issues[:20],
        lead=lead(data, model),
    )


def peers(data, body):
    tid = required(body.get("topic"), 24)
    offset = body.get("offset", 0)
    if tid not in data.fields or type(offset) is not int or offset < 0 or offset >= len(data.fields[tid]):
        raise ValueError("请刷新后选择有效的字段议题")
    fields = data.fields[tid]
    # Both identifiers remain stable when the tester filters or changes page.
    section = body.get("section", "")
    allowed = {"", "待补", "参照"} | {r["exampleId"] for r in fields if "exampleId" in r}
    allowed.update(data.topics[tid].get("consult", {}).get("states", {}))
    if not isinstance(section, str) or section not in allowed:
        raise ValueError("请核对参照范围")
    groups = {}
    value = []
    total = 0
    for row in fields:
        config = groups.setdefault(row["_config"], len(groups) + 1)
        if section and not (
            (section == "参照" and row.get("exampleId"))
            or (section == "待补" and row.get("consult"))
            or row.get("exampleId") == section
            or row.get("consult", {}).get("state") == section
        ):
            continue
        if offset <= total < offset + PEERS:
            item = {k: v for k, v in row.items() if not k.startswith("_")}
            value.append(item | dict(config=config))
        total += 1
    if not value:
        raise ValueError("没有匹配记录，请刷新议题")
    return dict(items=value, total=total, offset=offset, section=section)


def selected(data, body):
    ids = body.get("scenes")
    if (
        not isinstance(ids, list)
        or not ids
        or not all(isinstance(k, str) and k in data.scenes for k in ids)
        or len(ids) != len(set(ids))
    ):
        raise ValueError("请核对取数场景，不可重复选择")
    return ids


# Role questionnaires may leave the project. These hints are a closed set of
# prompts, never a peer's table/field names, business data, or decisions.
HINTS = {
    inv.DEFINITION: "给出本场类型、是否必填和唯一性的正反例",
    inv.SOURCE: "举例说明本场选用该来源的条件及切换边界",
    inv.RULE: "同一业务事实在本场如何加工，写出独立预期和例外",
    inv.LABEL: "同名是否同义，请用一笔反例区分",
}


def prompts(data, ids):
    active = set(ids)
    guide = {}
    for tid, topic in data.topics.items():
        flags = topic["flags"]
        hints = [v for k, v in HINTS.items() if k in flags]
        if not hints:
            continue
        if inv.MONEY in flags:
            hints.append("列出原始单位、换算顺序、舍入时点和预期值")
        for row in data.fields[tid]:
            if row["scene"] in active and not row["defect"]:
                consult = row.get("consult", {}).get("question", "")
                guide[row["scene"], row["id"]] = "。".join(hints) + "。" + consult
    return guide


def with_prompts(packet, guide, sid):
    for c in packet["cards"]:
        hint = guide.get((sid, c.get("fieldId")))
        if hint:
            c["sample"] += "。分场核对：" + hint
            c["tags"].append("分场核对")
    packet["tag"] = standard_spec.digest([packet["stamp"], packet["cards"]])


def generate(db, data, day, person, body):
    owner = required(body.get("owner"), 40, "请填写本次业务确认人")
    ids = selected(data, body)
    rows = [data.scenes[k] for k in ids]
    if len(rows) > BATCH or sum(s["total"] for s in rows) > FIELDS:
        raise ValueError(f"每次最多建 {BATCH} 个场景、{FIELDS:,} 个字段的提纲，请按主题分组")
    if not all(s["state"] == "未安排" for s in rows):
        raise ValueError("已有访谈、已有提纲或标识需核实的场景不能批量新建，请回到原记录")
    guide = prompts(data, ids)
    packets = []
    entries = []
    roles = Counter()
    for s in rows:
        label = s["name"] or s["table"] or s["target"]
        title = (s["id"] + " · " + label + (" / " + s["scene"] if s["scene"] != label else ""))[:100].strip()
        info = dict(scene=s["id"], version=data.version, title=title, owner=owner, day=day, text="")
        ctx = meeting_context.build(
            db, data.project, info, preparing=True, preview_book=(data.version, data.raw), prepared=data.book
        )
        packet = brief_questions.compose(ctx)
        with_prompts(packet, guide, s["id"])
        if packet["defects"] != s["defects"]:
            raise ValueError("核名范围已变化，请重新盘点")
        packets.append(packet)
        cards = packet["cards"]
        roles.update(c["role"] for c in cards)
        entries.append(
            dict(
                id=s["id"],
                title=title,
                tag=packet["tag"],
                questions=len(cards),
                defects=s["defects"],
                hints=sum("分场核对" in c["tags"] for c in cards),
            )
        )
    plan = dict(
        owner=owner,
        day=day,
        version=data.version,
        entries=entries,
        roles=dict(roles),
        total=sum(roles.values()),
        defects=sum(e["defects"] for e in entries),
    )
    token = standard_spec.digest([data.stamp, plan])
    if body["op"] == "briefPlan":
        return plan | dict(token=token)
    standards.confirm(body, token)
    created = []
    for s, packet in zip(rows, packets):
        pack = packet | dict(answers={}, change=dict(survey=data.stamp, plan=token, scene=s["id"]))
        result = briefings.save(db, data.project, person, body, pack, "统筹建档")
        created.append(result["record"] | dict(scene=s["id"]))
    return dict(items=created, total=plan["total"])


def handle(db, project, person, body):
    op = body["op"]
    day = meeting_context.date(body.get("day")) if op in ("briefPlan", "briefPlanSave") else "2000-01-01"
    data = inv.survey(db, project, day)
    brief_examples.annotate(data)
    if op == "briefSurvey":
        return overview(data, body.get("model") is True)
    if checked(body.get("stamp"), 64) != data.stamp:
        raise ValueError("工作簿、提纲或访谈已有变化，请重新盘点")
    if op == "briefPeers":
        return peers(data, body)
    if op == "briefSurveySheet":
        from . import brief_inventory_sheet

        ids = selected(data, body) if "scenes" in body else list(data.scenes)
        return brief_inventory_sheet.download(data, ids)
    return generate(db, data, day, person, body)
