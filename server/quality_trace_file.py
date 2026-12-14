"""A project-private workbook for a single inspected QA key. Cells are inert strings."""

import json
from . import mapping_excel, standards


def sheet(name, header, values, widths):
    rows = [header] + [["" if value is None else str(value) for value in row] for row in values]
    return dict(name=name, rows=rows, headerRow=1, freeze="B2", widths=widths)


def literal(value):
    # Spaces stay visible, null is distinct from the empty string, leading zeros survive.
    text = json.dumps(value, ensure_ascii=False)
    return "".join(f"\\u{ord(c):04x}" if not c.isprintable() and ord(c) <= 65535 else c for c in text)


def workbook(p):
    rule = p["rule"]
    meta = [
        [
            "资料范围",
            "项目内部质量核验 · 合成演练" if p["demo"] else "项目内部质量核验 · 含业务原值，请勿跨项目传递",
        ],
        ["规则", rule["id"] + " · " + rule["message"]],
        ["检查项", rule["check"] + " · " + rule["arg"]],
        ["被检字段", rule["field"]],
        ["测试业务键", literal(p["keys"])],
        ["原码", literal(p["key"]) if p["key"] else "未唯一对齐，按原行核对"],
        ["核验摘要", p["stamp"]],
        [
            "取值说明",
            "值用 JSON 字符串表示，空串为两个双引号。null 表示未匹配。长值仅展示前 600 字，变化判断和核验摘要使用完整值。",
        ],
        [
            "适用范围",
            "仅显示本规则引用的字段。组合项按路列出小计与笔数，逐笔原行请在对应联调内查看。变化线索须与业务凭证复核。",
        ],
    ]
    if ref := p.get("book"):
        link = ref["link"]
        meta.extend(
            [
                ["规则版本", ref["title"] + " · R" + str(ref["revision"]) + " · " + ref["day"]],
                ["规则版本摘要", ref["digest"]],
                ["条款", ref["reference"] + " · " + link["ref"] + " · 第 " + str(link["line"]) + " 行"],
                ["原文", link["text"]],
                ["核对依据", link.get("basis", "")],
            ]
        )
    meta.extend(["待核", note] for note in p["alerts"])
    routes = []
    bound = []
    parts = []
    evidence = []
    for side, title in [("previous", "上轮"), ("current", "本轮")]:
        s = p[side]
        if s is None:
            continue
        label = title + " R" + str(s["revision"])
        meta.append([label, s["outcome"] + " · " + s["file"] + " 第 " + str(s["line"]) + " 行"])
        evidence.extend(
            [
                [label, "质量底稿", s["qualityId"], s["line"], s["qualitySha"]],
                [label, "送测原件", s["file"], s["line"], s["fileSha"]],
            ]
        )
        if s["origin"]:
            evidence.extend(
                [
                    [label, "工作簿", "V" + str(s["version"]), s["table"], s["digest"]],
                    [label, "联调", s["run"], s["seq"], s["etlSha"]],
                ]
            )
            meta.extend(
                [
                    [label + " 取数", s["scene"] + " · " + s["sceneName"] + " · " + s["date"]],
                    [label + " 取数条件", s["where"] or "主表全量"],
                    [label + " 联调键", literal(dict(zip(s["keys"], s["key"], strict=True)))],
                ]
            )
            if m := s["merge"]:
                evidence.append([label, "合并送测", m["id"], s["pos"], m["sha"]])
                meta.append([label + " 合并复核", m["review"]["actor"] + " · " + m["review"]["note"]])
        for field in p["fields"]:
            name = field["field"]
            f = s["fields"][name]
            routes.append(
                [
                    label,
                    field["role"],
                    name,
                    f.get("name"),
                    literal(f["output"]),
                    f.get("length", ""),
                    f.get("rule"),
                    f.get("note"),
                    f.get("sheet"),
                    f.get("row"),
                    "、".join(field["changes"]) if side == "current" else "",
                    s["origin"] or "未绑定联调",
                    s.get("assessment", {}).get(name, ""),
                ]
            )
            for v in f.get("inputs", []):
                bound.append(
                    [
                        label,
                        name,
                        v["role"],
                        v["system"],
                        v["physical"],
                        v["table"],
                        v["field"],
                        v["column"],
                        v["file"],
                        v["sheet"],
                        v["line"],
                        "未使用" if v.get("unused") else literal(v["value"]),
                        v.get("length", ""),
                        v["sha"],
                    ]
                )
            for t in f.get("parts", []):
                parts.append(
                    [
                        label,
                        name,
                        t["alias"],
                        t["system"],
                        t["physical"],
                        t["op"],
                        t["columnHeader"],
                        "加" if t["sign"] == 1 else "减",
                        t["unit"],
                        t["targetUnit"],
                        t["count"],
                        t["subtotal"],
                        t["status"],
                        t["row"],
                        t["where"],
                        t["name"],
                        t["sha"],
                        t.get("movement", ""),
                    ]
                )
    data = mapping_excel.write_workbook(
        [
            sheet("核验范围", ["项目内部资料", "核验依据"], meta, [26, 89]),
            sheet(
                "字段取值",
                [
                    "轮次",
                    "角色",
                    "字段",
                    "含义",
                    "送测值",
                    "截断前字数",
                    "加工规则",
                    "实际路径",
                    "映射表页",
                    "行号",
                    "与上轮相比",
                    "送测来源",
                    "条件判读",
                ],
                routes,
                [13, 16, 22, 24, 29, 14, 19, 26, 18, 10, 36, 20, 40],
            ),
            sheet(
                "绑定原行",
                [
                    "轮次",
                    "字段",
                    "路径",
                    "系统",
                    "物理表",
                    "取数表",
                    "字段名",
                    "绑定列",
                    "材料",
                    "表页",
                    "原行",
                    "原值",
                    "截断前字数",
                    "材料 SHA-256",
                ],
                bound,
                [13, 21, 12, 18, 21, 21, 23, 23, 38, 14, 10, 28, 15, 69],
            ),
            sheet(
                "分路核算",
                [
                    "轮次",
                    "字段",
                    "来源",
                    "系统",
                    "物理表",
                    "方式",
                    "绑定列",
                    "方向",
                    "原单位",
                    "目标单位",
                    "笔数",
                    "带符号小计",
                    "处理",
                    "组成行号",
                    "过滤条件",
                    "材料",
                    "材料 SHA-256",
                    "本轮减上轮（同取法）",
                ],
                parts,
                [13, 21, 17, 18, 23, 16, 20, 11, 12, 12, 11, 23, 20, 13, 35, 29, 69, 36],
            ),
            sheet("归档证据", ["轮次", "证据", "标识", "位置", "SHA-256"], evidence, [13, 18, 47, 26, 69]),
        ]
    )
    return standards.download(data, "RegPilot-QA-Trace-" + p["stamp"][:12])
