"""Reproducible interview minutes and evidence sheets, scoped to this revision."""

from __future__ import annotations

import base64
import io
import re
from . import handover, mapping_excel, meeting_context, meeting_boundary, report, standards, trial_cases

WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def selection(field, pick):
    if pick["action"] == "待追问":
        return "", "", "", "", ""
    if pick["action"] == "保留原值":
        old = field["prior"]
        return old[2], old[3], old[4], old[5], ".".join(old[:2]).strip(".")
    return pick["field"], pick["rule"], pick["value"], pick["codes"], ""


def summary(project, packet):
    record = packet["record"]
    a = packet["analysis"]
    p = packet["plan"]
    h = a["source"]
    target = a["target"]
    result = a["origin"]
    source = (
        f"{result['system']}  /  {result['table']}  /  "
        + (f"字典 V{result['version']}" if result["id"] else "访谈手工提供")
        if result
        else "待确定"
    )
    binding = f"V{record['version']}" if record["version"] else "未入版"
    status = (
        "仅为草稿，尚未通过影响预检"
        if not packet.get("impact")
        else (
            "结构预检通过，仍需实际数据测试"
            if packet["impact"]["summary"]["ready"]
            else "存在待追问项，本场景暂停联调"
        )
    )
    trial = packet.get("impact", {}).get("trial") or packet.get("trial")
    provenance = []
    if b := packet.get("sourceBrief"):
        provenance.extend(
            [
                ["最初提纲", f"R{b['revision']} · {b['id']} · 本组访谈起点，现行结论以当前修订为准"],
                ["提纲摘要", b["digest"]],
            ]
        )
        if binding := b.get("binding"):
            from .brief_sources import outline

            provenance += [["起草时对源", outline(binding)], ["字典摘要", binding["digest"]]]
        if b.get("batch"):
            provenance.append(["整理批次", b["batch"] + " · " + b["note"]])
    if h0 := packet.get("latestBridge"):
        provenance.extend(
            [
                [
                    "最近草稿换版",
                    f"R{h0['revision']} · V{h0['before']} → V{h0['after']} · {h0['actor']} · {h0['note']}",
                ],
                ["换版范围", f"沿用 {h0['kept']} 个字段确认标记。未沿用关联确认、范围核实或验算结论。"],
                ["两版范围摘要", h0["scope"]],
            ]
        )
    verification = []
    if trial:
        stats = trial["stats"]
        outcome = trial["state"] if trial.get("current") else "已变化，需重新验算"
        demo = "合成演练 · " if trial["demo"] else ""
        verification = [
            [
                "业务验算",
                f"{demo}第 {trial['number']} 轮 · {outcome} · 符合 {stats['passed']}/{stats['total']} 项，逐格核对 {stats['checked']} 格，差异 {stats['changed']} 格。记录 {trial['id'][:10]}",
            ]
        ]
    cases = packet.get("impact", {}).get("trialCases")
    if cases:
        verification.append(
            [
                "验算问题",
                f"本组 {cases['sets']} 套业务样例 · 共 {cases['total']} 项 · 原样复测关闭 {cases['repeat']} 项 · 按变更结案 {cases['changed']} 项 · 待核实 {cases['pending']} 项",
            ]
        )
    boundary = packet.get("impact", {}).get("boundary")
    if boundary:
        verification.append(["范围对照", meeting_boundary.description(boundary)])
        if boundary["evidence"]:
            verification.append(["处理说明", boundary["evidence"]["reason"]])
    return [
        ["所属项目", project],
        ["访谈主题", h["title"]],
        ["访谈日期", h["day"]],
        ["业务确认人", h["owner"]],
        ["参与人员", h["participants"]],
        ["取数场景", target["scene"]],
        ["目标接口", target["table"] + "  /  " + target["label"]],
        ["取数来源", source],
        ["工作簿", f"基于 V{record['base']}  /  {binding}"],
        ["版本状态", f"第 {record['revision']} 版  /  {record['state']}"],
        ["核实进度", f"共 {record['fields']} 个字段，{record['pending']} 个待追问"],
        ["预检结论", status],
        *provenance,
        *verification,
        ["过滤条件", p["predicate"] or ("全量取数" if p["allRows"] else "待确认")],
    ]


def join_rows(packet):
    a = packet["analysis"]
    active = {j["origin"]["table"]: j for j in packet.get("impact", {}).get("joins", [])}
    for j, decision in zip(a.get("joins", []), packet["plan"].get("joins", []), strict=True):
        o = j["origin"]
        src = o["table"]
        status = "待取证" if j["errors"] else "未采用"
        targets = []
        if decision["ack"]:
            status = "已核对" if src in active else "已勾选，待预检"
        if src in active:
            targets = [f["field"] for f in a["fields"] if f["id"] in active[src]["fields"]]
        yield [
            o["system"],
            src,
            "V" + str(o["version"]) if o["id"] else "访谈提供",
            a["origin"]["table"],
            j["left"],
            j["right"],
            status,
            "、".join(targets),
            "P" + str(j["line"]) if j["line"] else "",
            a["lines"][j["line"] - 1] if j["line"] else "",
            "；".join([*j["errors"], *j["risk"]]),
        ]


