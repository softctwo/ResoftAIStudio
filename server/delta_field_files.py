"""Project-only worksheets for independent re-performance and field-level verification records."""

from __future__ import annotations

from . import mapping_excel, standards, standard_spec as spec
from .delta_fields import EMPTY, ROLES
from .meeting_export import sheet

CHECK = "原项校验码"
ITEM = "调查项编号"


def marker(facts, r, stage, fields):
    return spec.digest(["field-template-v1", facts["stamp"], r["ref"], stage, list(fields)])


def header(facts, chosen, currency):
    return [
        *[f"键{i} · " + p["left"][:100] for i, p in enumerate(facts["run"]["fields"], 1)],
        "报告日",
        *(["币种"] if currency else []),
        *[f"取值{i} · " + k[:100] for i, k in enumerate(chosen, 1)],
        ITEM,
        CHECK,
    ]


def template(facts, guide, chosen, mapped):
    run = facts["run"]
    rows = [r for r in facts["items"] if r["ref"] in mapped]
    currency = any(r["currency"] for r in rows)
    titles = header(facts, chosen, currency)
    note = [
        ["项目内部", "仅在本项目受控范围流转。原调查选项、环节、列序和键值不可替换。"],
        ["批次", run["name"] + " · R" + str(run["revision"]) + " · " + run["scheme"]],
        ["报告日", run["date"]],
        [
            "填写范围",
            "一行一个业务键。请在独立应报页填写每个待核字段，其他环节按有据可查的内容填写。只读取本次待核项。",
        ],
        ["独立性", "依据同一报告时点、机构、币种和代码域另行复算。禁止直接抄录历史报送或当前系统值。"],
        [
            "取值",
            "文本保留前导零。不填表示没有证据，明确为空请填写 " + EMPTY + "。数值按原始精度，无需单位换算。",
        ],
        ["选择底稿", "回到调查，上传此文件，按实际核实的环节选取同名工作表，登记各环节依据。"],
        ["复核", "底稿校验码用于定位原调查，不代替独立复核。不得含公式、宏或外部链接。"],
        ["核查范围摘要", facts["stamp"]],
    ]
    sheets = []
    for v in guide["roles"]:
        stage = v["id"]
        detail = []
        for r in rows:
            row = [
                *r["key"],
                run["date"],
                *([r["currency"]] if currency else []),
                *([""] * len(chosen)),
                r["ref"],
                marker(facts, r, stage, chosen),
            ]
            detail.append(row)
        width = [22] * len(run["fields"]) + [18] + ([14] if currency else []) + [25] * len(chosen) + [24, 70]
        sheets.append(sheet(v["name"], titles, detail, width, "B2"))
    sheets.extend(
        [
            sheet("核查说明", ["核对事项", "口径与要求"], note, [24, 102]),
            sheet(
                "取值列口径",
                ["序号", "本次字段", "基准字段", "比较方式", "是否必填", "异常项数"],
                [
                    [
                        str(i),
                        v["left"],
                        v["right"],
                        v["label"],
                        "是" if v["required"] else "否",
                        str(v["count"]),
                    ]
                    for i, v in enumerate(chosen.values(), 1)
                ],
                [12, 36, 36, 22, 16, 16],
            ),
            sheet(
                "原项范围",
                ["调查项编号", "业务键", "待核字段"],
                [[r["ref"], spec.dump(r["key"]), "、".join(mapped[r["ref"]])] for r in rows],
                [26, 54, 78],
            ),
        ]
    )
    return standards.download(
        mapping_excel.write_workbook(sheets), "RegPilot-Field-Evidence-" + facts["stamp"][:10]
    )


def raw_label(cell):
    if not cell or cell.get("absent"):
        return ""
    return spec.dump(cell["raw"])


