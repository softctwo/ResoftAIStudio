"""An empty control workbook and a separate, value-free internal investigation workbook."""

from __future__ import annotations
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED
from . import mapping_excel, standards
from .meeting_export import sheet
from .handover import Download


def table(name, header, rows, widths):
    return sheet(name, header, [["" if v is None else str(v) for v in row] for row in rows], widths)


def fields(p, full):
    definitions = [[k, "业务主键", "", "", "", "", "", "保留原码和前导零"] for k in p["keys"]]
    for m in p["metrics"]:
        definitions.append([m["field"], "独立合计", m["field"], m["unit"], "", "", "", "按业务主键一笔一行"])
    if full:
        for m in p["metrics"]:
            for v in m["parts"]:
                definitions.append(
                    [
                        v["key"],
                        "带符号小计",
                        m["field"],
                        m["unit"],
                        v["alias"],
                        v["system"],
                        v["direction"],
                        "在独立凭据中核实贡献。减项填入扣减后的带符号数。",
                    ]
                )
    return definitions


def template(p, full):
    from . import compose_practice

    rows = fields(p, full)
    headers = [v[0] for v in rows]
    tabs = [
        table(
            "填列对应",
            ["凭据列名", "用途", "归属字段", "单位", "分路", "来源系统", "组合方向", "填列口径"],
            rows,
            [34, 18, 23, 11, 12, 26, 15, 50],
        ),
        table(
            "核验范围",
            ["事项", "说明"],
            [
                ["场景", p["scene"]],
                ["报告日", p["day"]],
                ["主键", " + ".join(p["keys"])],
                ["币种", p["currency"] or "须按单一币种提供，录入时逐份确认。"],
                ["待核方案", p["token"]],
                [
                    "填写",
                    "使用独立于本次加工的业务凭据。不得将加工结果复制回填。按相同报告日和范围抽样，同一完整主键只填一行。",
                ],
                [
                    "格式",
                    "全部按文本填入原值，保留前导零。日期按目标类型。纯数字不加千位逗号，笔数填整数。不用公式，不在合计中混用币种。",
                ],
                [
                    "分路",
                    "各路按目标单位填写实际带符号贡献。缺行仅在已核实应按零时填 0。缺值不可自行改作零。分路之和应等于对应总额。"
                    if full
                    else "本模板只核实最终合计，无法排除不同来源偏差相互抵消。",
                ],
            ],
            [18, 83],
        ),
    ]
    name = "RegPilot-Assembly-Control"
    if len(headers) > 100:
        # The general project Excel reader accepts 100 columns. CSV uses the same column names up to 512.
        buf = BytesIO()
        with ZipFile(buf, "w", compression=ZIP_DEFLATED) as z:
            z.writestr("凭据.csv", compose_practice.csv_bytes([headers]))
            z.writestr("填列对应.xlsx", mapping_excel.write_workbook(tabs))
        return Download(BytesIO(buf.getvalue()), buf.tell(), name + ".zip")
    tabs.insert(
        0, table("分路凭据" if full else "合计凭据", headers, [], [max(18, len(k) + 7) for k in headers])
    )
    return standards.download(mapping_excel.write_workbook(tabs), name)


