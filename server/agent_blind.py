"""Read-only project actions for first-pass mapping and optional delayed comparison."""

from __future__ import annotations

from . import (
    agent_discover as discovery,
    agent_first_pass as first,
    agent_followup as followup,
    agent_priority,
    agent_reference as reference,
    agent_scoring as scoring,
    mapping_excel,
    standard_spec as spec,
    standards,
)

RIGHTS = {
    "agentBlind": ("analysis", "仅按元数据试拟 Mapping"),
    "agentBlindCheck": ("analysis", "对照已存 Mapping 验证初稿"),
    "agentBlindPeer": ("analysis", "本机模型独立核对候选"),
    "agentBlindFile": ("internal", "导出元数据初稿或逐字段对照"),
}
MAX_FIELDS = 100_000
VERSION = "metadata-first-v2"


def columns(db, assets):
    out = []
    for a in assets:
        rows = db.execute(
            """SELECT table_name,table_label,field,name,datatype,nullable,is_key,domain
                    FROM customer_fields WHERE asset=? AND status!='移除'
                    ORDER BY table_name,field""",
            (a["id"],),
        )
        for r in rows:
            if len(out) >= MAX_FIELDS:
                raise ValueError("元数据初判一次支持 10 万个在用源字段，请按项目拆分字典")
            out.append(
                dict(
                    system=a["system"],
                    table=r["table_name"],
                    label=r["table_label"],
                    field=r["field"],
                    name=r["name"],
                    type=r["datatype"],
                    domain=r["domain"],
                    key=r["is_key"],
                    required={"N": "Y", "Y": "N"}.get(r["nullable"], ""),
                )
            )
    if not out:
        raise ValueError("当前项目的来源字典没有在用字段")
    return out


def target_metadata(pins, targets):
    return dict(
        id=pins["target"],
        table=pins["table"],
        label=pins["label"],
        fields=[
            {k: row[k] for k in ("id", "field", "name", "type", "key", "required", "domain")}
            for row in targets
        ],
    )


def saved(book, target):
    """Open comparison rows only after a prediction hash is checked."""
    answer = dict(fields={c["id"]: c for c in target["fields"]}, groups=[])
    for sid, (_, scene) in book.scenes.items():
        if scene[1] != target["id"]:
            continue
        if not sid or book.invalid.get((2, (sid,))):
            raise ValueError("取数场景 ID 重复或缺失，请先核实已存版本")
        rows = {}
        for line, r in book.links.get(sid, []):
            fid = r[1]
            if fid not in answer["fields"] or fid in rows:
                raise ValueError("原 Mapping 有重复或未识别的目标字段，无法逐项对照")
            item = reference.answer(r, line)
            if r[5] == "组合取值":
                item["status"] = "复杂加工"
                item["present"] = True
            rows[fid] = item
        for fid in answer["fields"]:
            rows.setdefault(fid, reference.answer([], 0))
        answer["groups"].append(
            dict(
                index=len(answer["groups"]) + 1,
                scene=sid,
                title=scene[2],
                filter=bool(scene[3].strip()),
                rows=rows,
            )
        )
    if not answer["groups"]:
        raise ValueError("还没有已存取数场景，可先导出初稿用于访谈")
    return answer


def checked(book, analysis, prediction):
    a = saved(book, analysis.target)
    if len(a["groups"]) * len(a["fields"]) > 10000:
        raise ValueError("一次最多对照 1 万个场景字段，请按目标分组")
    available = {tuple(map(reference.ident, rid)) for rid in analysis.catalog.cols}
    stats, rows = scoring.evaluate(a, prediction, available)
    if not stats["present"]:
        raise ValueError("当前表的已存 Mapping 还没有答案，已保留初稿，暂不计算准确率")
    followups = followup.coverage(a, rows)
    groups = []
    for g in a["groups"]:
        items = [r for r in rows if r["group"] == g["index"]]
        groups.append(
            dict(
                index=g["index"],
                name=g["title"] or g["scene"],
                branch=items[0]["branch"],
                anchor=items[0]["anchor"],
                filter=g["filter"],
                focus=followups[g["index"]],
                rows=[
                    {k: v for k, v in r.items() if k not in ("main", "pred", "group", "anchor", "branch")}
                    | dict(action=followup.next_step(r))
                    for r in items
                ],
            )
        )
    return dict(stats=dict(stats), groups=groups)


def source_text(refs):
    return "\n".join(" / ".join(ref) for ref in refs)


def source_detail(analysis, p):
    def item(ref):
        s = analysis.catalog.cols[tuple(ref)]
        return dict(ref=ref, name=s["name"], type=s["type"], label=s["label"])

    return dict(
        why=p["why"],
        risks=p["risks"],
        checks=p.get("checks", []),
        kind=p["kind"],
        pick=item(p["refs"][0]) if p["refs"] else None,
        options=[item(r) for r in p["candidates"][:3]],
    )


