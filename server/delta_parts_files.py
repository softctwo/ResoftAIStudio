"""Portable line assignments and internal, revision-bound explanation exhibits."""

from __future__ import annotations
from collections import defaultdict

from . import (
    delta_parts,
    delta_files,
    delta_review,
    handover,
    mapping_excel,
    standards,
    standard_spec as spec,
)
from .meeting_export import sheet

TAB = "归因填报"
GUIDE = "分段说明"
COLUMNS = ("cause", "value", "owner", "receipt", "note")
HEADER = [
    "核查编号",
    "业务键或坐标",
    "币种",
    "分段",
    "本段应核（元）",
    "序号",
    "核对提示",
    "核实原因",
    "归因金额（元）",
    "责任人",
    "凭据定位",
    "事实与拆分依据",
    "原始标识",
]


def source(facts, proof):
    rows = {r["ref"]: r for r in facts["items"]}
    coverage = proof["coverage"]
    lines = proof["form"]["allocations"]
    if coverage["orphaned"] or any(v["stale"] for v in coverage["items"]):
        raise ValueError("复算依据已变化，请处理失效分段后重新导出")
    overview = [
        ["项目内部", "归因工作底稿，不能直接用于报送"],
        ["调查依据", facts["stamp"]],
        ["当前归因", spec.digest(lines)],
        ["粒度", facts["run"]["name"] + " · " + facts["run"]["grain"] + " · " + facts["run"]["date"]],
        [
            "填写",
            "仅填写「归因填报」H 至 L 列。需要多个原因时复制本段一整行追加，在新行完整填写。不得删除原行。",
        ],
        ["金额", "对应币种的元，本次减基准。分段内可拆分正负数，逐条写明凭据与抵消依据。非金额核查留空。"],
        ["范围", "缺独立复算的分段不列入，回到调查补齐复算后再下载。每段最多 12 条。无证据请留空。"],
        ["原值", "部分回填时，空白保留该行已有值。需删除原记录请在页面操作。原始标识用于核对，不证明身份。"],
        ["回收", "只更新预览，不自动保存或提报。核对后在调查原因区勾选对应原因，并补齐该类凭据。"],
    ]
    for cause, (_, guide, needs) in delta_review.CAUSES.items():
        overview.append([cause, guide + "　核实依据　" + "、".join(needs)])
    matrix = {}
    for part in coverage["items"]:
        if part["leg"] == "unverified":
            continue
        r = rows[part["ref"]]
        values = lines.get(part["id"], [{}])
        for ix, line in enumerate(values, 1):
            cells = [
                r["ref"],
                delta_files.keys(r),
                r["currency"],
                part["label"],
                part["target"] or "",
                str(ix),
                part["hint"],
                *[line.get(k, "") for k in COLUMNS],
            ]
            sign = spec.digest([part["anchor"], cells])
            matrix[sign] = (part, cells + [sign])
    if not matrix:
        raise ValueError("请先补齐独立复算，当前没有可拆分的分段")
    return overview, matrix


def template(facts, proof):
    overview, matrix = source(facts, proof)
    main = sheet(
        TAB,
        HEADER,
        [row for _, row in matrix.values()],
        [24, 38, 12, 17, 23, 9, 52, 23, 25, 19, 35, 50, 39],
        "C2",
    )
    main["entry"] = "parts"
    return standards.download(
        mapping_excel.write_workbook([main, sheet(GUIDE, overview[0], overview[1:], [27, 100])]),
        "RegPilot-Cause-Allocation-" + facts["stamp"][:10],
    )


