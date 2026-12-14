"""Internal rule documentation is generated from one frozen edition and its project-local audit receipts."""

from __future__ import annotations

import base64
import io
import json
import time
from . import (
    handover,
    mapping_excel,
    quality_plan,
    rule_conditions,
    report,
    rule_parse,
    standards,
    quality_population,
    quality_roster,
)
from .meeting_export import WORD

NAMES = {r[0]: r[1] for r in quality_plan.TYPES}


def facts(name, d):
    h, a, p = d["record"], d["analysis"], d["plan"]
    doc = a["document"]
    items = d["proof"]
    keys = " + ".join(p["keys"]) or "未配置"
    return [
        ["项目", name],
        ["名称", h["title"]],
        ["当前状态", h["state"] + (" · 合成演练" if h["demo"] else "")],
        ["版本", f"R{h['revision']} / {h['id']}"],
        ["发文", doc["title"]],
        ["原文范围", f"第 {a['source']['start']} 至 {a['source']['end']} 段 / 共 {doc['total']} 段"],
        ["适用对象", h["object"]],
        ["适用期间", (p["start"] or "未定") + " 至 " + (p["end"] or "未指定")],
        ["适用范围", p["scope"] or "未填写"],
        ["业务键", keys],
        [
            "规则与用例",
            f"{h['nrules']} 条执行规则 / {h['ncases']} 个预期已验证用例" if items else "草稿，尚未发布",
        ],
        ["人工核验", "、".join(items["manual"]) or "无" if items else "待核实"],
        ["当前提醒", d["stale"] or "请按发文、数据版本和适用期核实"],
        ["生成时间", handover._when(int(time.time()))],
        ["原文摘要", doc["digest"]],
        ["字段摘要", a["target"]["digest"]],
        ["版本 SHA-256", h["digest"]],
        *(quality_population.describe(p["population"]) if p.get("population") else []),
    ]


def matched(d):
    return zip(d["analysis"]["items"], d["plan"]["items"], strict=True)


def effect_name(rule):
    if not rule:
        return "无"
    parts = [
        rule["id"],
        rule["field"],
        NAMES.get(rule["check"], rule["check"]),
        rule["arg"],
        rule["level"],
        "跳过空值" if rule["skipBlank"] else "含空值",
    ]
    return " · ".join(x for x in parts if x)


def effect_tables(d, effects):
    basis = {item["ref"]: item["reason"] for item in d["plan"]["items"]}
    changes = []
    samples = []
    for item in effects["items"]:
        result = item.get("result", {})
        changes.append(
            [
                item["ref"],
                item["status"],
                item["mode"],
                effect_name(item["candidate"]),
                effect_name(item["proposed"]),
                *[result.get(k, "") for k in ("tested", "fewer", "more", "scope")],
                basis[item["ref"]],
            ]
        )
        for sample in result.get("samples", []):
            samples.append(
                [
                    item["ref"],
                    item["candidate"]["id"],
                    item["proposed"]["id"],
                    sample["kind"],
                    sample["label"],
                    json.dumps(sample["values"], ensure_ascii=False),
                    sample["before"],
                    sample["after"],
                    json.dumps(sample["others"], ensure_ascii=False) if sample["others"] else "",
                ]
            )
    return [
        handover._sheet(
            "初选口径变化",
            [
                "段号",
                "动作",
                "处置",
                "原文初选",
                "本版规则",
                "合成样本数",
                "减少命中",
                "增加命中",
                "适用变化",
                "业务依据",
            ],
            changes,
            [13, 20, 15, 64, 64, 17, 14, 14, 14, 52],
        ),
        handover._sheet(
            "差异样例",
            [
                "段号",
                "原规则",
                "本版规则",
                "分类",
                "样例来源",
                "合成字段值",
                "初选结果",
                "本版结果",
                "同组其他样例",
            ],
            samples,
            [13, 25, 25, 17, 32, 72, 19, 19, 72],
        ),
    ]