def display(db, pins, targets, analysis, prediction, stamp):
    branches = []
    assets = {a["system"]: a for a in pins["assets"]}
    wanted = []
    for b in prediction["branches"]:
        system, table = b["main"]
        source = spec.digest([assets[system]["id"], table])[:24]
        wanted.append(source)
        branches.append(
            dict(
                id=source,
                main=b["main"],
                side=b["side"],
                reason=b["reason"],
                scope=b.get("scope", ""),
                label=analysis.catalog.labels[tuple(b["main"])],
                rows={fid: source_detail(analysis, p) for fid, p in b["rows"].items()},
            )
        )
    _, index = discovery.discover(db, targets, {**pins, "purpose": ""}, wanted=wanted)
    recommended = [index[k] for k in dict.fromkeys(wanted) if k in index and index[k]["columns"] <= 4096]
    return dict(
        stamp=stamp,
        version=pins["version"],
        target=analysis.target,
        branches=branches,
        truncated=prediction["truncated"],
        recommended=recommended,
    )


def peer(analysis, body):
    from . import agent_peer, local_model

    plans = analysis.plans()
    index = body.get("branch")
    ids = body.get("fields")
    if (
        type(index) is not int
        or not 1 <= index <= len(plans)
        or not isinstance(ids, list)
        or not all(isinstance(i, str) and i in analysis.cols for i in ids)
    ):
        raise ValueError("请选择本次初稿中的场景和字段")
    plan = plans[index - 1]
    others = {k for p in plans for k in (p.main.key, p.side) if k} - {plan.main.key, plan.side}
    try:
        rows = agent_peer.review(analysis, plan, ids, others)
    except (OSError, KeyError, TypeError, TimeoutError):
        raise ValueError("本机模型未能完成复核，原初稿未变") from None
    return dict(
        model=local_model.status().get("model", ""),
        branch=index,
        rows={fid: source_detail(analysis, p) for fid, p in rows.items()},
    )


