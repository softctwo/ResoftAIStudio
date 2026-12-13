"""Append project-confidential provenance and a targeted follow-up checklist to an investigation."""

from .meeting_export import sheet
from .delta_mapping import short


def header(t):
    c = t["config"]
    return f"{t['name']} · V{c['version']} · {t['scene']} · 取数场景第 {t['sceneRow']} 行"


def disposition(i):
    d = i["decision"]
    if i["pending"] or d and d["action"] == "待追问":
        return "待追问"
    if not d or not d["quotes"] or not d["ack"]:
        return "未找到已核实的引文"
    if d["differences"]:
        return "与访谈入版定义有差异"
    return "与访谈入版定义一致"


def exhibits(t):
    mapping = []
    proof = []
    actions = []
    m = t["meeting"]
    for i in t["items"]:
        c, r = i["column"], i["mapping"]
        code = r["table"] + "." + r["field"]
        mapping.append(
            [
                c["left"],
                c["right"],
                c["kind"],
                str(c["count"]),
                i["match"],
                code,
                r["label"],
                r["dataType"],
                str(r["row"]),
                str(r["line"]),
                r["system"],
                r["source"],
                r["sourceName"],
                r["sourceType"],
                r["rule"],
                r["constant"],
                r["dictionary"],
                " · ".join(x for x in (r["relatedSystem"], r["related"]) if x),
                " = ".join(r["join"]),
                disposition(i),
                "、".join(i["differences"]) or "一致",
                "\n".join(f"{v['old']} → {v['new']}" for v in i["changed"]),
                r["memo"],
                r["originalSheet"],
                r["originalRow"],
                r["fingerprint"],
            ]
        )
        d = i["decision"]
        if d and m:
            for q in d["quotes"] or [None]:
                proof.append(
                    [
                        c["left"],
                        code,
                        "访谈",
                        m["title"],
                        "V" + str(m["version"]),
                        m["day"],
                        m["owner"],
                        m["actor"],
                        d["action"],
                        d["note"],
                        f"P{q['index']}" if q else "",
                        q["text"] if q else "",
                        "、".join(d["differences"]),
                        m["digest"],
                    ]
                )
        reply = i["reply"]
        if reply:
            proof.append(
                [
                    c["left"],
                    code,
                    "问卷",
                    reply["title"],
                    "V" + str(reply["version"]),
                    "",
                    reply["owner"],
                    reply["actor"],
                    "采纳回函",
                    reply["note"],
                    "",
                    short("\n".join(x["name"] + " · " + x["new"] for x in reply["changed"]), 16000),
                    "历史答复，仅供回查",
                    reply["id"],
                ]
            )
        for check in i["checks"]:
            actions.append([c["left"], code, r["source"], check["team"], check["step"], "", "", "", "", ""])
    titles = [
        "本次列",
        "基准列",
        "核查对象",
        "原差异处数",
        "对应依据",
        "目标字段",
        "目标中文名",
        "目标类型",
        "字段映射行",
        "目标字段行",
        "源系统",
        "源表字段",
        "源业务名",
        "源类型",
        "加工规则",
        "常量或默认值",
        "字典编号",
        "关联或备选字段",
        "关联键",
        "访谈核对",
        "与对照版差异",
        "对应变化",
        "工作簿备注",
        "原始表页",
        "原始行",
        "取数摘要",
    ]
    tabs = [
        sheet(
            "取数反查",
            titles,
            mapping,
            [
                25,
                25,
                14,
                16,
                38,
                44,
                25,
                22,
                15,
                15,
                26,
                43,
                23,
                18,
                22,
                25,
                23,
                40,
                45,
                35,
                44,
                50,
                50,
                24,
                14,
                70,
            ],
            "C2",
        ),
        sheet(
            "取数版本",
            ["核实项", "登记内容"],
            [
                ["关联版本", header(t)],
                ["对照版本", "V" + str(t["config"]["against"])],
                ["经办依据", t["basis"]],
                ["过滤条件", t["predicate"] or "未设置"],
                ["结构预检", "通过" if t["ready"] else "未通过 · " + t["reason"]],
                [
                    "使用范围",
                    "工作簿定义仅说明取数约定。仍须核对运行日志、发布记录和源数据，不据此直接认定原因。",
                ],
                ["工作簿摘要", t["digest"]],
                ["对照版摘要", t["againstDigest"]],
                ["反查摘要", t["stamp"]],
            ],
            [22, 102],
        ),
        sheet(
            "回访与复验",
            [
                "本次列",
                "目标字段",
                "取数来源",
                "建议岗位",
                "待核事项",
                "指派人员",
                "计划日期",
                "核实结果",
                "证据位置",
                "复核人",
            ],
            actions,
            [20, 36, 36, 16, 68, 17, 17, 48, 40, 17],
            "C2",
        ),
    ]
    if proof:
        tabs.append(
            sheet(
                "访谈引用",
                [
                    "本次列",
                    "目标字段",
                    "渠道",
                    "主题",
                    "入版",
                    "访谈日期",
                    "业务联系人",
                    "经办或复核",
                    "决定",
                    "说明",
                    "段落",
                    "原文或回函变更",
                    "差异说明",
                    "原访谈摘要或回填编号",
                ],
                proof,
                [25, 40, 13, 32, 12, 18, 25, 23, 20, 40, 12, 90, 40, 72],
                "B2",
            )
        )
    return tabs


def narrative(t):
    blocks = [
        ("section", "从差异反查取数与访谈依据"),
        ("p", header(t)),
        ("p", "版本核对依据　" + t["basis"]),
        (
            "p",
            f"对照 V{t['config']['against']}，共核对 {len(t['items'])} 列，{t['changed']} 列存在定义差异，{t['matched']} 列有一致的已入版访谈引文。",
        ),
        ("meta", "工作簿仅说明项目约定，实际运行版本、取数结果和责任仍须用作业日志和凭据核实。"),
    ]
    for i in t["items"]:
        c, r = i["column"], i["mapping"]
        title = f"{c['left']} → {r['table']}.{r['field']}　字段映射第 {r['row']} 行"
        note = " · ".join(x for x in [r["system"], r["source"], r["rule"], disposition(i)] if x)
        blocks.extend([("item", title), ("p", note)])
        if i["differences"]:
            blocks.append(("p", "变更范围　" + "、".join(i["differences"])))
        if i["decision"] and i["decision"]["quotes"]:
            m = t["meeting"]
            q = i["decision"]["quotes"][0]
            blocks.append(("p", f"{m['title']} · {m['day']} · P{q['index']}　{q['text']}"))
    blocks.append(("meta", "逐列依据和待核事项见调查表「取数反查」「回访与复验」。反查摘要 " + t["stamp"]))
    return blocks
