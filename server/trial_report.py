"""Internal, value-only review workbook. Reusable input files are exported separately."""

from __future__ import annotations
from . import mapping_excel as xl, standards, trial_sheet as form, handover


def render(value):
    return form.NULL if value is None else form.EMPTY if value == "" else str(value)


def location(schema, link, key, joins):
    cells = []
    for i, j in link["source"]:
        item = schema["sources"][i]
        header = item["table"] + "." + item["fields"][j][0]
        ids = form.LOOKUP if i else form.CASES
        ref = joins[i - 1] if i and len(joins) >= i else "" if i else key
        address = xl._label(5 + ids.index(ref)) + str(j + 3) if ref else "未命中"
        cells.append(f"{header} · {item['name']} {address}")
    return " / ".join(cells) or "独立取值"


def page(name, widths, header, rows):
    return dict(name=name, headerRow=1, freeze="B2", widths=widths, rows=[header, *rows])


def workbook(h, packet):
    data, scene, r = packet["data"], packet["schema"], packet["result"]
    s = r["stats"]
    meta = [
        [
            "使用范围",
            "演练样例" if h["demo"] else "内部验算",
            "仅供本项目核实取数。结果不代替全量联调、报送审批或监管意见。",
        ],
        ["取数场景", scene["target"]["table"], scene["title"]],
        ["验算状态", s["status"], f"{s['total']} 项，符合 {s['passed']} 项，待核 {s['failed']} 项"],
        [
            "逐格核实",
            f"{s['checked']} 格",
            f"差异 {s['changed']} 格，至少一次非空一致的字段 {s['covered']}/{s['fields']} 个",
        ],
        ["业务预期", f"应纳入 {s['included']} 项", f"应排除 {s['excluded']} 项，应拦截 {s['rejected']} 项"],
        ["报告日", data["date"], "样例独立于访谈日"],
        ["预期确认人", data["owner"], data["basis"]],
        ["经办人", h["actor"], handover._when(h["created"])],
        [
            "访谈记录",
            h["series"][:8].upper(),
            f"验算第 {h['number']} 轮 · 同步归档为访谈草稿 R{h['revision']}",
        ],
        ["筛选范围", "主表筛选", r["filter"] or "全量"],
        [
            "原始样例",
            "另行导出「样例 Excel」",
            "底稿中的源格和预期格指向同轮样例文件。保留原文和前导零，数值按十进制比较，业务键逐字比较。",
        ],
        ["记录编号", h["id"], "验算记录 SHA-256　" + h["digest"]],
        ["结构校验", "项目及访谈适用", scene["stamp"]],
    ]
    change = packet["comparison"]
    if change:
        state = "同一依据" if change["same"] else ("预期已变" if change["sameInput"] else "输入或结构已变")
        note = (
            "、".join(
                k + " " + str(len(change[v]))
                for k, v in [("修复", "fixed"), ("复发", "regressed"), ("持续未通过", "remaining")]
            )
            if change["same"]
            else "不计算修复数"
        )
        if change.get("preserved"):
            state = f"保留 {change['preserved']} 笔原输入和预期"
            note = "新增 " + "、".join(change["added"] + change.get("lookups", [])) + "。不计算修复数"
        meta.append(["与第 " + str(change["number"]) + " 轮比较", state, note])
    meta.extend(["待补", "覆盖不足", x] for x in r["gaps"])
    scenarios = []
    checks = []
    issues = []
    for c, row in zip(data["cases"], r["items"], strict=True):
        k = c["id"]
        scenarios.append(
            [
                k,
                c["focus"],
                c["note"],
                c["expect"],
                row["actual"],
                row["issue"] or "符合",
                (c["field"] + " " + c["reason"]).strip(),
                str(len(row["wrong"])),
            ]
        )
        for problem in row["issues"]:
            issues.append(
                [
                    k,
                    scene["target"]["table"],
                    problem["field"],
                    problem["reason"],
                    "符合预期" if not row["issue"] else "待复核",
                ]
            )
        if c["expect"] != "纳入":
            continue
        for i, (link, value) in enumerate(zip(r["links"], c["values"], strict=True)):
            state = "未产出" if not row["values"] else "差异" if i in row["wrong"] else "一致"
            checks.append(
                [
                    k,
                    link["field"],
                    scene["target"]["fields"][i][1],
                    state,
                    render(value),
                    render(row["values"][i]) if row["values"] else "",
                    link["rule"],
                    "是" if i in row["fallback"] else "",
                    xl._label(5 + form.CASES.index(k)) + str(i + 3),
                    location(scene, link, k, row["joins"]) if row["values"] else "未产出",
                    str(link["address"]),
                    "、".join("P" + str(n) for n in link["refs"]),
                ]
            )
    for problem in r["problems"]:
        issues.append([problem["id"], problem["table"], problem["field"], problem["reason"], "请先处理"])
    sheets = [
        page("验算纪要", [23, 42, 88], ["核对事项", "取值", "说明"], meta),
        page(
            "场景结论",
            [12, 15, 50, 16, 14, 36, 39, 16],
            ["样例", "侧重", "业务依据", "业务预期", "实算", "核对结论", "预期异常", "差异格"],
            scenarios,
        ),
        page(
            "逐格核对",
            [11, 22, 27, 14, 29, 29, 18, 16, 16, 66, 16, 24],
            [
                "样例",
                "目标字段",
                "名称",
                "结果",
                "业务预期",
                "程序实算",
                "加工",
                "触发备用",
                "预期格",
                "输入依据",
                "映射行",
                "原话",
            ],
            checks,
        ),
        page(
            "异常核实", [14, 30, 28, 42, 21], ["样例", "来源或目标", "字段", "校验原因", "核实要求"], issues
        ),
        page(
            "补测建议",
            [16, 39, 74, 54],
            ["类别", "核查项", "处理建议", "相关样例或字段"],
            [[i["kind"], i["title"], i["text"], "、".join(i["keys"])] for i in r["guide"]],
        ),
        page("访谈依据", [18, 100], ["原话", "引用段落"], [[k, v] for k, v in packet["quotes"].items()]),
    ]
    raw = xl.write_workbook(sheets)
    return standards.download(raw, "RegPilot-Check-" + h["series"][:8] + f"-N{h['number']}")
