"""A field-by-field review aid. Can propose a follow-up or a revision, never certify a mapping."""

from __future__ import annotations

from collections import Counter

from . import interview_form as form, local_model, meeting_book, source_rank

TOPICS = {
    "人工调整": (
        "报送复核",
        "请保留调整前、提交时的两个值和原始数据。由谁、何时、根据哪份授权作了调整，审批和复核记录存在哪里？",
    ),
    "人工补录": (
        "业务经办",
        "请说明哪部分未进系统、台账的责任人、业务唯一键和截止日。源端补齐后如何退出补录、避免重复？",
    ),
    "答复错位": (
        "业务确认",
        "请对照题号和源字段含义复查答复是否填到了相邻字段，并给出该字段的原始样例与应报值。",
    ),
    "口径冲突": ("业务确认", "请明确最终取数和生效日，说明先前说法是否仍适用于其他范围。"),
    "复杂加工": ("数据开发", "请列明适用范围、例外处理、加工顺序和数值边界，并举一笔纳入与一笔排除样本。"),
    "多列同名": (
        "数据开发",
        "请写清系统、物理表名和字段名。跨表取值还需确认关联键、唯一性与没有匹配时的处理。",
    ),
    "来源": ("数据开发", "请确认业务事实落在哪个系统、哪张表、哪个物理字段，使用哪个报告日的快照？"),
    "字典": ("业务确认", "请给出源值到报送代码的完整对照，明确版本、空值和未匹配值如何处理。"),
    "需确认": ("业务确认", "请确认前述说法是否已经定稿，补充最终的物理来源、加工方法、例外与生效日。"),
    "未覆盖": ("业务确认", "本次报送是否适用？如适用请给出物理表、字段、加工方式与核验样本。"),
    "加工": ("数据开发", "请确认取原值还是需要转换，给出一组源值与期望报送值。"),
    "单位待核": ("数据开发", "请核实存储单位、目标单位、换算方向与精度，提供正数、负数及最小单位样例。"),
    "已有映射": ("实施核实", "请对照现行映射和目标取数，核实改动原因、适用期和需回归的历史范围。"),
    "定稿待核": ("实施核实", "较晚的确认段已写明来源与加工。请核实它是否替代旧口径，再决定是否带入。"),
    "字典提示": ("数据开发", "请核实两侧业务含义、数据类型、取值范围和空值要求，必要时补充超长或缺失样例。"),
    "依据待核": ("实施核实", "请逐项核对原话、来源表、加工方式与例外。"),
}
RISK = {"人工补录", "人工调整", "口径冲突", "复杂加工", "需确认"}
SAMPLE = {
    "分转元": "取源值 101、−1、0 和空值，业务预期分别是什么？尤其核对分与元及负值方向。",
    "去空格": "请用首尾含空格、中间含空格、全空格和空值四种记录核实。",
    "直取": "比较原值、空值与边界值，确认无隐含清洗或舍入规则。",
    "转大写": "请核对混合大小写、未知代码和空值，下游是否区分大小写？",
    "转小写": "请核对大写、混合大小写和未命中值。",
    "优先级": "请分别验证主值为空、主值为零、备用未命中和关联行重复。",
    "日期转换": "核对闰日、无效日期、空值和跨月边界。",
    "当期日期": "跨月复跑同一批数据，核对取报告日还是实际执行日。",
    "常量": "核对常量的适用范围和版本，尤其是例外机构。",
}
PRIORITY = list(TOPICS)


def proposal(ctx, f, d, cols, blocked):
    """The original disputed quotes remain in the file. Only an explicit later confirmation qualifies."""
    if blocked or d["action"] != "待追问" or d["ack"] or d.get("codes") or d.get("backup"):
        return
    s = f["suggestion"]
    if any(f["prior"][:10]) or not RISK.intersection(s["flags"]):
        return
    if set(s["flags"]) & {"人工调整", "人工补录", "字典"}:
        return
    if len(s["quotes"]) < 2:
        return
    last = s["quotes"][-1]
    if not last["confirmed"] or last["flags"] or last["line"] <= s["quotes"][-2]["line"]:
        return
    if not last["physical"] or len(last["fields"]) != 1 or last["rule"] not in SAMPLE:
        return
    if form.independent(last["rule"]) or last["rule"] == "优先级" or last.get("default"):
        return
    name = last["fields"][0]
    if name not in cols or (ctx.related and not last.get("qualified")):
        return
    origin, col = cols[name]
    if origin["table"] != ctx.origin.get("table") or not col.get("type"):
        return
    refs = sorted({last.get("prompt", last["line"]), last["line"]})
    choice = dict(
        action="采用", field=name, rule=last["rule"], value="", note="", codes="", ack=False, refs=refs
    )
    # Do not replace an operator's alternate choice.
    if d["field"] or d["rule"] or d["value"] or d["note"] != " ".join(s["questions"]):
        return
    data = [origin["system"], origin["table"], col["field"], last["rule"]] + [""] * 7
    try:
        meeting_book.evidence(ctx, f, f, d | choice, data)
    except ValueError:
        return
    return choice


