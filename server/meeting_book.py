"""Compile a reviewed interview into fixed Mapping cells, never into raw SQL."""

from __future__ import annotations

from collections import Counter
import re
from . import (
    meeting_context,
    meeting_links as relations,
    interview_form as form,
    etl_design,
    etl_runtime,
    mapping_engine as engine,
    mapping_store,
    meta_lineage,
    source_rank,
)
from .workbench import checked

ACTIONS = ("采用", "保留原值", "待追问")
COLS = [
    "源系统",
    "源表",
    "源字段",
    "加工逻辑",
    "默认值",
    "字典ID",
    "关联表",
    "关联字段",
    "主表关联键",
    "关联表键",
    "访谈纪要",
]


def safe(v, limit=320):
    value = checked(v, limit)
    if not value.isprintable() and value:
        raise ValueError("单元格请使用单行纯文本")
    return value


def selections(ctx, plan):
    """Strictly shape even unfinished drafts. UI data cannot smuggle arbitrary rows."""
    if (
        not isinstance(plan, dict)
        or not isinstance(plan.get("topics"), dict)
        or not isinstance(plan.get("picks"), list)
    ):
        raise ValueError("请先整理访谈结论")
    topics = {k: safe(plan["topics"].get(k, ""), 600) for k in meeting_context.TOPICS}
    picks = plan["picks"]
    if len(picks) != len(ctx.fields):
        raise ValueError("目标字段数量发生变化，请重新研判")
    answer = []
    for field, r in zip(ctx.fields, picks):
        if not isinstance(r, dict) or r.get("id") != field["id"] or r.get("action") not in ACTIONS:
            raise ValueError("请逐字段核实取数选择")
        refs = r.get("refs")
        if (
            not isinstance(refs, list)
            or len(refs) > 12
            or any(type(i) is not int or not 1 <= i <= len(ctx.text) for i in refs)
            or len(set(refs)) != len(refs)
        ):
            raise ValueError(field["field"] + " · 请引用本次访谈的 1 至 12 个段号")
        answer.append(
            dict(
                id=field["id"],
                action=r["action"],
                refs=sorted(refs),
                field=safe(r.get("field", ""), 260 if ctx.related else 128),
                **(dict(backup=safe(r.get("backup", ""), 260)) if ctx.related else {}),
                rule=safe(r.get("rule", ""), 32),
                value=safe(r.get("value", ""), 128),
                codes=safe(r.get("codes", ""), 2000),
                note=safe(r.get("note", ""), 500),
                ack=r.get("ack") is True,
            )
        )
    result = dict(
        topics=topics,
        predicate=safe(plan.get("predicate", ""), 1200),
        allRows=plan.get("allRows") is True,
        picks=answer,
        **(dict(joins=relations.selections(ctx, plan)) if ctx.related or "joins" in plan else {}),
    )
    if plan.get("boundary"):
        from . import meeting_boundary

        result["boundary"] = meeting_boundary.parse(
            {"stamp": ctx.stamp}, result | dict(boundary=plan["boundary"])
        )
    return result


def translate(text):
    pairs = {}
    for part in re.split("[;；]", text):
        if not part.strip():
            continue
        values = [x.strip() for x in re.split(r"->|→|=>", part)]
        if len(values) != 2 or not all(s and engine._safe_literal(s) for s in values):
            raise ValueError("转码格式应为 01→A；02→B")
        if values[0] in pairs:
            raise ValueError("同一源码不能重复")
        pairs[values[0]] = values[1]
    if not 1 <= len(pairs) <= 100:
        raise ValueError("请填写 1 至 100 个源码和目标码对照")
    return pairs


def ensure_column(source_rows, index, origin, c):
    row = [
        origin["system"],
        origin["table"],
        c["field"],
        c["name"],
        c["type"],
        c["tableName"],
        "",
        "",
        c["nullable"],
    ]
    key = tuple(v.casefold() for v in row[:3])
    if key not in index:
        source_rows.append(row)
        index[key] = row
        return 1
    old = index[key]
    old.extend([""] * max(0, 9 - len(old)))
    if old[4] and c["type"] and engine._parse_type(old[4]) != engine._parse_type(c["type"]):
        raise ValueError("源字段目录已有不同类型，请先在工作簿核实 " + c["field"])
    for pos in (3, 4, 5, 8):
        if not old[pos]:
            old[pos] = row[pos]
    return 0