def sheets(name, d):
    a = d["analysis"]
    proof = d["proof"]
    header = handover._sheet
    tabs = [header("版本与范围", ["项目", "值"], facts(name, d), [25, 90])]
    tabs.append(
        header(
            "条款与处置",
            ["段号", "条号", "原文行", "PDF 页", "原话", "处理", "依据", "规则编号", "人工确认", "追踪编号"],
            [
                [
                    c["id"],
                    c["article"],
                    c["line"],
                    (c.get("pdf") or {}).get("number"),
                    c["text"],
                    entry["mode"],
                    entry["reason"],
                    "、".join(v["id"] for v in entry["rules"]) if entry["mode"] == "执行" else "",
                    "是" if entry["ack"] else "否",
                    c["item"],
                ]
                for c, entry in matched(d)
            ],
            [14, 16, 12, 12, 80, 16, 58, 32, 15, 37],
        )
    )
    tabs.append(
        header(
            "目标定义",
            ["字段", "含义", "类型", "定义主键", "本版业务键"],
            [
                [
                    r["field"],
                    r["name"],
                    r["type"],
                    "Y" if r["key"] else "N",
                    "Y" if r["field"] in d["plan"]["keys"] else "N",
                ]
                for r in a["target"]["fields"]
            ],
            [29, 43, 22, 13, 15],
        )
    )
    if proof:
        tabs.append(quality_plan.rule_sheet(quality_plan.rows(proof["plan"]["rules"])))
        if proof.get("effects"):
            tabs.extend(effect_tables(d, proof["effects"]))
        rows = []
        for rule in proof["tests"]["items"]:
            for case in rule["cases"]:
                # JSON preserves leading zeroes, leading/trailing blanks and full precision.
                rows.append(
                    [
                        rule["id"],
                        "人工设计" if case["custom"] else "自动生成",
                        case["name"],
                        json.dumps(case["values"], ensure_ascii=False),
                        case["want"],
                        case["actual"],
                        "一致" if case["passed"] else "有差异",
                        case["reason"],
                    ]
                )
        tabs.append(
            header(
                "造数验证",
                ["规则", "来源", "用例", "输入值或长度摘要", "预期", "实际", "核验", "命中原因"],
                rows,
                [24, 15, 26, 74, 13, 13, 14, 54],
            )
        )
    tabs.append(
        header(
            "审核过程",
            ["时间", "状态", "操作人", "说明"],
            [[handover._when(r["created"]), r["state"], r["actor"], r["note"]] for r in d["events"]],
            [23, 17, 20, 75],
        )
    )
    executions = []
    for r in d["runs"]:
        for count in r["counts"]:
            t = r["tickets"].get(count["id"], {})
            condition = r.get("conditions", {}).get(count["id"])
            check = next(
                (v.get("check", "") for v in d["proof"]["plan"]["rules"] if v["id"] == count["id"]), ""
            )
            executions.append(
                [
                    r["day"],
                    r["id"],
                    r["revision"],
                    "演练" if r["demo"] else "项目",
                    r["file"],
                    count["id"],
                    count["checked"],
                    count["skipped"],
                    count["failed"],
                    t.get("id"),
                    t.get("owner"),
                    t.get("state"),
                    r["sha"],
                    *(
                        [condition.get(k, 0) for k in ("triggered", "inactive", "exempt", "unknown", "holds")]
                        if condition
                        else [
                            "旧版待复测" if check in rule_conditions.CONDITIONAL else "",
                            "",
                            "",
                            "",
                            "",
                        ]
                    ),
                ]
            )
    tabs.append(
        header(
            "测试与当前问题",
            [
                "报告日",
                "测试编号",
                "轮次",
                "用途",
                "材料",
                "规则",
                "执行",
                "跳过",
                "命中",
                "问题编号",
                "当前负责人",
                "当前状态",
                "底稿 SHA-256",
                "实际触发",
                "未触发",
                "符合例外",
                "触发值待核",
                "历史异常未重验",
            ],
            executions,
            [16, 38, 12, 12, 38, 23, 15, 14, 14, 42, 21, 17, 72, 16, 14, 14, 16, 20],
        )
    )
    if spec := (d["plan"].get("population") or {}).get("roster"):
        tabs.append(quality_roster.sheet(header, spec))
    return tabs