def workbook(pins, analysis, prediction, stamp, comparison):
    from .meeting_export import sheet

    manual = [
        ["范围", pins["table"] + " · " + pins["label"]],
        ["版本", str(pins["version"])],
        ["初稿指纹", stamp],
        ["输入", "仅目标表定义和项目在用源字典。未使用已存取法、场景、访谈、历史经验或大模型复核意见。"],
        ["用途", "候选用于访谈。未证明过滤条件、关联基数、码表及业务口径，不得直接执行。"],
        ["字典", "、".join(a["system"] + " v" + str(a["version"]) for a in pins["assets"])],
    ]
    rows = []
    priorities = []
    for j, b in enumerate(prediction["branches"], 1):
        for fid, f in analysis.cols.items():
            r = b["rows"][fid]
            if r.get("checks"):
                priorities.append(
                    [
                        str(j),
                        f["field"],
                        f["name"],
                        "、".join(c["tag"] for c in r["checks"]),
                        source_text(r["refs"]),
                        r["kind"] or "待访谈",
                        agent_priority.questions(r),
                        "",
                        "",
                        "",
                    ]
                )
            rows.append(
                [
                    str(j),
                    f["field"],
                    f["name"],
                    " / ".join(b["main"]),
                    " / ".join(b["side"]),
                    source_text(r["refs"]),
                    r["kind"] or "待访谈",
                    r["why"],
                    "、".join(r["risks"]),
                    source_text(r["candidates"][:3]),
                    b["reason"] + (" · " + b["scope"] if b.get("scope") else ""),
                ]
            )
    if not rows:
        rows = [
            ["—", f["field"], f["name"], "", "", "", "待访谈", "未识别可用主表", "", "", ""]
            for f in analysis.cols.values()
        ]
    sheets = [
        sheet(
            "候选初稿",
            "分支 目标字段 中文名 主表 关联线索 建议来源 取法假设 依据 风险 候选前3 场景依据".split(),
            rows,
            [9, 24, 23, 26, 28, 40, 14, 28, 38, 40, 30],
            "D2",
        )
    ]
    if priorities:
        manual.append(
            ["优先复核", "同源多用、源目标同名、时间粒度等为复核线索，需核实后选择。均保留原取法与计分。"]
        )
        sheets.append(
            sheet(
                "优先复核",
                "分支 目标字段 中文名 提示 建议来源 取法假设 待核实问题 责任人 依据 结论".split(),
                priorities,
                [9, 24, 23, 18, 38, 16, 58, 16, 32, 26],
                "D2",
            )
        )
    if comparison:
        s = comparison["stats"]
        manual.extend(
            [
                ["对照", "原答案来自当前已存版本，未经独立验收。按场景整组配对，漏场景未从分母剔除。"],
                ["直取来源", f"{s['direct_hit']} / {s['direct']} · 系统、物理表和列均相同"],
                [
                    "严格一致",
                    f"{s['strict_hit']} / {s['strict']} · 来源、取法及常量均相同。排除无法判定的答案",
                ],
                ["场景", f"原 {s['groups']} · 预测 {s['pred']} · 漏 {s['missing']} · 多 {s['extra']}"],
                [
                    "场景集合",
                    f"{s.get('whole_hit', 0)} / {s.get('whole', 0)} · 同一目标字段全部场景的取法集合相同",
                ],
            ]
        )
        audit = []
        tasks = []
        for group in comparison["groups"]:
            j = group["branch"]
            gap = group["focus"]
            tasks.append(
                [
                    str(group["index"]),
                    group["name"],
                    str(j or "未覆盖"),
                    gap["kind"],
                    str(gap["strict"]),
                    str(gap["direct"]),
                    str(gap["uncertain"]),
                    gap["owner"],
                    gap["ask"],
                    "",
                    "",
                ]
            )
            branch = prediction["branches"][j - 1] if j else {}
            for r in group["rows"]:
                f = analysis.cols[r["fid"]]
                p = branch.get("rows", {}).get(r["fid"], {})
                ref = r["ref"]
                audit.append(
                    [
                        str(group["index"]),
                        group["name"],
                        f["field"],
                        f["name"],
                        r["error"],
                        "一致" if r["exact"] else "不一致" if r["score"] else "不计严格分",
                        str(j or "未匹配"),
                        source_text(p.get("refs", [])),
                        p.get("kind") or "待确认",
                        source_text(ref["refs"]),
                        ref["rule"],
                        ref["value"],
                        str(ref["line"] or "—"),
                        " / ".join(ref["rawSource"]),
                        "是" if ref["implicitAlias"] else "否",
                        *r["action"],
                    ]
                )
        sheets.append(
            sheet(
                "场景回访",
                "原场景 场景名称 预测分支 判断 可严格判分 直取项 归属待核 建议负责人 待确认事项 访谈结论 依据".split(),
                tasks,
                [10, 22, 12, 23, 12, 12, 12, 18, 48, 32, 32],
                "C2",
            )
        )
        sheets.append(
            sheet(
                "逐字段对照",
                "原场景 场景名称 目标字段 中文名 诊断 严格对照 预测分支 候选来源 假设 原来源 原取法 原常量 原行号 原始来源 隐含别名 建议核实人 核实问题".split(),
                audit,
                [10, 20, 24, 24, 22, 15, 10, 36, 18, 36, 36, 16, 10, 36, 15, 20, 52],
                "E2",
            )
        )
    sheets.insert(0, sheet("使用范围", ["项目", "说明"], manual, [18, 88]))
    return standards.download(mapping_excel.write_workbook(sheets), "RegPilot-Blind-Mapping")


def infer(db, project, pins, targets):
    analysis = first.Analysis(first.Catalog(columns(db, pins["assets"])), target_metadata(pins, targets))
    prediction = analysis.draft()
    stamp = spec.digest([VERSION, discovery.blind_token(project, pins, targets), prediction])
    return analysis, prediction, stamp


def carry(db, project, pins, targets, stamp, mains):
    """Recompute against server-pinned metadata. Ignore all client-side candidate content."""
    _, pred, current = infer(db, project, pins, targets)
    if stamp != current:
        raise ValueError("盲测初稿已失效，请重试")
    result = {}
    for t in mains:
        data = [(j, b) for j, b in enumerate(pred["branches"], 1) if b["main"] == [t["system"], t["table"]]]
        if not data:
            raise ValueError("主表不在盲测建议范围内，请重新选择")
        result[t["id"]] = data
    return result


def execute(db, project, op, body):
    book, _, targets, pins = discovery.context(
        db, project, dict(version=body.get("version"), target=body.get("target"))
    )
    token = discovery.blind_token(project, pins, targets)
    if token != body.get("token"):
        raise ValueError("字典或目标表发生变化，请重新分析")
    analysis, prediction, stamp = infer(db, project, pins, targets)
    if op == "agentBlind":
        return display(db, pins, targets, analysis, prediction, stamp)
    if body.get("stamp") != stamp:
        raise ValueError("预测依据不一致，请重新生成元数据初稿")
    if op == "agentBlindCheck":
        return checked(book, analysis, prediction)
    if op == "agentBlindPeer":
        return peer(analysis, body)
    if op == "agentBlindFile":
        comparison = checked(book, analysis, prediction) if body.get("compare") is True else None
        return workbook(pins, analysis, prediction, stamp, comparison)
    raise ValueError("未识别初判操作")
