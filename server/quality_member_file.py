"""One internal, reproducible workbook for the complete record-to-record comparison."""

from . import mapping_excel, standards
from .quality_trace_file import sheet, literal


def workbook(proof, summary, records):
    rule = proof["rule"]
    unit = summary["unit"]
    rounds = ["上轮 R" + str(summary["revisions"][0]), "本轮 R" + str(summary["revisions"][1])]
    cover = [
        ["用途", "合成演练" if proof["demo"] else "项目内部核验 · 含业务键及原始取值，限本项目授权人员"],
        ["核验规则", rule["id"] + " · " + rule["message"]],
        ["检查项", rule["check"] + " · " + rule["arg"]],
        ["核实字段", summary["target"]],
        ["联调日期", summary["day"]],
        ["输出单位", unit],
        ["测试业务键", literal(dict(zip(proof["keys"], proof["key"], strict=True)))],
        ["联调业务键", literal(dict(zip(proof["current"]["keys"], proof["current"]["key"], strict=True)))],
        ["核验范围", "本字段两轮全部组成项，含未变化项。界面筛选仅影响显示。"],
        [
            "键值说明",
            "按来源勾稽页中的键列顺序读取 JSON 数组。键值和取数原文保留前导零。计数使用 1 表示一笔。",
        ],
        [
            "匹配依据",
            "默认在相同字段组成行内按完整键匹配。跨来源只按已声明的防重组与唯一流水键匹配，且参与的每路只有一项同类取数。",
        ],
        [
            "变化口径",
            "按目标单位列示带方向贡献。本轮减上轮，仅本轮记本轮贡献，仅上轮记上轮贡献的相反数。空白侧表示该键在该笔组成内未出现。",
        ],
        [
            "合计说明",
            "各项变化可还原送测总差。"
            if summary["full"]
            else "存在留空。这里只列有据的贡献变化，不能用来替代留空的送测总额。",
        ],
        [
            "抵消说明",
            "取正向与负向变化绝对值中的较小值。请另核业务凭据，换源不代表实际迁移，单侧出现也不能直接认定新增或漏报。",
        ],
        ["同键间抵消", summary["matchedOffset"]],
        ["同键净变化", summary["matchedNet"]],
        ["仅本轮增量", summary["added"]],
        ["仅上轮扣除", summary["removed"]],
        ["核实清单", "按证据类别提供建议和空白跟踪列。线下填写，实际责任和结论须经项目复核。"],
        ["正向变化", summary["positive"]],
        ["负向变化", summary["negative"]],
        ["贡献净变动", summary["net"]],
        ["相互抵消", summary["offset"]],
        ["核对项", summary["paired"]],
        ["其中有变化", summary["changed"]],
        *summary["counts"].items(),
        ["取数核验摘要", summary["scope"]],
        ["逐笔核对摘要", summary["comparison"]],
    ]
    evidence = []
    for i, key in enumerate(("previous", "current")):
        s = proof[key]
        title = rounds[i]
        cover.append([title + " 送测", summary["totals"][i] or "留空"])
        cover.append([title + " 检查", s["outcome"]])
        evidence.extend(
            [
                [title, "质量底稿", "", s["qualityId"], s["line"], s["qualitySha"]],
                [title, "送测文件", "", s["file"], s["line"], s["fileSha"]],
                [title, "联调", "", s["run"], s["seq"], s["etlSha"]],
                [title, "工作簿", "", s["scene"] + " · " + s["table"], "V" + str(s["version"]), s["digest"]],
            ]
        )
        if m := s.get("merge"):
            evidence.append([title, "合并送测", "", m["id"], s["pos"], m["sha"]])
    terms = []
    for term in summary["refs"]:
        terms.append(
            [
                term["ref"],
                term["alias"],
                term["system"],
                term["physical"],
                term["role"],
                term["column"],
                term["op"],
                "加" if term["sign"] == 1 else "减",
                term["unit"],
                unit,
                literal(term["keys"]),
                term["group"] or "仅同组成项",
                *term["counts"],
                *term["totals"],
                *term["states"],
            ]
        )
        for title, src in zip(rounds, term["sources"], strict=True):
            evidence.append([title, "输入材料", term["ref"], src["name"], src["sheet"], src["sha"]])

    def item(v):
        return [v["ref"], v["line"], literal(v["raw"]), v["amount"]] if v else [""] * 4

    def detail():
        for r in records:
            yield [
                r["status"],
                literal(r["keys"]),
                r["group"],
                *item(r["previous"]),
                *item(r["current"]),
                r["change"],
            ]

    data = mapping_excel.write_workbook(
        [
            sheet("核对范围", ["项目内部核验", "依据或结果"], cover, [24, 96]),
            sheet(
                "来源勾稽",
                [
                    "组成行",
                    "来源",
                    "系统",
                    "物理表",
                    "角色",
                    "绑定列",
                    "取法",
                    "方向",
                    "原单位",
                    "目标单位",
                    "键列（有序）",
                    "匹配范围",
                    "上轮笔数",
                    "本轮笔数",
                    "上轮贡献",
                    "本轮贡献",
                    "上轮处理",
                    "本轮处理",
                ],
                terms,
                [12, 18, 22, 26, 14, 25, 14, 11, 12, 13, 54, 22, 14, 14, 23, 23, 19, 19],
            ),
            sheet(
                "逐笔对照",
                [
                    "变动类型",
                    "原始键值（有序）",
                    "跨源防重组",
                    "上轮组成行",
                    "上轮原行",
                    "上轮原文",
                    "上轮贡献",
                    "本轮组成行",
                    "本轮原行",
                    "本轮原文",
                    "本轮贡献",
                    "贡献变化（" + unit + "）",
                ],
                detail(),
                [18, 55, 23, 15, 14, 23, 23, 15, 14, 23, 23, 25],
            ),
            sheet(
                "核实清单",
                [
                    "变动类型",
                    "项数",
                    "建议核实岗",
                    "核查动作",
                    "建议索取凭据",
                    "经办人（填）",
                    "约定日期（填）",
                    "实际证据位置（填）",
                    "核实结论（填）",
                    "复核人（填）",
                ],
                [
                    [t["category"], t["count"], t["owner"], t["action"], t["sources"], "", "", "", "", ""]
                    for t in summary["checklist"]
                ],
                [18, 10, 21, 59, 59, 18, 18, 40, 48, 19],
            ),
            sheet(
                "归档证据",
                ["轮次", "证据", "组成行", "标识或文件", "位置", "SHA-256"],
                evidence,
                [15, 18, 12, 52, 23, 69],
            ),
        ]
    )
    return standards.download(data, "RegPilot-QA-Contributions-" + summary["comparison"][:12])
