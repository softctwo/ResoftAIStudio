"""Internal interview planning sheet. Retains a distinct row for every target position."""

import io
from zipfile import ZipFile, ZIP_STORED
from . import handover, mapping_excel, standards

SHEET_ROWS = 7200
PACK_ROWS = 24000


def sheet(name, values, widths, freeze):
    return dict(
        name=name, rows=[[str(v) for v in row] for row in values], widths=widths, freeze=freeze, headerRow=1
    )


def tabs(sheets):
    for table in sheets:
        rows = table["rows"]
        if len(rows) <= SHEET_ROWS + 1:
            yield table
        else:
            for ix, start in enumerate(range(1, len(rows), SHEET_ROWS), 1):
                yield table | dict(
                    name=table["name"] + f"-{ix:02d}", rows=[rows[0], *rows[start : start + SHEET_ROWS]]
                )


def pages(data, ids):
    # Keep each entire scene together in one file, and keep every per-topic
    # reference in absolute workbook order even when the export is filtered.
    if sum(data.scenes[k]["total"] for k in ids if not data.scenes[k]["error"]) <= PACK_ROWS:
        try:
            result = build(data, ids)
        except ValueError as exc:
            if len(ids) < 2 or "拆分" not in str(exc):
                raise
        else:
            yield len(ids), result
            return
    if len(ids) < 2:
        raise ValueError("请缩小单个场景的字段范围")
    middle = len(ids) // 2
    yield from pages(data, ids[:middle])
    yield from pages(data, ids[middle:])


def download(data, ids):
    base = f"RegPilot-Interview-Survey-V{data.version}"
    stream = pages(data, ids)
    count, first = next(stream)
    if count == len(ids):
        return standards.download(first, base)
    f = io.BytesIO()
    with ZipFile(f, "w", compression=ZIP_STORED) as z:
        z.writestr(base + "-001.xlsx", first)
        for ix, (n, raw) in enumerate(stream, 2):
            count += n
            z.writestr(f"{base}-{ix:03d}.xlsx", raw)
    if count != len(ids):
        raise ValueError("导出场景不完整，请重新盘点")
    size = f.tell()
    f.seek(0)
    return handover.Download(f, size, base + ".zip")


