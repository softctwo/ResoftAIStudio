"""Project-confidential source requests and immutable result exhibits for ETL replay."""

from . import mapping_excel, standards, standard_spec as spec
from .meeting_export import sheet


NOTES = "同源取数说明"


def versions(plan):
    return " / ".join("V" + str(e["version"]) for e in plan.editions)


def descriptor(s):
    return (
        s["system"]
        + " · "
        + s["physical"]
        + " · "
        + " / ".join(f"V{v} {a}" for v, a in zip(s["versions"], s["aliases"], strict=True))
    )


def description(s):
    if s.get("physical"):
        return descriptor(s) + f" · {len(s['fields'])} 列"
    return f"{s['system']} · {s['table']} · {s['role']} · {len(s['fields'])} 列"


def template(plan, trace, facts):
    notes = [
        ["场景", trace["scene"]],
        ["报告日", facts["run"]["date"]],
        ["版本", versions(plan)],
        [
            "操作要求",
            "按本项目授权范围提供同一时点的原始快照。保持表头，按文本保存代码及标识，空白按 SQL NULL 处理。",
        ],
        ["样本范围", "需保留关联记录、冲突键、过滤条件涉及的必要上下文。不得只选拟证明结论的行。"],
        ["使用范围", "适用于小样本，整表联调建议用原始分隔文件。不得填写公式、外链或嵌入对象。"],
        ["取数关联", trace["stamp"]],
    ]
    tabs = []
    for n, s in enumerate(plan.sources, 1):
        name = f"源表{n:02d}"
        notes.append([name, description(s)])
        headers = s["fields"][:]
        if len(headers) == 1:
            headers.append("凭据备注" if headers[0] != "凭据备注" else "留存备注")
        tabs.append(sheet(name, headers, [], [24] * len(headers), "B2"))
    for e in plan.editions:
        notes.append(["V" + str(e["version"]) + " 过滤条件", e["where"] or "全量"])
    tabs.append(sheet(NOTES, ["项目", "核实要求"], notes, [28, 104]))
    return standards.download(mapping_excel.write_workbook(tabs), "RegPilot-Replay-" + trace["stamp"][:10])


def point(v):
    return "SQL NULL" if v is None else spec.dump(v)