def parse(facts, proof, encoded):
    intro, matrix = source(facts, proof)
    doc = mapping_excel.read_workbook("归因.xlsx", encoded)
    if set(doc["warnings"]) - {mapping_excel._WARNING_VALUES}:
        raise ValueError("归因表出现公式、链接或不支持的格式，请检查原表")
    sheets = {s["name"]: s["rows"] for s in doc["sheets"]}
    if (
        len(doc["sheets"]) != 2
        or set(sheets) != {TAB, GUIDE}
        or not sheets[TAB]
        or sheets[GUIDE] != intro
        or sheets[TAB][0] != HEADER
        or any(s.get("hidden") or s.get("merges") for s in doc["sheets"])
    ):
        raise ValueError("归因依据、现有输入或工作表已变动，请使用当前模板")
    seen = set()
    collected = defaultdict(list)
    for i, row in enumerate(sheets[TAB][1:], 2):
        if not any(row):
            continue
        mark = row[-1]
        if len(row) != len(HEADER) or mark not in matrix or matrix[mark][1][:7] != row[:7]:
            raise ValueError(f"第 {i} 行原始标识或分段有变动，请下载新模板")
        part, prior = matrix[mark]
        # Do not let a sort order decide which duplicate overrides an existing item.
        # The first returned occurrence may keep defaults only if no row was copied.
        seen.add(mark)
        collected[mark].append((i, [v.strip() for v in row[7:12]]))
    if set(matrix) != seen:
        raise ValueError("请保留全部原始核查行")
    edits = defaultdict(list)
    for mark, (part, prior) in matrix.items():
        values = collected[mark]
        if len(values) > delta_parts.MAX_SPLITS:
            raise ValueError("每段最多 12 条")
        for n, cells in values:
            if len(values) > 1:
                if any(not cells[j] for j in (0, 2, 3, 4)) or (part["target"] is not None and not cells[1]):
                    raise ValueError(f"第 {n} 行属于拆分行，请逐列完整填写")
            else:
                cells = [v or old for v, old in zip(cells, prior[7:12], strict=True)]
            if not any(cells):
                continue
            entry = dict(zip(COLUMNS, cells, strict=True)) | dict(anchor=part["anchor"])
            if entry["cause"] and entry["cause"] not in part["choices"]:
                raise ValueError(f"第 {n} 行的原因与分段不匹配")
            if part["target"] is None and entry["value"]:
                raise ValueError(f"第 {n} 行是非金额核查，请将金额栏留空")
            edits[part["id"]].append(entry)
    normalized = delta_parts.normalize(facts, dict(edits), delta_review.CAUSES)
    old = proof["form"]["allocations"]
    changed = [key for key in sorted(set(old) | set(normalized)) if old.get(key) != normalized.get(key)]
    return dict(allocations=normalized, changed=changed)


def exhibits(facts, proof):
    cov = proof["coverage"]
    sources = {v["ref"]: v for v in facts["items"]}
    rows = []
    entries = []
    cells = proof["form"]["allocations"]
    for s in cov["items"]:
        r = sources[s["ref"]]
        rows.append(
            [
                s["ref"],
                delta_files.keys(r),
                r["currency"],
                s["label"],
                s["target"],
                s["allocated"],
                s["remaining"],
                "已填齐" if s["ready"] else "待核实",
                "；".join(s["issues"]),
                s["hint"],
                s["anchor"],
            ]
        )
        for piece in cells.get(s["id"], []):
            entries.append(
                [s["ref"], r["currency"], s["label"], *[piece[k] for k in COLUMNS], piece["anchor"]]
            )
    for missing in cov["orphaned"]:
        ref = missing.split(".")[0]
        for piece in cells[missing]:
            entries.append(
                [
                    ref,
                    sources[ref]["currency"],
                    "已失效 · " + missing,
                    *[piece[k] for k in COLUMNS],
                    piece["anchor"],
                ]
            )
    causes = []
    totals = []
    for v in cov["groups"]:
        ccy = v["currency"] or "未标注"
        totals.append(
            [
                ccy,
                v["counts"]["ready"],
                v["counts"]["segments"],
                *[v["amounts"][k] for k in ("net", "gross", "explained", "open", "openAbs", "gap")],
            ]
        )
        for g in v["causes"]:
            causes.append([ccy, g["name"], g["count"], g["other"], g["net"], g["gross"]])
    return [
        handover._sheet(
            "分段覆盖",
            [
                "币种",
                "已填齐段数",
                "总段数",
                "净差额",
                "各段绝对额",
                "已填齐净额",
                "待核净额",
                "待核段绝对额",
                "未填平绝对额",
            ],
            totals,
            [15, 18, 16, 24, 24, 24, 24, 24, 25],
        ),
        handover._sheet(
            "按原因归集",
            ["币种", "已填齐段的原因", "拆分条数", "非金额条数", "净影响（元）", "绝对额（元）"],
            causes,
            [15, 32, 20, 21, 28, 28],
        ),
        handover._sheet(
            "逐段核对",
            [
                "核查编号",
                "业务键或坐标",
                "币种",
                "分段",
                "应核金额",
                "已填金额",
                "未填平",
                "状态",
                "待核实",
                "核对提示",
                "分段摘要",
            ],
            rows,
            [25, 42, 13, 20, 24, 24, 23, 15, 45, 51, 66],
        ),
        handover._sheet(
            "逐笔归因",
            [
                "核查编号",
                "币种",
                "分段",
                "原因",
                "归因金额（元）",
                "责任人",
                "凭据定位",
                "事实说明",
                "关联分段摘要",
            ],
            entries,
            [24, 13, 20, 26, 25, 19, 35, 54, 65],
        ),
    ]