def build(data, ids):
    include = set(ids)
    selected = [data.scenes[k] for k in ids]
    scenes = [
        [
            "场景ID",
            "取数场景",
            "表ID",
            "目标表",
            "表中文名",
            "主题域",
            "工作簿负责人",
            "当前安排",
            "字段数",
            "核名",
            "来源未明确",
            "来源信息待核",
            "台账与调整",
            "可同场核对",
            "设置不同",
            "提纲或访谈",
            "核实提示",
            "取数场景行",
        ]
    ]
    for s in selected:
        latest = s["prior"]
        scenes.append(
            [
                s["id"],
                s["scene"],
                s["target"],
                s["table"],
                s["name"],
                s["theme"],
                s["owner"],
                s["state"],
                s["total"],
                s["defects"],
                s["gaps"],
                s["unknown"],
                s["manual"],
                s["shared"],
                s["contrasts"],
                f"{latest['state']} R{latest['revision']} · {latest['date']}" if latest else "",
                s["error"],
                s["line"],
            ]
        )
    discussions = [
        ["议题", "目标字段", "中文名", "选中位置", "全簿位置", "牵头岗位", "全簿核实要点", "访谈建议"]
    ]
    fields = [
        [
            "议题",
            "场景ID",
            "字段ID",
            "目标字段",
            "中文名",
            "目标表",
            "数据类型",
            "主键",
            "必填",
            "值域",
            "源系统",
            "源表",
            "源字段",
            "加工逻辑",
            "默认值",
            "字典ID",
            "关联表",
            "关联字段",
            "主表关联键",
            "关联表键",
            "配置分组",
            "本行核实要点",
            "核名提示",
            "目标字段行",
            "字段映射行",
            "取数参照",
            "同定义取法数",
            "同定义参照（前四种）",
            "分场追问",
        ]
    ]
    ordered = sorted(
        data.topics.values(),
        key=lambda t: (not t["distinct"], not t["first"], -t["count"], t["name"], t["id"]),
    )
    for ix, topic in enumerate(ordered, 1):
        key = f"T{ix:04d}"
        number = 0
        groups = {}
        for r in data.fields[topic["id"]]:
            config = groups.setdefault(r["_config"], len(groups) + 1)
            if r["scene"] not in include:
                continue
            number += 1
            consult = r.get("consult", {})
            fields.append(
                [
                    key,
                    r["scene"],
                    r["id"],
                    r["field"],
                    r["name"],
                    data.scenes[r["scene"]]["table"],
                    r["dtype"],
                    r["key"],
                    r["required"],
                    r["domain"],
                    *r["source"],
                    r["rule"],
                    "有" if r["defaulted"] else "",
                    r["domainRef"],
                    *r["link"],
                    config,
                    "、".join(r["flags"]),
                    r["defect"],
                    r["line"],
                    r["mapping"] or "无映射行",
                    r.get("exampleId") or consult.get("state", ""),
                    consult.get("variants", ""),
                    "、".join(consult.get("examples", [])),
                    consult.get("question", ""),
                ]
            )
        if number:
            discussions.append(
                [
                    key,
                    topic["field"],
                    topic["name"],
                    number,
                    topic["count"],
                    topic["role"],
                    "、".join(topic["flags"]),
                    topic["question"],
                ]
            )
    cover = [
        ["项目内部 · 访谈统筹", "使用口径"],
        ["工作簿版本", f"V{data.version}"],
        ["盘点标识", data.stamp],
        [
            "本次范围",
            f"{len(ids)} 个场景，{len(fields) - 1} 个可盘点字段位置，{len(discussions) - 1} 个访谈议题。",
        ],
        [
            "未统计",
            f"本次选择中有 {sum(bool(s['error']) for s in selected)} 个场景须先处理工作簿问题。详见场景清单。",
        ],
        [
            "分组",
            "目标物理名仅忽略大小写，中文名须相同。缺名、重名、格式异常和缺少中文名时单列。分组用于访谈，不能批量确认。",
        ],
        [
            "核实要点",
            "议题标志、同场数量和配置编号均基于全簿。选中位置只计本次导出。设置不同可以合理，需逐个核实。",
        ],
        [
            "配置分组",
            "同一议题内按加工逻辑、默认值、字典和关联配置区分。仅标注默认值是否存在，不展示具体默认值。",
        ],
        [
            "取数参照",
            "同议题的 R 编号按目标定义、已填来源及加工配置分组，定义按类型、主键、必填和值域核对。编号按全簿生成。参照须回到原场景核实，不代表已确认或可执行。",
        ],
        [
            "保密范围",
            "仅供授权项目组使用。对外访谈请按场景、岗位另发答复表，按正式制度和业务证据逐字段复核。",
        ],
    ]
    sheets = [
        sheet("盘点说明", cover, [26, 96], "B2"),
        sheet(
            "场景清单", scenes, [18, 33, 16, 27, 27, 20, 20, 18, 12, 10, 17, 19, 16, 17, 14, 37, 58, 16], "C2"
        ),
        sheet("访谈议题", discussions, [12, 26, 31, 14, 14, 18, 53, 77], "D2"),
        sheet(
            "逐字段核对",
            fields,
            [
                12,
                18,
                14,
                24,
                25,
                24,
                21,
                9,
                9,
                28,
                20,
                21,
                21,
                30,
                12,
                15,
                20,
                20,
                19,
                19,
                13,
                43,
                26,
                15,
                15,
                24,
                19,
                31,
                77,
            ],
            "D2",
        ),
    ]
    return mapping_excel.write_workbook(list(tabs(sheets)))