def focused(f, names, topic):
    question = TOPICS[topic][1]
    prefix = "、".join(names[:3])
    if topic in ("口径冲突", "多列同名", "来源", "需确认", "未覆盖") and prefix:
        question += " 需核实的候选为 " + prefix[:210] + "，也可明确排除全部候选。"
    label = f["name"] or f["field"]
    suggested = label[:100] + " · " + question
    return "".join(c if c.isprintable() else " " for c in suggested)[:495].strip()


def assess(ctx, a, p, opening):
    from . import meeting_links

    from .meeting_checks import misplaced

    checks = misplaced(a)
    cols = meeting_links.registry(ctx)
    names = Counter(source_rank.label(c["name"]) for c in a["columns"] if c["name"])
    entries = []
    for f, d, initial in zip(a["fields"], p["picks"], opening["picks"], strict=True):
        s = f["suggestion"]
        lines = s["lines"]
        pairs = [[q["prompt"], q["line"]] for q in s["quotes"] if "prompt" in q]
        choice = proposal(ctx, f, d, cols, d != initial)
        topics = set(s["flags"]) & set(TOPICS)
        flags = s["alerts"].copy()
        if f["id"] in checks:
            choice = None
            topics.add("答复错位")
            flags.append(checks[f["id"]])
        candidates = s["choices"]
        preferred = d["field"] or (choice or {}).get("field", "")
        if preferred in cols:
            profile = source_rank.analyze(f, cols[preferred][1])
            flags = list(dict.fromkeys([*flags, *profile["alerts"]]))
            if "单位待核" in flags:
                topics.add("单位待核")
            if flags:
                topics.add("字典提示")
        if len(candidates) > 1 and any(
            names[source_rank.label(cols[c][1]["name"])] > 1 for c in candidates if c in cols
        ):
            topics.add("多列同名")
        if any(f["prior"][:10]) and d["action"] != "保留原值":
            topics.add("已有映射")
        if not topics:
            topics.add("依据待核")
        if choice:
            topics.add("定稿待核")
        topics = [k for k in PRIORITY if k in topics]
        topic = "定稿待核" if choice else topics[0]
        handled = d["ack"] and d["action"] != "待追问"
        group = (
            "已核实"
            if handled
            else "补访有答"
            if choice
            else "待追问"
            if d["action"] == "待追问"
            else "有风险"
            if flags or RISK.intersection(topics) or d["action"] == "保留原值"
            else "待核实"
        )
        suggestion = focused(f, candidates, topic)
        entries.append(
            dict(
                id=f["id"],
                group=group,
                topic=topic,
                role=TOPICS[topic][0],
                flags=flags,
                topics=topics,
                pairs=pairs,
                refs=lines,
                proposal=choice,
                question=suggestion,
                sample=SAMPLE.get(
                    (choice or d)["rule"], "请提供一组实际业务键的输入及预期结果，另给一个例外。"
                ),
                writable=not handled
                and not choice
                and d == initial
                and d["action"] == "待追问"
                and d["note"] != suggestion,
            )
        )
    groups = Counter(x["group"] for x in entries)
    return dict(
        entries=entries,
        groups=dict(groups),
        pairs=sum(len(e["pairs"]) for e in entries),
        answered=sum(bool(e["pairs"]) for e in entries),
        changed=sum(v != w for v, w in zip(p["picks"], opening["picks"], strict=True)),
    )


def rank(summary, body):
    """Constrain the local model to picking audit topics. No document text or client IDs leave the process."""
    ids = body.get("fields")
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= 10
        or not all(isinstance(k, str) for k in ids)
        or len(set(ids)) != len(ids)
    ):
        raise ValueError("每次可请求 1 至 10 个字段的核实建议")
    entries = {e["id"]: e for e in summary["entries"]}
    rows = []
    attrs = {}
    for i, key in enumerate(ids, 1):
        e = entries.get(key)
        if not e or e["group"] in ("已核实", "补访有答"):
            raise ValueError("当前范围已变化，请重新核对")
        name = f"F{i}"
        options = e["topics"]
        attrs[name] = dict(type="string", enum=options)
        rows.append(
            dict(序号=name, 风险=options, 提示=e["flags"], 问答轮数=len(e["pairs"]), 依据段数=len(e["refs"]))
        )
    model = local_model.status()
    if not model["available"]:
        raise ValueError("本地模型未就绪，仍可使用逐字段核对清单")
    selected = local_model._generate(
        "逐字段选最需要先解决的一项。不改变任何业务结论。关注人工授权、来源冲突、单位和例外风险。只用给定候选。",
        {"待核字段": rows},
        attrs,
        350,
    )
    result = {}
    for k, row in zip(ids, rows, strict=True):
        v = selected.get(row["序号"])
        if v in row["风险"]:
            result[k] = dict(topic=v, owner=TOPICS[v][0], question=TOPICS[v][1])
    return dict(model=model["model"], picks=result)