def extract(packet):
    a = packet["analysis"]
    p = packet["plan"]
    impact = packet.get("impact", {})
    risks = {v["id"]: v["risks"] for v in impact.get("decisions", [])}
    for f, d in zip(a["fields"], p["picks"]):
        source, rule, value, codes, table = selection(f, d)
        if source and not table:
            if a.get("joins") and "." in source:
                table, source = source.rsplit(".", 1)
            else:
                table = a["origin"].get("table", "")
        if rule == "优先级":
            prev = f["prior"]
            fallback = prev[6] + "." + prev[7] if d["action"] == "保留原值" else d.get("backup", "")
            value = "主值为空时取 " + fallback
        level = d["action"]
        if level != "待追问" and not d["ack"]:
            level = "待核 · " + level
        s = f["suggestion"]
        flags = list(dict.fromkeys([*s["flags"], *s["alerts"], *risks.get(f["id"], [])]))
        yield [
            f["field"],
            f["name"],
            level,
            table,
            source,
            rule,
            value,
            codes,
            "、".join("P" + str(n) for n in d["refs"]),
            d["note"],
            "、".join(flags),
        ]


def word(project, packet):
    r = packet["record"]
    a = packet["analysis"]
    s = summary(project, packet)
    rows = list(extract(packet))
    intro = f"{project}    /    {r['day']}    /    {r['state']}    /    R{r['revision']}"
    topics = [
        [title, packet["plan"]["topics"].get(k) or "待确认"]
        for k, (title, _, _) in meeting_context.TOPICS.items()
    ]
    blocks = [
        ("title", "需求访谈确认纪要"),
        ("meta", intro),
        ("p", r["title"]),
        ("table", (["事项", "记录"], s[3:], [2000, 7700])),
        ("section", "业务口径与核验方法"),
        ("table", (["议题", "本轮记录"], topics, [2000, 7700])),
        ("section", "需业务跟进"),
    ]
    pending = [[v[1] + " · " + v[0], v[9] or "请核实处理口径", v[8]] for v in rows if v[2] == "待追问"]
    if pending:
        blocks.append(("table", (["目标项", "待确认问题", "原话"], pending, [2300, 6000, 1400])))
    else:
        blocks.append(("p", "本轮未登记待追问项。请按核验方法进行实测。"))
    risks = packet.get("impact", {}).get("risk", a["risk"])
    blocks.extend(("item", v) for v in risks)
    edges = list(join_rows(packet))
    if edges:
        blocks.append(("section", "多源关联与取数依据"))
        for system, table, version, base, left, right, state, targets, ref, quote, warnings in edges:
            blocks.append(("item", f"{system} · {table} / {version} / {state} · {ref}"))
            if left and right:
                blocks.append(
                    ("p", f"{base} ({left}) 左关联 {table} ({right}) · 取值字段 {targets or '未采用'}")
                )
            if quote:
                blocks.append(("p", quote))
            if warnings:
                blocks.append(("p", warnings))
    blocks.append(("section", "逐项取数结论"))
    compiled = []
    for field, name, level, table, source, rule, value, codes, refs, note, flags in rows:
        desc = " · ".join(
            v
            for v in (".".join(v for v in (table, source) if v), rule, "取值 " + value if value else "")
            if v
        )
        compiled.append([name + " · " + field, level, desc or "待定", refs or "—"])
    blocks.append(("table", (["目标字段", "决策", "来源与加工", "依据"], compiled, [2600, 1400, 4250, 1450])))
    if any(v[9] or v[7] or v[10] for v in rows):
        blocks.append(("section", "处理依据与复核提示"))
        for field, _, level, _, _, _, _, codes, _, note, flags in rows:
            if level != "待追问" and (codes or note or flags):
                blocks.append(
                    (
                        "item",
                        " · ".join(v for v in (field, note, "转码 " + codes if codes else "", flags) if v),
                    )
                )
    blocks.append(("section", "本轮确认记录"))
    for rec in reversed(packet["history"]):
        if rec["revision"] <= r["revision"]:
            blocks.append(
                (
                    "p",
                    f"R{rec['revision']}    {rec['state']}    {rec['actor']}    {handover._when(rec['created'])}    {rec['note']}",
                )
            )
    blocks.extend(
        [
            ("p", "业务确认人 ______________    数据负责人 ______________    实施人员 ______________"),
            ("p", "确认日期 ______________    审核意见 ________________________________________"),
            ("meta", "供项目内部核实。签字栏由相关人员实际填写。草稿、退回及待复核记录不能作为实施依据。"),
            ("section", "引用的访谈原话"),
        ]
    )
    for i in sorted(
        set(n for d in packet["plan"]["picks"] for n in d["refs"])
        | {n["line"] for n in a["topics"].values() if n["line"]}
    ):
        blocks.append(("p", f"P{i}    {a['lines'][i - 1]}"))
    blocks.append(("meta", "记录编号 " + r["id"] + "    SHA-256 " + r["digest"]))

    def clean(value):
        if isinstance(value, (tuple, list)):
            return [clean(x) for x in value]
        return (
            re.sub(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\ufffe\uffff]", "", value)
            if isinstance(value, str)
            else value
        )

    return base64.b64decode(report._docx(clean(blocks), "RegPilot    /    需求访谈    /    项目内部"))