def explanation(proof):
    c = proof["coverage"]
    blocks = [
        ("section", "逐笔归因与待核范围"),
        (
            "p",
            f"共 {c['count']} 段，已填齐 {c['ready']} 段，待核 {c['remaining']} 段，登记 {c['lines']} 条。仅统计已填齐段的原因。凭据有效性及原因仍需复核。",
        ),
        (
            "p",
            "本次、基准、调前三段按同一方向分开核对。各段绝对额可能高于原差额绝对值。未填平按每段余额取绝对值，待核段按整段绝对额计。",
        ),
    ]
    if c["orphaned"]:
        blocks.append(("meta", f"另有 {len(c['orphaned'])} 段已失效，请核实过往归因。"))
    if len(c["groups"]) > 40:
        blocks.append(
            ("meta", f"分为 {len(c['groups'])} 个币种标识，请核实分组及金额，详见同版本 Excel 底稿。")
        )
        return blocks

    def m(v):
        return "—" if v is None else v

    for g in c["groups"]:
        a = g["amounts"]
        blocks.append(
            (
                "meta",
                f"{g['currency'] or '币种未标注'} · 元　待核段绝对额 {m(a['openAbs'])}　未填平绝对额 {m(a['gap'])}",
            )
        )
        if g["causes"]:
            blocks.append(
                (
                    "table",
                    (
                        ["已填齐段的原因", "条数", "非金额", "净影响", "绝对额"],
                        [
                            [v["name"], str(v["count"]), str(v["other"]), m(v["net"]), m(v["gross"])]
                            for v in g["causes"]
                        ],
                        [2450, 950, 1000, 2600, 2600],
                    ),
                )
            )
    return blocks


def assignment_rows(facts, proof):
    currencies = {r["ref"]: r["currency"] or "币种未标注" for r in facts["items"]}
    c = proof["coverage"]
    raw = proof["form"]["allocations"]
    rows = []
    for s in c["items"]:
        for v in raw.get(s["id"], []):
            rows.append(
                [
                    s["ref"] + " / " + currencies[s["ref"]] + " " + s["label"],
                    v["cause"] or "待核实",
                    v["value"] or "—",
                    v["owner"] or "待指派",
                    v["receipt"] or "待补证",
                ]
            )
    if not rows:
        return []
    count = len(rows)
    caption = (
        f"逐项列示已登记的 {count} 条。"
        if count <= 12
        else f"按核查顺序列示前 12 条，已登记 {count} 条对应当前分段的记录。"
    )
    return [
        ("section", "分段责任与原始凭据"),
        ("keep-meta", caption + "请按核查编号在同版本 Excel 查阅业务键、分段状态和事实说明。"),
        (
            "table",
            (
                ["核查编号 / 币种 / 分段", "原因", "金额（元）", "责任人", "凭据定位"],
                rows[:12],
                [2450, 1750, 1650, 1550, 2300],
            ),
        ),
    ]