def word(name, d):
    h = d["record"]
    proof = d["proof"]
    checks = {row["id"]: row for row in (proof["tests"]["items"] if proof else [])}
    info = facts(name, d)
    blocks = [
        ("title", "数据质量规则说明书"),
        ("meta", f"{name}    /    项目内部    /    {h['state']}    /    R{h['revision']}"),
        ("p", h["title"]),
        ("table", (["项目", "说明"], info[2:14], [2050, 7650])),
        *(
            [
                (
                    "table",
                    (
                        ["材料范围核对", "条件"],
                        quality_population.describe(d["plan"]["population"]),
                        [2250, 7450],
                    ),
                )
            ]
            if d["plan"].get("population")
            else []
        ),
        (
            "p",
            "本说明记录选定条款的检查方法及其适用范围。合成样本仅核验程序行为。通过技术检查后仍须完成业务核实和未覆盖条款的人工检查。",
        ),
    ]
    if proof and (effects := proof.get("effects")):
        blocks.extend(
            [
                ("section", "相对原文初选的口径变化"),
                (
                    "p",
                    f"修改 {effects['modified']} 项，移出自动检查 {effects['removed']} 项，新增 {effects['added']} 项。对 {effects['tested']} 个合成样本进行双向验算，减少命中 {effects['fewer']} 个，增加命中 {effects['more']} 个，适用变化 {effects['scope']} 个。这些是单项规则的示例表现，实际影响须用获批数据另测。",
                ),
                ("p", "逐项变化与差异样例见同一版本的内部 Excel 核验表。每种变化每项最多展示三个样例。"),
            ]
        )
        rows = [
            [e["ref"], e["status"], effect_name(e["candidate"]), effect_name(e["proposed"])]
            for e in effects["items"]
        ]
        blocks.append(("table", (["段号", "调整", "原文初选", "本版规则"], rows, [1100, 1500, 3550, 3550])))
        rows = []
        for e in effects["items"]:
            seen = set()
            for sample in e.get("result", {}).get("samples", []):
                if sample["kind"] in seen or len(rows) >= 8:
                    continue
                seen.add(sample["kind"])
                text = "，".join(
                    k + "=" + json.dumps(v, ensure_ascii=False).replace(" ", r"\u0020")
                    for k, v in sample["values"].items()
                )
                if not sample["reusable"] or len(text) > 180:
                    text = "长值或整组输入见核验表"
                rows.append([e["ref"], sample["kind"], text, sample["before"], sample["after"]])
        if rows:
            blocks.append(
                ("keep-meta", "差异样例摘录 · 每项每类一例，最多八例。双引号保留文本边界，\\u0020 表示空格。")
            )
            blocks.append(
                (
                    "table",
                    (["段号", "变化", "合成输入", "初选", "本版"], rows, [1100, 1500, 3800, 1650, 1650]),
                )
            )
    blocks.append(("section", "条款、执行条件与例外"))
    for c, entry in matched(d):
        pdf = c.get("pdf")
        page = f" · PDF 第 {pdf['number']} 页" if pdf else ""
        blocks.append(
            (
                "keep-meta",
                f"{c['id']}    {c['article']}    原文第 {c['line']} 行{page}    /    {entry['mode']}",
            )
        )
        blocks.append(("keep-p" if entry["reason"] or entry["mode"] == "执行" else "p", c["text"]))
        if entry["reason"]:
            blocks.append(("keep-item" if entry["mode"] == "执行" else "item", "依据　" + entry["reason"]))
        if entry["mode"] == "执行":
            for r in entry["rules"]:
                test = checks.get(r["id"])
                result = (
                    f"　用例 {len(test['cases'])} 个，预期差异 {test['failed']} 个" if test else "　未预检"
                )
                details = " / ".join(
                    v
                    for v in (
                        r["id"],
                        r["field"],
                        NAMES.get(r["check"], r["check"]),
                        r["arg"],
                        r["level"],
                        "空值跳过" if r["skipBlank"] else "含空值",
                    )
                    if v
                )
                blocks.extend(
                    [("keep-item", details), ("p", rule_parse.WHY.get(r["check"], "待确认") + result)]
                )
    reminders = [
        v
        for v in (proof or {}).get("alerts", [])
        if not (proof.get("effects") and v.startswith("相对原文初选，"))
    ]
    if reminders:
        blocks.append(("section", "复核提示"))
        blocks.extend(("item", v) for v in reminders)
    blocks.append(("section", "审核与执行记录"))
    for event in d["events"]:
        blocks.append(
            (
                "p",
                f"{handover._when(event['created'])}    {event['actor']}    {event['state']}    {event['note']}",
            )
        )
    if d["runs"]:
        rows = [
            [
                r["day"],
                "R" + str(r["revision"]),
                r["file"] + (" · 合成" if r["demo"] else ""),
                str(r["rows"]),
                str(r["issues"]),
                r["id"][:10],
            ]
            for r in d["runs"]
            if r["state"] == "ready"
        ]
        blocks.append(
            (
                "table",
                (
                    ["报告日", "轮次", "材料", "记录", "命中", "测试短号"],
                    rows,
                    [1500, 850, 3000, 1100, 1200, 2050],
                ),
            )
        )
        blocks.append(("meta", "仅列最近 120 轮中的已完成测试，签收与整改状态请查看项目原始记录。"))
    else:
        blocks.append(("p", "该版本暂无关联测试。"))
    blocks.extend([("section", "依据摘要"), *(("meta", k + "　" + v) for k, v in info[14:])])
    for i, (tag, value) in enumerate(blocks):
        if tag != "table":
            blocks[i] = (tag, report._text(value))
        else:
            headers, rows, widths = value
            blocks[i] = (tag, (headers, [[report._text(c) for c in row] for row in rows], widths))
    return base64.b64decode(report._docx(blocks, "RegPilot    /    质量规则    /    项目内部"))


def export(name, d, op):
    h = d["record"]
    if op == "template":
        if h["state"] != "已发布" or d["stale"]:
            raise ValueError("请从当前可用的已发布版本导出")
        return quality_plan.xlsx(d["proof"]["plan"]["rules"])
    base = f"RegPilot-Rulebook-{h['series'][:8]}-R{h['revision']}"
    if op == "word":
        data = word(name, d)
        return handover.Download(io.BytesIO(data), len(data), base + ".docx", WORD)
    return standards.download(mapping_excel.write_workbook(sheets(name, d)), base)