def export(v):
    p = v["plan"]
    e = v["result"]
    cfg = v["config"]
    ctrl = cfg["baseline"]
    info = [
        ["核验性质", "仅供项目内部核实。按已审主键及选定方案试算，不能替代业务凭据、专家评审和正式联调。"],
        ["样本性质", "合成演练" if v["demo"] else "项目材料"],
        ["核验编号", v["id"]],
        ["核验校验", v["digest"]],
        ["初稿", v["proposal"]],
        ["初稿校验", v["draft"]],
        ["方案校验", p["token"]],
        ["报告日", p["day"]],
        ["币种", p["currency"] or cfg["currency"]],
        ["范围", " + ".join(p["keys"])],
        ["已核字段", "、".join(p["included"])[:1700]],
        ["未纳入字段数", p["pending"]],
        ["防重", p["duplicates"]],
        ["核验人", v["actor"]],
        ["核验依据", cfg["basis"]],
        ["对照性质", cfg["role"]],
        ["方法", "合计与分路" if cfg["full"] else "仅合计"],
        ["对照原件", ctrl["name"]],
        ["对照表页", ctrl["sheet"]],
        ["表头行", ctrl["header"]],
        ["凭据摘要", ctrl["sha"]],
        ["结果", e["state"]],
        ["导出时适用性", "可与当前初稿核对" if v["current"] else "仅供回看"],
        ["来源异常项", e["issues"]],
        ["临时产出", e["rows"]],
        ["凭据行数", e["controls"] if not e["issues"] else "未核对"],
        ["一一配对", e["paired"]],
        ["凭据重号键", e["duplicate"]],
        ["无效凭据行", e["invalid"]],
        ["仅主表", e["onlyMain"]],
        ["仅凭据", e["onlyControl"]],
        ["合计不同或留空", e["different"]],
        ["分路不同", e["partErrors"]],
        ["合计相同但分路抵消", e["offset"]],
        ["异常类型数", e["problemCount"]],
        [
            "行号示例",
            "来源异常保留前 60 类，每类首行。比对保留各类前 6 个样本。明细起始行指向该组的第一笔，不代表连续。",
        ],
    ]
    entries = []

    def examples(obj, field="", alias=""):
        for kind, lines in obj["examples"].items():
            for r in lines:
                entries.append(
                    [
                        r.get("field", field),
                        alias or "、".join(r.get("aliases", [])),
                        kind,
                        r.get("line"),
                        r.get("baseline"),
                        r.get("other"),
                        r.get("anchor"),
                        r.get("count"),
                    ]
                )

    examples(e)
    checks = []
    stats = {r["field"]: r for r in e["metrics"]}
    for m in p["metrics"]:
        result = stats.get(m["field"], {})
        field = m["field"]
        checks.append(
            [
                field,
                "合计",
                "",
                "",
                "",
                m["unit"],
                result.get("equal"),
                result.get("different"),
                result.get("empty"),
                result.get("mixed"),
                result.get("offset"),
                "",
                "",
            ]
        )
        if result:
            examples(result, field)
        for part in m["parts"]:
            lane = next((x for x in result.get("parts", []) if x["alias"] == part["alias"]), {})
            checks.append(
                [
                    field,
                    part["alias"],
                    part["system"],
                    part["column"] or part["op"],
                    part["direction"] + " · " + part["unit"],
                    m["unit"],
                    lane.get("equal"),
                    lane.get("different"),
                    "",
                    "",
                    "",
                    lane.get("observed"),
                    lane.get("nonzero"),
                ]
            )
            if lane:
                examples(lane, field, part["alias"])
    lanes = []
    for s, r in zip(p["sources"], e["sources"], strict=True):
        doc = cfg["bindings"][s["alias"]]
        lanes.append(
            [
                s["alias"],
                s["system"],
                s["physical"],
                s["role"],
                s["where"] or "全表",
                s["missing"],
                s["extra"],
                r["rows"],
                r["selected"],
                r["groups"],
                r["matched"],
                r["missing"],
                r["extra"],
                doc["name"],
                doc["sheet"],
                doc["header"],
                doc["sha"],
            ]
        )
        for line in r["lines"]:
            entries.append(["", s["alias"], "来源选外", "", "", "", line, ""])
        for line in r["missed"]:
            entries.append(["", s["alias"], "未命中", line, "", "", "", ""])
    errors = [[r["origin"], r["field"], r["reason"], r["count"], r["line"]] for r in e["problems"]]
    tabs = [
        table("核验依据", ["核验项", "内容"], info, [28, 93]),
        table(
            "取数范围",
            [
                "别名",
                "系统",
                "物理表",
                "角色",
                "筛选",
                "未命中",
                "选外策略",
                "读入",
                "纳入",
                "组数",
                "命中",
                "未命中行",
                "选外行",
                "原件",
                "表页",
                "表头行",
                "原件摘要",
            ],
            lanes,
            [12, 22, 23, 13, 43, 15, 15, 13, 13, 12, 12, 13, 13, 35, 24, 11, 71],
        ),
        table(
            "组成核对",
            [
                "目标",
                "口径",
                "来源系统",
                "列或计数",
                "方向及原单位",
                "目标单位",
                "相符",
                "不符",
                "留空",
                "有正负抵消",
                "全额抵消",
                "有明细",
                "非零贡献",
            ],
            checks,
            [27, 14, 24, 26, 19, 14, 12, 12, 12, 15, 15, 12, 14],
        ),
        table(
            "分歧举例",
            ["目标", "来源", "核实项", "主表行", "凭据行", "另一凭据行", "来源首行", "明细数"],
            entries,
            [26, 25, 48, 15, 15, 15, 15, 15],
        ),
        table("加工异常", ["来源", "检查字段", "原因", "命中数", "首行"], errors, [17, 43, 56, 14, 15]),
    ]
    return standards.download(mapping_excel.write_workbook(tabs), "RegPilot-Assembly-Check-" + v["id"][:12])
