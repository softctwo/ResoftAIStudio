"""Post-prediction questions. This module is never called to decide a blind prediction."""

from __future__ import annotations
from collections import Counter, defaultdict

from . import agent_fields, agent_priority, agent_scoring as scoring


def coverage(answer, audit):
    """Explain missing branches, without recycling their answers as suggestions."""
    rows = defaultdict(list)
    for r in audit:
        rows[r["group"]].append(r)
    known = {
        index: {x["fid"]: scoring.physical(x["ref"]) for x in group if x["source"]}
        for index, group in rows.items()
    }
    result = {}
    for group in answer["groups"]:
        i = group["index"]
        block = rows[i]
        present = [x for x in block if x["ref"]["present"]]
        refs = known[i]
        aliases = sum(bool(r["ref"]["sourceNote"]) for r in present)
        matched = block[0]["branch"]
        equivalent = next(
            (
                other
                for other, v in known.items()
                if other != i and rows[other][0]["branch"] and refs and refs == v
            ),
            None,
        )
        shared = next(
            (
                other
                for other, v in known.items()
                if other != i
                and rows[other][0]["branch"]
                and {p[:2] for values in refs.values() for p in values}
                & {p[:2] for values in v.values() for p in values}
            ),
            None,
        )
        count = sum(x["score"] for x in block)
        direct = sum(x["score"] and x["ref"]["kind"] == "直取" for x in block)
        if not present:
            kind, owner, ask = (
                "无可对照答案",
                "业务分析",
                "确认该场景是否在本期范围内，补齐目标定义和访谈依据。",
            )
        elif all(r["ref"]["status"] == "占位或未定" for r in present):
            kind, owner, ask = "仅有占位", "业务分析", "确认是否预留。若要启用，补充客群、来源、时点与样本。"
        elif not refs and aliases:
            kind, owner, ask = (
                "缺少表名或别名定义",
                "源端负责人",
                "请给出别名对应的系统、完整表名、关联键与子查询定义。",
            )
        elif not matched and equivalent:
            kind, owner, ask = (
                "同源分场景",
                "报送业务",
                f"与原场景 {equivalent} 的可核来源逐列相同。核实两路筛选、常量差异、互斥边界及去重方法。",
            )
        elif not matched and shared:
            kind, owner, ask = (
                "部分来源共用",
                "业务与开发",
                f"与原场景 {shared} 共用部分来源。核实各路独有附表、汇总范围和生效日。",
            )
        elif not matched:
            kind, owner, ask = (
                "缺少独立分支",
                "业务与实施",
                "确认缺失客群的来源系统与主表，补充适用范围和一笔正反例。",
            )
        elif not block[0]["anchor"]:
            kind, owner, ask = (
                "主表待核",
                "业务与实施",
                "主表未出现在可辨识来源中，核实是否由另一系统出数。顺序配对不证明场景正确。",
            )
        else:
            kind, owner, ask = "主表在原来源中", "业务分析", "核对主键、过滤及场景间重叠，逐字段复核取法。"
        result[i] = dict(
            kind=kind,
            owner=owner,
            ask=ask,
            matched=matched,
            strict=count,
            direct=direct,
            uncertain=aliases,
            filter=group.get("filter", False),
        )
    return result


def next_step(x):
    r = x["ref"]
    if x["pred"].get("ambiguous"):
        return (
            "业务与源端",
            "同名同构表可能重复出数。核实系统覆盖范围、主从镜像和切换日期，再用同一业务键核实是否重复。",
        )
    if r["sourceNote"] or r.get("implicitAlias"):
        return "源端负责人", "列出限定符与完整物理表的对应关系，确认同名列取自哪个对象。"
    if not x["branch"]:
        return "业务与实施", "补充场景编号、客群边界、互斥条件和一笔正反样本，核实主表是否共用。"
    if r["status"] == "复杂加工":
        return "开发与测试", "分解条件、关联基数、归并与默认分支，给出可复算样例并核对明细。"
    if r["kind"] in ("置空", "常量"):
        return "报送业务", "确认置空是否获准，固定值适用的制度版本、机构、客群、有效期和例外条件。"
    if r["kind"] == "当期日期":
        return "报送业务", "核对会计日、数据日和报送批次的关系，注明追溯重跑取哪一天。"
    if x["error"] == "字典缺来源":
        return "数据管理", "提供源表定义、类型和主键，核实版本、改名或下线情况。"
    if x["source"] and not x["hit"]:
        return "实施与源端", "核实业务实体、字段角色、单位及关联键，按同一业务键抽取两套候选作对照。"
    if x["exact"]:
        return "测试", "按业务键抽取正反例，验证口径及取数边界。"
    return "业务分析", "补齐来源、取法、证据和一笔可独立核实的业务样例。"


def attach(branch, predictions):
    """Bind only recomputed metadata evidence; never add an executable choice.

    Several distinct side-table branches can share an anchor. Keep them
    separate in the evidence. Never promote a first-pass hypothesis to SQL,
    a selected candidate, a join key, a reviewed rule, or an expert decision.
    """
    if not predictions:
        raise ValueError("所选主表与盲测分支不符，请重新分析")
    if len(predictions) > 1:
        branch["risks"].append("同一主表有多条附表线索，请确认分场景或组合取值")
    notice = next((b["scope"] for _, b in predictions if b.get("scope")), "")
    if notice:
        branch["risks"].append(notice)
    for row in branch["rows"]:
        if notice:
            row["ask"] = notice + row["ask"]
            row["proposed"] = ""
            if row["status"] == agent_fields.SIMPLE:
                row["status"] = agent_fields.CHECK
        hints = []
        for j, b in predictions:
            p = b["rows"][row["id"]]
            ref = p["refs"][0] if p["refs"] else None
            if not ref and not p["kind"]:
                continue
            candidate = next(
                (o for o in row["options"] if ref == [o["system"], o["table"], o["column"]["field"]]), None
            )
            hints.append(
                dict(
                    branch=j,
                    ref=ref,
                    side=b["side"],
                    kind=p["kind"],
                    why=p["why"],
                    risks=p["risks"],
                    checks=p.get("checks", []),
                    option=candidate["id"] if candidate else "",
                    ambiguous=bool(p.get("ambiguous") or notice),
                    compatible=bool(
                        not p.get("checks")
                        and not p.get("ambiguous")
                        and candidate
                        and candidate["rule"]
                        and candidate["rule"] == p["kind"]
                    ),
                )
            )
        if not hints:
            continue
        row["hypotheses"] = hints
        row["originalAsk"] = row["ask"]
        questions = dict.fromkeys(agent_priority.questions(h) for h in hints if h.get("checks"))
        if questions:
            row["ask"] = "优先复核 · " + " ".join(questions)[:600] + " " + row["ask"]
        row["ask"] = (
            "请核实元数据线索 · "
            + "；".join(
                "分支 "
                + str(h["branch"])
                + " "
                + (" / ".join(h["ref"]) if h["ref"] else "批次参数")
                + " · "
                + (h["kind"] or "取法待定")
                for h in hints
            )[:800]
            + "。"
            + row["ask"]
        )
        if len(predictions) > 1 or any(not h["compatible"] or h["option"] != row["proposed"] for h in hints):
            if row["status"] == agent_fields.SIMPLE:
                row["status"] = agent_fields.CHECK
            row["proposed"] = ""
    branch["stats"] = dict(Counter(r["status"] for r in branch["rows"]))