def exhibits(t):
    c = t["config"]
    versions = t["editions"]
    inputs = []
    summaries = []
    for e in versions:
        summaries.append(
            [
                "V" + str(e["version"]),
                e["table"],
                c["date"],
                " + ".join(e["keys"]),
                e["where"] or "全量",
                str(e["projected"]),
                str(e["excluded"]),
                str(e["issues"]),
                spec.dump(e["stats"]),
                c["currency"],
                c["unit"],
                e["digest"],
                e["sqlStamp"],
                t["stamp"],
            ]
        )
    for b in c["bindings"]:
        for field, actual in b["columns"].items():
            s = b["source"]
            inputs.append(
                [
                    descriptor(b) if b.get("physical") else b["key"],
                    b["name"],
                    s["sheet"],
                    str(s["header"]),
                    field,
                    actual,
                    b["sha"],
                    c["basis"],
                ]
            )
    actuals = []
    sources = []
    for r in t["results"]:
        for e, v in zip(versions, r["values"], strict=True):
            meta = e["columns"][r["index"]]
            lead = [r["ref"], spec.dump(r["key"]), r["currency"], r["field"], "V" + str(e["version"])]
            actuals.append(
                [
                    *lead,
                    meta["target"],
                    meta["rule"],
                    str(meta["row"]),
                    r["rule"],
                    point(r["original"][0]["raw"]),
                    point(r["original"][1]["raw"]),
                    str(v.get("line") or ""),
                    point(v["raw"]) if "raw" in v else "",
                    point(v["value"]) if "value" in v else "",
                    v.get("substitution", ""),
                    v["state"],
                    r["state"],
                    v.get("error", ""),
                ]
            )
            for s in v.get("sources", []):
                sources.append(
                    [
                        *lead,
                        s["table"],
                        s["field"],
                        str(s["line"] or ""),
                        "关联未命中" if s.get("absent") else point(s.get("raw")),
                    ]
                )

    # Header positions and row numbers are part of the audit record.
    head = ["调查项", "业务键", "币种", "报送字段", "工作簿版本"]
    tabs = [
        sheet(
            "回放计划",
            [
                "版本",
                "输出表",
                "报告日",
                "目标键",
                "实际过滤条件",
                "投影行数",
                "排除行数",
                "异常项数",
                "核实统计",
                "币种列",
                "输出单位",
                "工作簿摘要",
                "执行逻辑摘要",
                "回放摘要",
            ],
            summaries,
            [12, 28, 16, 30, 60, 15, 14, 14, 44, 20, 14, 70, 70, 70],
        ),
        sheet(
            "输入快照",
            ["物理表标识", "文件", "页签", "表头行", "源字段", "材料列", "原件摘要", "来源及时点依据"],
            inputs,
            [27, 32, 26, 12, 30, 30, 70, 75],
            "B2",
        ),
        sheet(
            "ETL回放",
            head
            + [
                "取数目标",
                "规则",
                "映射行",
                "比对口径",
                "本次值",
                "基准值",
                "主表行",
                "回放输出",
                "规范值",
                "替代情况",
                "单版判断",
                "对照结论",
                "异常原因",
            ],
            actuals,
            [25, 40, 13, 26, 14, 28, 22, 12, 20, 26, 26, 13, 29, 28, 23, 20, 28, 58],
            "D2",
        ),
    ]
    if sources:
        tabs.append(
            sheet(
                "回放源行",
                head + ["源表", "源列", "源行", "输入原值"],
                sources,
                [25, 40, 13, 26, 14, 30, 30, 12, 45],
                "D2",
            )
        )
    return tabs + composition(t)


def narrative(t):
    versions = "、".join("V" + str(e["version"]) for e in t["editions"])
    return [
        ("section", "同源快照的 ETL 回放"),
        (
            "p",
            f"{versions} · {t['keys']} 个业务键，{t['ready']} / {len(t['results'])} 处可核实，另有 {t['skipped']} 项未覆盖。",
        ),
        ("p", "输入依据　" + t["config"]["basis"]),
        ("p", "、".join(f"{k} {v} 处" for k, v in t["counts"].items()) + "。"),
        *[
            (
                "item",
                f"V{e['version']}　投影 {e['projected']} 行，过滤 {e['excluded']} 行，异常 {e['issues']} 项。",
            )
            for e in t["editions"]
        ],
        (
            "meta",
            "回放只说明指定输入下的输出，仍须核实当期实际版本、源快照完整性与独立应报依据。金额按元比较，文本空列按沙箱导出规则处理。",
        ),
        *[
            (
                "item",
                f"{c['currency'] or '未分币种'} · 关联版对应{t['config']['linkedSide']}。本次减基准，报送差额 {c['reported']} 元，版本回放差额 {c['computed']} 元，余差 {c['residual']} 元。{c['count']} 项中，两侧分别比较后仍有 {c['unresolved']} 项超出容差。",
            )
            for c in t.get("reconciliation", [])
        ],
        ("meta", "回放摘要　" + t["stamp"]),
    ]


