"""Quality evidence pinned to this version of an investigation, independent of later page filters."""

from collections import Counter
import json
from . import handover
from .delta_quality import SIDES, LABEL


def exhibits(facts, later):
    data = facts["run"]["quality"]
    rules = {r["id"]: r for r in data["rules"]}
    basis = [
        ["双侧核对依据", data["pin"]["token"]],
        ["原报文一致但命中质量的键数", data["consistent"]],
        ["合并命中项", data["total"]],
        ["口径", data["scope"]],
        ["原值说明", "按原报文键和源行取证。每列超过 240 字的值显示摘要，完整值回查两侧原件。"],
    ]
    for side in SIDES:
        report = data[side]
        label = LABEL[side]
        basis.extend(
            [
                [label + "测试", report["name"] + f" · R{report['revision']} · " + report["id"]],
                [label + "原件", report["file"]],
                [label + "测试底稿摘要", report["sha"]],
            ]
        )
    if book := data.get("book"):
        basis.extend([["发文", book["reference"]], ["发文版本", book["id"]], ["规则摘要", book["digest"]]])
    rows = []
    for item in facts["items"]:
        for hit in item["quality"]:
            rule = rules[hit["id"]]
            for side in SIDES:
                v = hit[side]
                values = dict(zip([c[side] for c in rule["inputs"]], v["values"]))
                rows.append(
                    [
                        item["ref"],
                        item["reason"],
                        hit["id"],
                        LABEL[side],
                        v["state"],
                        item["ll" if side == "left" else "rl"],
                        v["hit"],
                        rule[side]["field"],
                        rule[side]["check"],
                        rule[side]["arg"],
                        rule[side]["message"],
                        json.dumps(values, ensure_ascii=False) if values else "范围外",
                    ]
                )
    tabs = [
        handover._sheet("质量测试依据", ["项目", "说明"], basis, [38, 85]),
        handover._sheet(
            "双侧质量命中",
            [
                "调查项",
                "原报文结论",
                "规则",
                "侧别",
                "检查结果",
                "源行或记录序号",
                "命中序号",
                "检查列",
                "检查项",
                "参数",
                "口径",
                "送测原值摘要 JSON",
            ],
            rows,
            [24, 22, 18, 12, 18, 22, 16, 24, 22, 32, 48, 70],
        ),
    ]
    if later and (quality := later.get("quality")):
        tabs.append(
            handover._sheet(
                "验证时质量复测",
                ["调查项", "规则", "本次结果", "基准结果", "本次测试", "基准测试", "复测核对摘要"],
                [
                    [
                        x["ref"],
                        q["id"],
                        q["left"],
                        q["right"],
                        quality["left"],
                        quality["right"],
                        quality["token"],
                    ]
                    for x in later["items"]
                    for q in x.get("qualityChecks", [])
                ],
                [24, 18, 24, 24, 40, 40, 74],
            )
        )
    return tabs


def narrative(facts, later):
    data = facts["run"]["quality"]
    blocks = [
        ("section", "双侧质量核查"),
        (
            "p",
            f"按业务键和规则合并 {data['total']} 项，涉及原报文比对一致的业务键 {data['consistent']} 个。命中仅作为排查起点，需单独核实适用口径与应报值。",
        ),
    ]
    if book := data.get("book"):
        blocks.append(("meta", f"引用发文 {book['reference']} · R{book['revision']} · {book['day']}"))
    counts = Counter(
        (row["id"], row["left"]["state"], row["right"]["state"])
        for item in facts["items"]
        for row in item["quality"]
    )
    blocks.append(
        (
            "table",
            (
                ["规则", "本次", "基准", "业务键数"],
                [[*k, str(n)] for k, n in counts.items()],
                [2100, 2700, 2700, 1900],
            ),
        )
    )
    blocks.extend(("meta", f"{LABEL[s]}测试 {data[s]['id']} · {data[s]['sha']}") for s in SIDES)
    if later and (quality := later.get("quality")):
        text = "、".join(quality["holds"]) or "本次 " + quality["left"] + " · 基准 " + quality["right"]
        blocks.append(("meta", "验证时质量测试　" + text))
    return blocks
