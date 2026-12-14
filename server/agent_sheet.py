"""Project-internal, blocked-by-default IT-Mapping proposal and traceable expert worksheet."""

from __future__ import annotations
from . import blueprint, etl_design, mapping_excel, standards
from .meeting_export import sheet


def relation(pairs):
    return "、".join(v["left"] + " = " + v["right"] for v in pairs)


def where(item):
    return item["system"] + " / " + item["table"] + "." + item["column"]["field"]


def register(directory, t, c):
    directory[t["asset"] if "asset" in t else t["system"], t["table"], c["field"]] = [
        t["system"],
        t["table"],
        c["field"],
        c["name"],
        c["type"],
        t.get("tableLabel", t.get("label", "")),
        "",
        "",
        c["nullable"],
    ]


def candidate_sheet(rows):
    return sheet(
        "候选依据",
        [
            "场景",
            "目标字段",
            "选择序号",
            "角色",
            "系统",
            "字典版本",
            "表",
            "列",
            "含义",
            "类型",
            "字典行",
            "命中依据",
            "候选规则",
            "关联或分组键",
            "风险",
            "候选编号",
        ],
        rows,
        [20, 23, 12, 11, 20, 13, 27, 27, 35, 19, 10, 26, 20, 54, 50, 29],
        "C2",
    )


