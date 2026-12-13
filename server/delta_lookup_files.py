"""Project-only exhibits for independently matched source sheets."""

from __future__ import annotations
from . import delta_math, handover


def location(config):
    place = config["source"]
    return (place["sheet"] or "文本表") + " · 表头行 " + str(place["header"])


def scope(config):
    date = config["day"] or "按凭据确认日期"
    currency = config["currency"] or "按凭据确认币种"
    return "　".join(
        filter(
            None,
            (date, config["reportDay"], "仅报告日" if config["onlyDay"] else "", currency, config["fixed"]),
        )
    )


def exhibits(facts, matches):
    sources = []
    details = []
    business = {r["ref"]: " / ".join(r["key"]) for r in facts["items"]}
    keys = " / ".join(f["left"] for f in facts["run"]["fields"])
    for plan in matches:
        cfg = plan["config"]
        role = delta_math.LABELS[cfg["kind"]]
        s = plan["stats"]
        sources.append(
            [
                role,
                plan["name"],
                location(cfg),
                keys,
                " / ".join(cfg["keys"]),
                cfg["amount"],
                cfg["unit"],
                scope(cfg),
                cfg["basis"],
                s["read"],
                s["outside"],
                s["empty"],
                s["filtered"],
                len(plan["rows"]),
                len(plan["retained"]),
                plan["sha"],
                plan["stamp"],
            ]
        )
        for row in plan["rows"]:
            details.append(
                [
                    row["ref"],
                    business[row["ref"]],
                    role,
                    plan["name"],
                    location(cfg),
                    row["line"],
                    cfg["reportDay"],
                    row["currency"],
                    cfg["amount"],
                    row["raw"],
                    cfg["unit"],
                    row["value"],
                    "同值补证" if row["ref"] in plan["retained"] else "底稿带入",
                    row["filtered"],
                    plan["sha"],
                ]
            )
    return [
        handover._sheet(
            "匹配来源",
            [
                "复算项目",
                "项目材料",
                "工作表与表头",
                "调查键列",
                "底稿键列（按序）",
                "底稿金额列",
                "原单位",
                "日期与币种",
                "核实依据",
                "读取行数",
                "其他键行",
                "空键行",
                "排除其他日期行",
                "引用项",
                "其中同值补证",
                "材料 SHA-256",
                "匹配摘要",
            ],
            sources,
            [21, 36, 28, 29, 29, 21, 11, 50, 54, 14, 13, 12, 19, 11, 16, 72, 72],
        ),
        handover._sheet(
            "匹配原行",
            [
                "核查编号",
                "业务键或指标",
                "复算项目",
                "项目材料",
                "工作表与表头",
                "原行号",
                "报告日",
                "核实币种",
                "底稿金额列",
                "原值",
                "原单位",
                "元值",
                "关联方式",
                "本键排除其他日期行",
                "材料 SHA-256",
            ],
            details,
            [25, 36, 21, 36, 28, 12, 15, 14, 21, 32, 11, 34, 16, 22, 72],
        ),
    ]


def explanation(matches):
    rows = []
    for plan in matches:
        cfg = plan["config"]
        rows.append(
            [
                delta_math.LABELS[cfg["kind"]],
                plan["name"] + "　" + location(cfg),
                " / ".join(cfg["keys"]) + " → " + cfg["amount"] + "（" + cfg["unit"] + "）　" + scope(cfg),
                f"{len(plan['rows'])} 项，含同值补证 {len(plan['retained'])} 项",
            ]
        )
    return [
        ("section", "复算底稿与取数依据"),
        (
            "table",
            (["复算项目", "原始材料", "键列、金额与核实范围", "实际引用"], rows, [1650, 2550, 3850, 1550]),
        ),
        (
            "p",
            "调查表的「匹配来源」「匹配原行」列出材料摘要、原行号和元值。底稿键一致只能确认引用位置，来源独立性及业务口径仍需复核。",
        ),
    ]