def exhibits(facts, trace, later):
    inputs = []
    evidence = []
    cells = []
    items = {r["ref"]: r for r in facts["items"]}
    sources = {s["stage"]: s for s in trace["sources"]}
    columns = {c["left"]: c for c in trace["columns"]}
    for source in sources.values():
        cfg = source["config"]
        inputs.append(
            [
                source["role"],
                source["name"],
                cfg["source"]["sheet"] or "文本表",
                str(cfg["source"]["header"]),
                " / ".join(cfg["keys"]),
                cfg["day"],
                cfg["currency"],
                spec.dump(dict(zip(trace["config"]["fields"], cfg["columns"], strict=True))),
                cfg["basis"],
                str(source["filled"]),
                source["sha"],
                trace["stamp"],
            ]
        )
    for r in trace["records"]:
        item = items[r["ref"]]
        rule = columns[r["field"]]
        row = [
            r["ref"],
            spec.dump(item["key"]),
            rule["left"],
            rule["right"],
            rule["label"],
            r["state"],
            raw_label(r["left"]),
            raw_label(r["right"]),
            str(r["ll"]),
            str(r["rl"]),
        ]
        row.extend(raw_label(r["cells"].get(stage)) for stage in ROLES)
        row.extend(["；".join(r["steps"]), "；".join(r["signals"])])
        evidence.append(row)
        for role, p in r["cells"].items():
            cells.append(
                [
                    r["ref"],
                    r["field"],
                    ROLES[role][0],
                    sources[role]["name"],
                    str(p.get("line", "")),
                    raw_label(p),
                    spec.dump(p.get("value")) if "value" in p else "",
                    "未提供" if p.get("absent") else "格式异常" if p["invalid"] else "已定位",
                ]
            )
    tabs = [
        sheet(
            "字段核查",
            [
                "调查项",
                "业务键",
                "本次字段",
                "基准字段",
                "比较方式",
                "核查结果",
                "本次原值",
                "基准原值",
                "本次行",
                "基准行",
                *(x[0] for x in ROLES.values()),
                "值变化环节",
                "核查线索",
            ],
            evidence,
            [22, 34, 23, 23, 16, 16, 20, 20, 12, 12, *([19] * 5), 37, 45],
        ),
        sheet(
            "字段依据",
            [
                "环节",
                "底稿",
                "工作表",
                "表头行",
                "业务键列",
                "报告日列",
                "币种列",
                "字段对应列",
                "取数依据",
                "非空凭据数",
                "原件 SHA-256",
                "字段核查摘要",
            ],
            inputs,
            [18, 30, 23, 11, 27, 17, 17, 53, 72, 16, 68, 68],
        ),
        sheet(
            "字段原行",
            [
                "调查项",
                "核对字段",
                "环节",
                "底稿",
                "原始行",
                "原值（JSON 文本）",
                "规范值（JSON 文本）",
                "证据状态",
            ],
            cells,
            [22, 24, 18, 29, 14, 37, 37, 21],
        ),
    ]
    replay = [
        [
            r["ref"],
            c["field"],
            spec.dump(c["expected"]),
            spec.dump(c["left"]),
            spec.dump(c["right"]),
            "通过" if c["ok"] else "仍偏离",
        ]
        for r in (later or {}).get("items", [])
        for c in r.get("fieldChecks", [])
    ]
    if replay:
        tabs.append(
            sheet(
                "字段复测",
                ["调查项", "核对字段", "应报值", "复测本次", "复测基准", "结论"],
                replay,
                [24, 30, 30, 30, 30, 16],
            )
        )
    return tabs


def explanation(trace):
    def brief(counts):
        return "、".join(f"{k} {v} 处" for k, v in counts.items())

    lines = [
        ("section", "字段取值逐环节核查" if trace["counts"].get("两侧符合应报") else "字段差异逐环节核查"),
        (
            "p",
            f"按 {trace['keys']} 个业务键核对 {len(trace['records'])} 处待核字段。{brief(trace['counts'])}。",
        ),
        (
            "p",
            "核查线索仅说明观测值，不证明责任、授权状态或主观动机。原值、比较口径与定位见调查表「字段核查」「字段原行」。",
        ),
    ]
    if not trace["coverage"]["full"]:
        lines.append(("p", "本次仅覆盖部分调查事项，尚须对其他差异分别举证。"))
    if trace["signals"]:
        lines.append(("p", brief(trace["signals"]) + "。"))
    for s in trace["sources"]:
        sheet_name = s["config"]["source"]["sheet"] or "文本表"
        lines.append(("item", f"{s['role']}　{s['name']} · {sheet_name}　{s['config']['basis']}"))
    lines.append(("meta", "字段核查摘要 " + trace["stamp"]))
    return lines


def recognize(service, project, doc, facts, guide, chosen, mapped):
    """Identify non-empty tabs only, then require explicit user-supplied provenance before use."""
    from . import materials, delta_lookup

    if doc["format"] != "xlsx":
        raise ValueError("请使用核查模板回填的 Excel 工作簿，其他材料可逐份匹配")
    book = materials._excel(materials.verify(service, project, doc))
    sheets = {s["name"]: s["rows"] for s in book["sheets"]}
    rows = {r["ref"]: r for r in facts["items"] if r["ref"] in mapped}
    currency = any(r["currency"] for r in rows.values())
    titles = header(facts, chosen, currency)
    base = len(facts["run"]["fields"])
    begin = base + 1 + int(currency)
    result = {}
    for role in guide["roles"]:
        stage = role["id"]
        name = role["name"]
        if name not in sheets:
            continue
        cells = sheets[name]
        if not cells or cells[0] != titles:
            raise ValueError(name + "列结构不符，请按原表核对字段顺序")
        used = set()
        nonempty = 0
        for number, r in enumerate(cells[1:], 2):
            if not any(r):
                continue
            note = f"{name}第 {number} 行"
            if len(r) != len(titles) or r[-2] not in rows or r[-2] in used:
                raise ValueError(note + "的调查项重复或超出原范围")
            original = rows[r[-2]]
            if marker(facts, original, stage, chosen) != r[-1] or r[:base] != original["key"]:
                raise ValueError(note + "的调查范围、键或原项校验码不符")
            if delta_lookup.day_value(r[base].strip()) != facts["run"]["date"]:
                raise ValueError(note + "的报告日已改变")
            if currency and r[base + 1] != original["currency"]:
                raise ValueError(note + "的币种已改变")
            used.add(r[-2])
            nonempty += sum(bool(r[i]) for i, k in enumerate(chosen, begin) if k in mapped[r[-2]])
        if not nonempty:
            continue
        result[stage] = dict(
            source=dict(id=doc["id"], sheet=name, header=1, delimiter=""),
            keys=titles[:base],
            day="报告日",
            currency="币种" if currency else "",
            columns=titles[begin:-2],
            basis="",
        )
    if "base" not in result:
        raise ValueError("未识别到已填写的独立应报页，请核对回填表。请勿将空白表当成核查依据")
    return dict(inputs=result, asof=facts["run"]["date"], fields=list(chosen))