def export(data):
    pins = data["pins"]
    layout = blueprint.empty()
    layout["目标表目录"].append([pins["target"], pins["table"], pins["label"], "", ""])
    for t in data["targets"]:
        layout["目标字段"].append(
            [
                pins["target"],
                t["id"],
                t["field"],
                t["name"],
                t["type"],
                t["key"],
                t["required"],
                t["domain"],
                t["usage"],
            ]
        )
    reviews = []
    assemblies = []
    relations = []
    cases = []
    directory = {}
    for b in data["branches"]:
        sid = b["id"]
        main = b["main"]
        scope = data["review"]["scopes"].get(sid, {})
        layout["取数场景"].append(
            [sid, pins["target"], main["system"] + " · " + (main["label"] or main["table"]), "", ""]
        )
        relations.append(
            [
                sid,
                "主表",
                main["system"],
                main["table"],
                "主键声明 " + "、".join(main["keys"]),
                "、".join(b["risks"]) or "核实出数范围和时点",
                scope.get("decision", "待评审"),
                scope.get("where", ""),
                scope.get("note", ""),
                scope.get("actor", ""),
                scope.get("evidence", ""),
            ]
        )
        for v in b["related"]:
            relations.append(
                [
                    sid,
                    v["role"],
                    v["system"],
                    v["table"],
                    relation(v["join"]) or "未识别完整键",
                    "确认同键唯一与生效日"
                    if v["role"] == "关联"
                    else "需先按主表粒度汇总，确认单位、重复与冲销",
                ]
            )
        detail = {r["id"]: r for r in b["related"]}
        rules = {r["source"]: r for r in scope.get("layout", {}).get("lanes", [])}
        own = []
        requested = {}
        for t, item in zip(data["targets"], b["rows"], strict=True):
            top = next((opt for opt in item["options"] if opt["id"] == item["proposed"]), None)
            offered = [""] * 4
            if top:
                c = top["column"]
                register(directory, top, c)
                offered = [top["system"], top["table"], c["field"], top["rule"]]
                if top["route"] == "关联":
                    requested[top["source"]] = top
            lane = [
                sid,
                t["id"],
                *offered,
                "",
                "",
                "",
                "",
                "",
                "",
                "分析初稿 · " + item["status"] + (" · 参考已停用" if data.get("withdrawn") else ""),
                "专家逐项评审",
                str(len(reviews) + 2),
            ]
            if top and top["route"] == "主表":
                own.append(lane)
            layout["字段映射"].append(lane)
            tag = etl_design.interview_question(sid, t["id"])
            layout["访谈问题"].append([tag, pins["table"], t["field"], item["ask"], "", "待确认", ""])
            reviews.append(
                [
                    sid,
                    t["field"],
                    t["name"],
                    item["status"],
                    where(top) if top else "",
                    top["rule"] if top else "",
                    item["ask"],
                    "",
                    "",
                    "",
                    "",
                    "",
                    tag,
                ]
            )
            decision = scope.get("fields", {}).get(t["id"])
            if decision:
                key = next(
                    (str(i) for i, v in enumerate(item["options"], 1) if v["id"] == decision["option"]), ""
                )
                if decision.get("assembly"):
                    key = "组合评审"
                    for v in decision["assembly"]["terms"] + decision["assembly"]["skipped"]:
                        source = detail[v["source"]]
                        cfg = rules.get(v["source"], {})
                        omitted = bool(v.get("exclude"))
                        assemblies.append(
                            [
                                sid,
                                t["field"],
                                v["alias"],
                                source["system"],
                                "V" + str(source["version"]),
                                source["table"],
                                v.get("column", ""),
                                "排除" if omitted else v["op"],
                                v.get("direction", ""),
                                v.get("unit", ""),
                                v.get("targetUnit", ""),
                                relation(source["join"]),
                                "" if omitted else "、".join(cfg["identity"]),
                                "" if omitted else cfg["where"],
                                "" if omitted else cfg["missing"],
                                "" if omitted else cfg["extra"],
                                "" if omitted else scope["layout"]["duplicates"],
                                v.get("exclude", ""),
                                decision["actor"],
                                decision["evidence"],
                                str(decision["revision"]),
                            ]
                        )
                reviews[-1][7:12] = [
                    decision["decision"],
                    key,
                    decision["note"],
                    decision["actor"],
                    decision["evidence"],
                ]
            elif scope.get("decision") in ("排除", "退回"):
                reviews[-1][7] = "场景" + scope["decision"]
            for i, c in enumerate(item["options"], 1):
                col = c["column"]
                cases.append(
                    [
                        sid,
                        t["field"],
                        str(i),
                        c["route"],
                        c["system"],
                        str(c["version"]),
                        c["table"],
                        col["field"],
                        col["name"],
                        col["type"],
                        str(col["line"]),
                        c["why"] + (" · 已停用" if data.get("withdrawn") and c.get("support") else ""),
                        c["rule"],
                        relation(c["join"]),
                        "、".join(c["risks"]),
                        c["id"],
                    ]
                )
        # Render only unambiguous associations in the draft. Every cell has a linked open interview.
        for lane, pick in zip(own, requested.values()):
            if (
                pick["table"].casefold() == main["table"].casefold()
                or sum(1 for t in requested.values() if t["table"].casefold() == pick["table"].casefold()) > 1
            ):
                continue
            lane[8] = pick["table"]
            lane[10:12] = [",".join(v[side] for v in pick["join"]) for side in ("left", "right")]
            for source in b["related"]:
                if source["id"] == pick["source"]:
                    for col in source.get("keyEvidence", []):
                        register(directory, main, col["left"])
                        register(directory, pick, col["right"])
    layout["源字段目录"].extend(directory.values())
    layout["填写说明"][1:1] = [
        ["用途", "仅用于项目内部评审。此表为选定目标的分析稿，场景边界未确认，不能覆盖已有全簿。"],
        [
            "核实",
            "每个目标均保留待确认问题。多列、汇总或缺证字段留空。先核对来源关系和字典版本，再由专家留存意见。",
        ],
        ["状态", "工作簿、字典与分析时相同" if data["current"] else "原工作簿或字典已更新，仅供历史查阅"],
        ["工作簿", "V" + str(pins["version"]) + " · " + pins["digest"]],
        ["分析编号", data["id"]],
        ["分析摘要", data["digest"]],
        ["业务说明", pins["purpose"]],
        [
            "评审进度",
            data["review"]["phase"]
            + " · 第 "
            + str(data["review"]["revision"])
            + " 次意见。前八张保留原分析建议，实际决定见专家逐项评审、场景关系及项目新版本。",
        ],
    ]
    tabs = blueprint.sheets(layout)
    tabs[3].update(widths=[22, 16, 19, 24, 26, 15, 16, 16, 22, 20, 35, 35, 37, 24, 12])
    tabs[6].update(widths=[28, 24, 24, 64, 18, 14, 36])
    tabs[7].update(widths=[24, 104])
    review = sheet(
        "专家逐项评审",
        [
            "场景",
            "目标字段",
            "业务含义",
            "疑点类型",
            "首选取数",
            "建议规则",
            "访谈追问",
            "评审意见",
            "选用序号",
            "口径依据",
            "专家",
            "凭据位置",
            "问题编号",
        ],
        reviews,
        [22, 23, 25, 16, 46, 16, 62, 30, 13, 52, 19, 42, 26],
        "C2",
    )
    tabs.append(review | dict(entry="parts"))
    tabs.append(
        sheet(
            "场景关系",
            [
                "场景",
                "作用",
                "系统",
                "表",
                "关联或分组依据",
                "核实要点",
                "评审结论",
                "主表条件",
                "口径依据",
                "专家",
                "凭据位置",
            ],
            relations,
            [23, 15, 22, 30, 68, 58, 16, 42, 50, 20, 35],
        )
    )
    for i in range(0, max(1, len(cases)), 18000):
        item = candidate_sheet(cases[i : i + 18000])
        if i:
            item["name"] += str(i // 18000 + 1)
        tabs.append(item)
    tabs.append(
        sheet(
            "字典版本",
            ["系统", "版本", "摘要"],
            [[a["system"], str(a["version"]), a["digest"]] for a in pins["assets"]],
            [32, 14, 70],
        )
    )
    if assemblies:
        tabs.append(
            sheet(
                "组合评审",
                [
                    "场景",
                    "目标字段",
                    "来源代号",
                    "系统",
                    "字典版",
                    "表",
                    "金额列",
                    "取法",
                    "方向",
                    "来源单位",
                    "目标单位",
                    "分组键",
                    "流水唯一键",
                    "过滤",
                    "未命中",
                    "选外",
                    "防重",
                    "排除依据",
                    "专家",
                    "凭据",
                    "评审次序",
                ],
                assemblies,
                [20, 22, 13, 21, 10, 22, 25, 12, 10, 12, 12, 58, 40, 34, 13, 12, 14, 33, 18, 38, 12],
                "D2",
            )
        )
    tabs.extend(recipes(data))
    return standards.download(
        mapping_excel.write_workbook(tabs), "RegPilot-Mapping-Proposal-" + data["id"][:10]
    )


def recipes(data):
    from . import prior_recipes

    rows = []
    for b in data["branches"]:
        prior = b.get("prior") or {}
        choice = prior.get("recipe")
        if not choice:
            continue
        catalog = {lane["id"]: lane for lane in choice["lanes"]}
        review = prior_recipes.reconcile(b, data["review"]["scopes"].get(b["id"]))
        reviewed = {v["field"]: v for v in review.get("fields", [])}

        def add(item, key, rule, source, sign="", unit="", dest=""):
            lane = catalog[key]
            result = reviewed.get(item["field"], {})
            rows.append(
                [
                    b["id"],
                    prior["product"],
                    prior["edition"],
                    prior["topic"],
                    str(choice["count"]),
                    "已停用"
                    if data.get("withdrawn")
                    else "分析基线已变化"
                    if not data.get("current")
                    else "仅供评审",
                    "有分歧" if item["field"] in prior["disputed"] else "",
                    item["column"],
                    item["label"],
                    lane["system"],
                    lane["table"],
                    source,
                    rule,
                    sign,
                    unit,
                    dest,
                    relation(lane["join"]),
                    ", ".join(lane["identity"]),
                    lane["where"] or "全量",
                    lane["missing"],
                    lane["extra"],
                    choice["duplicates"] if lane["role"] == "明细" else "",
                    str(len(item.get("pending", []))),
                    result.get("state", "未纳入评审"),
                    "、".join(result.get("changes", [])),
                    choice["id"],
                ]
            )

        for item in choice["direct"]:
            add(item, item["source"], item["rule"], item["origin"])
        for item in choice["fields"]:
            for key, v in item["picks"].items():
                add(item, key, item["op"], v["column"], v["direction"], v["unit"], item["unit"])
    if not rows:
        return []
    return [
        sheet(
            "验收组合参考",
            [
                "场景",
                "主表产品",
                "产品版本",
                "业务场景",
                "验收项目数",
                "引用状态",
                "历史分歧",
                "目标字段",
                "业务名",
                "本项目系统",
                "物理表",
                "来源列",
                "取法",
                "方向",
                "单位",
                "目标单位",
                "关联键",
                "流水键",
                "日期范围",
                "无记录",
                "选外行",
                "流水编号",
                "另待核路数",
                "评审结果",
                "本地差别",
                "参考指纹",
            ],
            rows,
            [
                22,
                18,
                16,
                18,
                14,
                19,
                14,
                25,
                24,
                20,
                24,
                24,
                15,
                10,
                12,
                12,
                52,
                42,
                30,
                12,
                12,
                18,
                17,
                17,
                36,
                68,
            ],
            "D2",
        )
    ]