def composition(t):
    """One row for each physical operand. Keep the main comparison in yuan and sources in declared units."""
    tabs = []
    parts = []
    moves = []
    gaps = []
    meta = []
    for e in t["editions"]:
        for c in e["columns"]:
            for term in c.get("terms", []):
                meta.append(
                    [
                        f"V{e['version']}",
                        c["target"],
                        str(term["line"]),
                        term["system"],
                        term["physical"],
                        term["alias"],
                        str(term["sourceLine"]),
                        term["field"],
                        term["way"] + term["op"],
                        term["unit"],
                        term["dest"],
                        " = ".join(term["join"]),
                        ", ".join(term["identity"]),
                        term["predicate"],
                        term["missing"],
                        term["extra"],
                        term["group"],
                        term["evidence"],
                    ]
                )
    for r in t["results"]:
        head = [r["ref"], spec.dump(r["key"]), r["currency"], r["field"]]
        for e, p in zip(t["editions"], r["values"], strict=True):
            if not p.get("parts"):
                continue
            col = e["columns"][r["index"]]
            for term, v in zip(col["terms"], p["parts"], strict=True):
                parts.append(
                    [
                        *head,
                        f"V{e['version']}",
                        str(term["line"]),
                        term["system"],
                        term["physical"],
                        term["alias"],
                        term["field"],
                        term["way"] + term["op"],
                        term["unit"],
                        term["dest"],
                        str(v["count"]),
                        v["subtotal"] if v["subtotal"] is not None else "留空",
                        v["status"],
                        p["state"],
                        ", ".join(str(s["line"]) for s in v["examples"]),
                    ]
                )
        m = r.get("movement")
        if m:
            for row in m["sources"]:
                moves.append(
                    [
                        *head,
                        row["system"],
                        row["physical"],
                        row["change"],
                        m["unit"],
                        str(row["rows"][0]),
                        row["amounts"][0],
                        str(row["rows"][1]),
                        row["amounts"][1],
                        row["delta"],
                        m["total"],
                    ]
                )
        calc = r.get("reconciliation")
        if calc:
            gaps.append(
                [
                    *head,
                    t["config"]["linkedSide"],
                    calc["reported"],
                    calc["computed"],
                    calc["current"],
                    calc["baseline"],
                    calc["residual"],
                    t["tolerance"],
                    "、".join(calc["unresolved"]) or "均在容差内",
                ]
            )
    names = ["调查项", "业务键", "币种", "报送字段"]
    widths = [24, 42, 12, 24]
    if meta:
        tabs.append(
            sheet(
                "分路取法",
                [
                    "版本",
                    "目标字段",
                    "组成行",
                    "系统",
                    "物理表",
                    "来源ID",
                    "来源行",
                    "源字段",
                    "处理",
                    "源单位",
                    "目标单位",
                    "匹配条件",
                    "唯一键",
                    "过滤",
                    "无记录",
                    "多余行",
                    "跨路查重",
                    "依据",
                ],
                meta,
                [10, 24, 10, 20, 24, 15, 10, 20, 15, 12, 12, 56, 35, 40, 12, 12, 20, 48],
                "C2",
            )
        )
    if parts:
        tabs.append(
            sheet(
                "分路贡献",
                names
                + [
                    "版本",
                    "组成行",
                    "系统",
                    "物理表",
                    "来源ID",
                    "源字段",
                    "处理",
                    "源单位",
                    "目标单位",
                    "原行数",
                    "带符号小计",
                    "取值状态",
                    "回放状态",
                    "原行示例（最多3行）",
                ],
                parts,
                widths + [11, 11, 20, 24, 16, 22, 16, 12, 12, 14, 20, 18, 18, 26],
                "E2",
            )
        )
    if moves:
        a, b = [f"V{e['version']}" for e in t["editions"]]
        tabs.append(
            sheet(
                "版本变化",
                names
                + [
                    "系统",
                    "物理表",
                    "取法",
                    "目标单位",
                    a + "行数",
                    a + "小计",
                    b + "行数",
                    b + "小计",
                    b + " − " + a,
                    "字段总变化（勿累加）",
                ],
                moves,
                widths + [20, 24, 18, 12, 12, 18, 12, 18, 18, 27],
                "E2",
            )
        )
    if gaps:
        tabs.append(
            sheet(
                "报送余差",
                names
                + [
                    "关联版对应",
                    "报送差额（元）",
                    "回放差额（元）",
                    "本次减对应回放（元）",
                    "基准减对应回放（元）",
                    "报送减回放差额（元）",
                    "单侧容差（元）",
                    "待核侧",
                ],
                gaps,
                widths + [16, 21, 21, 27, 27, 27, 18, 20],
                "E2",
            )
        )
    return tabs