def sheet(name, head, rows, widths, freeze="B2"):
    return dict(name=name, rows=[head, *rows], headerRow=1, freeze=freeze, widths=widths)


def excel(project, packet):
    r = packet["record"]
    a = packet["analysis"]
    p = packet["plan"]
    rows = list(extract(packet))
    boundary = packet.get("impact", {}).get("boundary")
    agenda = summary(project, packet) + [
        [title, p["topics"].get(k, "")] for k, (title, _, _) in meeting_context.TOPICS.items()
    ]
    agenda.extend(
        [
            ["项目内部", "本表按所选版本生成。拆分或补充答复后请在访谈工作区重新研判。"],
            ["编号", r["id"]],
            ["SHA-256", r["digest"]],
        ]
    )
    pending = [[v[0], v[1], v[9], v[8], r["owner"], "", "", ""] for v in rows if v[2] == "待追问"]
    refs = {i: [] for i in range(1, len(a["lines"]) + 1)}
    for f, d in zip(a["fields"], p["picks"]):
        for n in d["refs"]:
            refs[n].append(f["field"])
    edges = list(join_rows(packet))
    for j in a.get("joins", []):
        if j["line"]:
            refs[j["line"]].append(j["origin"]["table"] + " / 关联条件")
    sources = [["P" + str(i), t, "、".join(refs[i])[:5000]] for i, t in enumerate(a["lines"], 1)]
    history = [
        [
            str(rec["revision"]),
            rec["state"],
            rec["actor"],
            handover._when(rec["created"]),
            rec["note"],
            rec["digest"],
        ]
        for rec in reversed(packet["history"])
        if rec["revision"] <= r["revision"]
    ]
    return mapping_excel.write_workbook(
        [
            sheet("访谈范围", ["事项", "本轮结论"], agenda, [25, 100]),
            sheet(
                "字段决策",
                [
                    "目标字段",
                    "中文名",
                    "处理方式",
                    "来源表",
                    "来源字段",
                    "加工逻辑",
                    "取值",
                    "代码对照",
                    "原话段号",
                    "依据或追问",
                    "复核提示",
                ],
                rows,
                [24, 22, 17, 26, 24, 18, 18, 32, 22, 55, 42],
                "C2",
            ),
            sheet(
                "追问清单",
                [
                    "目标字段",
                    "中文名",
                    "待确认问题",
                    "原话段号",
                    "业务确认人",
                    "业务答复",
                    "依据编号",
                    "确认日期",
                ],
                pending,
                [24, 24, 64, 18, 18, 50, 24, 18],
                "C2",
            ),
            *(
                [
                    sheet(
                        "多源关联",
                        [
                            "来源系统",
                            "关联表",
                            "字典版本",
                            "主表",
                            "主表键",
                            "关联表键",
                            "核对状态",
                            "取值目标",
                            "原话段号",
                            "业务原话",
                            "复核提示",
                        ],
                        edges,
                        [21, 24, 15, 24, 32, 32, 20, 34, 14, 80, 54],
                        "C2",
                    )
                ]
                if edges
                else []
            ),
            sheet("原话索引", ["段号", "原话", "引用字段"], sources, [14, 100, 45]),
            sheet(
                "版本记录",
                ["修订", "状态", "经办人", "时间", "意见", "SHA-256"],
                history,
                [10, 17, 20, 26, 60, 70],
            ),
            *trial_cases.sheets(packet.get("impact", {}).get("trialArchive")),
            *(
                meeting_boundary.sheets(boundary)
                if boundary and (boundary["cases"] or boundary["alerts"])
                else []
            ),
        ]
    )


def export(project, packet, op):
    r = packet["record"]
    base = f"RegPilot-Interview-{r['series'][:8]}-R{r['revision']}"
    if op == "word":
        data = word(project, packet)
        return handover.Download(io.BytesIO(data), len(data), base + ".docx", WORD)
    return standards.download(excel(project, packet), base)