def new_values(ctx, field, pick, insight, catalogue, output, code_rows, edge):
    rule = pick["rule"]
    if not rule or rule not in form.OPS or rule == "优先级" and not ctx.related:
        raise ValueError("请选择支持的加工方式。复杂关联请保留为追问，后续在工作簿完善")
    form.validate_value("默认值", pick["value"], rule=rule)
    if pick.get("backup") and rule != "优先级":
        raise ValueError("只有优先级规则可使用备用字段")
    if not pick["refs"]:
        raise ValueError("采用取数时必须关联访谈原话")
    default = pick["value"]
    if rule == "常量" and not default:
        raise ValueError("请提供确认过的常量")
    if default and rule not in (
        "常量",
        "字典转换",
        "直取",
        "去空格",
        "转大写",
        "转小写",
        "日期转换",
        "分转元",
        "截取",
        "拼接",
    ):
        raise ValueError("此加工逻辑不能设置默认值")
    if rule == "置空" and (field["required"] == "Y" or field["key"] == "Y"):
        raise ValueError("必填字段和主键不能置空")
    result = [""] * 11
    risks = []
    if form.independent(rule):
        if pick["field"]:
            raise ValueError("常量、置空或当期日期无需来源，请先清空来源字段")
    else:
        if pick["field"] not in catalogue:
            raise ValueError("请从本次来源字段中选择")
        origin, col = catalogue[pick["field"]]
        form.validate_value("源字段", col["field"])
        if not col["type"]:
            raise ValueError("请在字典核实来源类型")
        form.validate_value("源类型", col["type"])
        result[:3] = [origin["system"], origin["table"], col["field"]]
        output[pick["field"]] = (origin, col)
        risks.extend(source_rank.analyze(field, col)["alerts"])
        if not origin["id"]:
            risks.append("手工来源")
    if edge:
        result[6:10] = [edge["origin"]["table"], "", edge["left"], edge["right"]]
        if rule == "优先级":
            backup = catalogue[pick["backup"]]
            result[7] = backup[1]["field"]
            form.validate_value("关联字段", result[7])
            form.validate_value("源类型", backup[1]["type"])
            output[pick["backup"]] = backup
            risks.extend(source_rank.analyze(field, backup[1])["alerts"])
    if default and rule != "常量":
        risks.append("使用默认值需核查业务依据和影响行数")
    result[3:5] = [rule, default]
    if rule == "字典转换":
        pairs = translate(pick["codes"])
        key = "MI_D" + form.digest([ctx.scene, field["id"], pairs])[:12].upper()
        previous = ctx.design.codes.get(key)
        if previous and previous != pairs:
            raise ValueError("转换字典ID冲突")
        if not previous:
            code_rows.extend([[key, k, v, ctx.head["title"]] for k, v in pairs.items()])
        result[5] = key
        risks.append("转码对照需复核")
    elif pick["codes"]:
        raise ValueError("请移除与加工逻辑不一致的转码项")
    suggested = insight["suggestion"]
    if not any(n in pick["refs"] for n in suggested["lines"]):
        risks.append("人工补充依据")
    if (
        relations.token(ctx, result[1], result[2]) != suggested["origin"]
        or rule != suggested["rule"]
        or default != suggested["constant"]
    ):
        risks.append("人工指定加工或默认值")
    risks.extend(suggested["flags"])
    if any(field["prior"][:10]) and result[:10] != field["prior"][:10]:
        risks.append("改写已有取数")
    return result, list(dict.fromkeys(risks))


def evidence(ctx, field, insight, pick, data):
    """The operator cannot dismiss a disputed statement just by ticking a box."""
    from . import meeting_dialogue

    s = insight["suggestion"]
    meeting_dialogue.require_quote(s, pick["refs"])
    selected = relations.token(ctx, data[1], data[2])
    backup = relations.token(ctx, data[6], data[7])
    danger = {"人工调整", "人工补录", "口径冲突", "需确认", "复杂加工"}
    if (
        s["origin"]
        and s["rule"]
        and s["lines"]
        and not danger.intersection(s["flags"])
        and not any(
            q["line"] in pick["refs"] and q["fields"] == [s["origin"]] and q["physical"] for q in s["quotes"]
        )
    ):
        raise ValueError("请勾选涉及该目标、包含本次物理取值依据的原话，单独的粒度说明不能代替字段依据")
    if data[4] and not form.independent(data[3]) and pick["action"] == "采用":
        ok = False
        for q in s["quotes"]:
            if q["line"] not in pick["refs"] or not q["confirmed"] or danger.intersection(q["flags"]):
                continue
            if q.get("default") == data[4] and q["fields"] == [selected] and q["rule"] == data[3]:
                ok = True
        if not ok:
            raise ValueError("请提供写明该目标默认值的业务确认原话")
    if ctx.related and data[1] and (data[1] != ctx.origin.get("table") or data[3] == "优先级"):
        if not any(
            q["line"] in pick["refs"]
            and q["confirmed"]
            and not danger.intersection(q["flags"])
            and q["physical"]
            and q["fields"] == [selected]
            and q["rule"] == data[3]
            and q.get("backup", "") == backup
            and q.get("qualified")
            for q in s["quotes"]
        ):
            raise ValueError(
                "请引用写明目标、表名.字段和加工方式的业务确认原话，优先级还须说明主值为空时的备用字段"
            )
    contradiction = (
        (
            s["origin"]
            and (
                s["origin"] != selected
                or (not ctx.related and ctx.origin.get("table", "").casefold() != data[1].casefold())
            )
        )
        or (s["rule"] and s["rule"] != data[3])
        or (s["constant"] and s["constant"] != data[4])
    )
    strict = bool(danger.intersection(s["flags"]) or contradiction)
    refs = set(pick["refs"])
    if not strict:
        if not refs.intersection(s["lines"]):
            raise ValueError("请引用至少一段涉及该目标字段的原话")
        return
    risky = [q["line"] for q in s["quotes"] if danger.intersection(q["flags"])]
    conflict = "口径冲突" in s["flags"] or contradiction
    for q in s["quotes"]:
        line = q["line"]
        if line not in refs or line <= max(risky, default=0) or danger.intersection(q["flags"]):
            continue
        if conflict and (
            line < max(s["lines"], default=0) or sum(o["line"] == line for o in s["quotes"]) != 1
        ):
            continue
        if not q["confirmed"]:
            continue
        if (
            q["rule"] != data[3]
            or (q["rule"] == "常量" and q["constant"] != data[4])
            or (not form.independent(data[3]) and q.get("default", "") != data[4])
        ):
            continue
        if form.independent(data[3]) or (
            q["physical"]
            and q["fields"] == [selected]
            and q.get("backup", "") == backup
            and (ctx.related or data[1].casefold() == ctx.origin.get("table", "").casefold())
        ):
            return
    raise ValueError(
        "存在分歧、人工处理或未决事项。请追加并引用后续明确答复，写明“业务确认”、目标、物理来源和加工方式，或先列为待追问"
    )


def mark_issue(rows, issues, ctx, field, pick, topic, desc):
    ident = etl_design.interview_question(ctx.scene, field["id"])
    if pick["action"] == "待追问":
        if not pick["note"]:
            raise ValueError("请说明待追问问题")
        data = [ident, ctx.target["table"], field["field"], pick["note"], ctx.head["owner"], "待确认", ""]
        if ident in issues:
            row = issues[ident]
            row[:7] = data
        else:
            rows.append(data)
            issues[ident] = data
    elif ident in issues:
        row = issues[ident]
        row.extend([""] * max(0, 7 - len(row)))
        if row[5] not in ("已解决", "已确认", "已关闭", "关闭", "完成"):
            row[5:7] = ["已确认", topic + " · " + desc]


def compile_plan(db, ctx, plan, analysis, series):
    if not all(plan["topics"].values()):
        raise ValueError("请核实记录粒度、统计范围、取数时点、缺失例外和核验方法")
    if bool(plan["predicate"]) == plan["allRows"]:
        raise ValueError("填写过滤条件或确认全量取数，两者只能选一项")
    predicate = plan["predicate"]
    # Use the same table and strict parser for review, workbook compilation and the ETL runner.
    _, filters = etl_runtime.predicate(predicate, ctx.origin.get("table", ""), ctx.head["day"])
    raw = ctx.raw
    ready_before = not ctx.new and ctx.design.scene(ctx.scene).info["ready"]
    _, _, scenes, links, source_rows, codes, questions = [s["rows"] for s in raw["sheets"][:7]]
    risk = list(ctx.risk)
    line, scene = ctx.design.scenes[ctx.scene]
    if scene[3] and scene[3] != predicate:
        risk.append("调整已有过滤条件")
    if not predicate:
        risk.append("未设置过滤条件，请核实上游已经按时点和范围准备材料")
    cols = {r["field"]: r for r in ctx.columns}
    by_name = {k.casefold(): v for k, v in cols.items()}
    references = {}
    catalogue = relations.registry(ctx)
    anchors, trace, joins = relations.allocate(ctx, plan, analysis, catalogue, references)
    for j in joins:
        risk.append(j["origin"]["table"] + f" · P{j['line']} 左关联，需核实唯一性和缺失处理")
        risk.extend(j["risk"])
    if predicate:
        if cols:
            for col in filters:
                item = by_name.get(col.casefold())
                if not item:
                    raise ValueError("过滤引用了未登记的字段 " + col)
                references[relations.token(ctx, ctx.origin["table"], item["field"])] = (ctx.origin, item)
    row = scenes[line - 1]
    row.extend([""] * max(0, 5 - len(row)))
    row[3] = predicate
    if not row[4]:
        row[4] = ctx.head["owner"]
    slot = {r[1]: i for i, r in ctx.design.links.get(ctx.scene, [])}
    source_index = {tuple(v.strip().casefold() for v in r[:3]): r for r in source_rows[1:] if len(r) >= 3}
    issues = {row[0]: row for row in questions[1:] if row}
    counts = Counter()
    changes = []
    decisions = []
    topic = f"访谈 {series[:8]} · {ctx.head['day']} · {ctx.head['owner']}"
    from .meeting_checks import misplaced, prior_conflict

    checks = misplaced(analysis)
    for field, insight, pick in zip(ctx.fields, analysis["fields"], plan["picks"]):
        try:
            name = field["field"]
            action = pick["action"]
            previous = field["prior"]
            risks = []
            data = previous[:]
            counts[action] += 1
            if action == "保留原值":
                if not previous[3] or (not form.independent(previous[3]) and not all(previous[:3])):
                    raise ValueError("来源和加工尚不完整，无法保留，请采用或记录追问")
                if not pick["refs"]:
                    raise ValueError("请关联支持沿用原值的原话")
                if (
                    insight["suggestion"]["flags"]
                    or insight["suggestion"]["origin"] != relations.token(ctx, previous[1], previous[2])
                    or insight["suggestion"]["rule"] != previous[3]
                ):
                    risks.append("保留现值需业务确认")
                if conflict := prior_conflict(analysis, insight):
                    if not pick["note"] or pick["note"] == conflict:
                        raise ValueError("保留与本次来源不同的取数，须记录业务复核依据")
                    risks.append("原系统或表与本次来源不同")
            elif action == "采用":
                data, risks = new_values(
                    ctx, field, pick, insight, catalogue, references, codes, anchors.get(field["id"])
                )
            link = trace.get(field["id"])
            if link:
                risks.append("跨表关联 · 核实唯一性和未命中")
            if action != "待追问":
                warning = checks.get(field["id"])
                if warning:
                    if not pick["note"] or pick["note"] == warning:
                        raise ValueError("请对照原题核实答复有无错位，并填写实际复核依据")
                    risks.append("答复错位待核")
                evidence(ctx, field, insight, pick, data)
            if action != "待追问" and risks and not pick["note"]:
                raise ValueError("存在风险或人工选择，请记录复核依据")
            if action != "待追问" and not pick["ack"]:
                raise ValueError("请逐项确认取数结论和依据")
            if risks:
                counts["风险"] += 1
            refs = "、".join("P" + str(n) for n in pick["refs"])
            desc = " · ".join(
                k for k in (refs, f"关联依据 P{link['line']}" if link else "", pick["note"]) if k
            )
            mark_issue(questions, issues, ctx, field, pick, topic, desc)
            if action == "采用" or (action == "待追问" and not previous[10]):
                note = " · ".join(k for k in (topic, action, desc) if k)
                data[10] = previous[10] + " ｜ " + note if previous[10] else note
                form.validate_value("访谈纪要", data[10])
            idx = slot.get(field["id"])
            if idx:
                row = links[idx - 1]
                row.extend([""] * max(0, 15 - len(row)))
                row[2:13] = data
            else:
                links.append([ctx.scene, field["id"], *data, "", ""])
                idx = len(links)
            diffs = [
                dict(field=k, before=old, current=old, after=new)
                for k, old, new in zip(COLS, previous, data)
                if old != new
            ]
            changes.append(
                dict(
                    id=field["id"],
                    sheet="字段映射",
                    label="取数回填",
                    row=idx,
                    subject=name + " · " + field["name"],
                    changes=diffs,
                    status="可回填" if diffs else "已一致",
                    reason="",
                    hint=desc,
                )
            )
            decisions.append(
                dict(
                    field=name,
                    name=field["name"],
                    id=field["id"],
                    line=idx,
                    action=action,
                    risks=risks,
                    refs=pick["refs"],
                    note=pick["note"],
                    before=previous,
                    after=data,
                )
            )
        except ValueError as exc:
            raise ValueError(f"{field['field']} · {exc}") from None
    inserted = sum(ensure_column(source_rows, source_index, origin, c) for origin, c in references.values())
    clean = mapping_store._validate(raw)
    updated = etl_design.Workbook(clean, ctx.version + 1, ctx.head["day"])
    meta_lineage.attach(db, ctx.project, updated)
    after = updated.scene(ctx.scene)
    if not after.info["ready"] and not counts["待追问"]:
        first = next((v for v in after.issues if v["severity"] == "error"), None)
        if first:
            raise ValueError("联调预检未通过 · " + first["message"] + " · " + first["suggestion"])
        raise ValueError("未取得就绪设计，请先检查映射")
    if counts["待追问"]:
        risk.append(f"{counts['待追问']} 个字段暂未确认，将进入访谈问题表并阻止本场景联调")
    if counts["风险"]:
        risk.append(f"{counts['风险']} 个字段需复核人工选择或来源风险")
    if counts["采用"] == 0 and counts["待追问"] == 0 and ctx.target["predicate"] == predicate:
        # Keeping an entire scene still records a review, but must resolve at
        # least one pending question to justify publishing a new workbook.
        if not any(
            etl_design.interview_question(ctx.scene, f["id"]) in ctx.design.interview_blocks
            for f in ctx.fields
        ):
            raise ValueError("当前选择没有取数修改或未结问题，请保存访谈记录即可")
    summary = dict(
        fields=len(ctx.fields),
        adopted=counts["采用"],
        kept=counts["保留原值"],
        pending=counts["待追问"],
        warnings=counts["风险"],
        newSources=inserted,
        cells=sum(len(x["changes"]) for x in changes),
        rows=sum(bool(x["changes"]) for x in changes),
        regressions=[ctx.scene] if ready_before and not after.info["ready"] else [],
        scenes=1,
        sources=len(references),
        before=int(ready_before),
        after=int(after.info["ready"]),
        ready=after.info["ready"],
    )
    if summary["regressions"]:
        risk.append("当前场景原可联调，新版将暂停联调")
    impact = dict(
        summary=summary,
        risk=risk,
        issues=after.issues[:100],
        decisions=decisions,
        changes=changes,
        before=ctx.target["predicate"],
        predicate=predicate,
        scene=ctx.scene,
        version=ctx.version + 1,
        sql=after.sql if after.info["ready"] else "",
        info=after.info,
    )
    if joins:
        impact["joins"] = joins
    impact["proof"] = form.digest([ctx.stamp, plan, updated.digest, updated.meta_tag, impact])
    return clean, impact
