"""Generate paired metrics and a complete, value-only field ledger after sealing."""

from __future__ import annotations

from collections import Counter

from server import mapping_excel, scenario_compare, scenario_sheet
from server.meeting_export import sheet
from .experiment import save

NAMES = {
    "single": "单场景",
    "multi": "多场景",
    "dev": "开发",
    "holdout": "原留出",
    "all": "全部",
    "unlabeled": "无对照",
}
METRICS = (("direct", "直取来源"), ("strict", "严格一致"), ("whole", "整组一致"))


def percent(value, n):
    return f"{value * 100 / n:.1f}%" if n else "—"


def change(a, b, k):
    n = a.get(k, 0)
    if n != b.get(k, 0):
        raise ValueError("两版分母不一致")
    x, y = a.get(k + "_hit", 0), b.get(k + "_hit", 0)
    return [
        str(n),
        str(x),
        str(y),
        percent(x, n),
        percent(y, n),
        f"{(y - x) * 100 / n:+.1f}" if n else "—",
    ]


def summary(metrics):
    rows = []
    for key, m in metrics.items():
        if not m["before"]:
            continue
        scene, part = key.split("/")
        r = m["relations"]
        n, x, y = r["distinct"], r["distinctBefore"], r["distinctAfter"]
        rows.append(
            [
                NAMES[scene],
                NAMES[part],
                str(m["before"]["tables"]),
                str(m["answered"]),
                "去重直取关系",
                str(n),
                str(x),
                str(y),
                percent(x, n),
                percent(y, n),
                f"{(y - x) * 100 / n:+.1f}" if n else "—",
                str(r["distinctGain"]),
                str(r["distinctLoss"]),
                "—",
                "—",
                "—",
            ]
        )
        for k, name in METRICS:
            rows.append(
                [
                    NAMES[scene],
                    NAMES[part],
                    str(m["before"]["tables"]),
                    str(m["answered"]),
                    name,
                    *change(m["before"], m["after"], k),
                    *[
                        str(m["paired"].get(k + "_" + flag, 0)) if k != "whole" else "—"
                        for flag in ("gained", "lost")
                    ],
                    str(m["newWrong"]),
                    str(m["corrected"]),
                    str(m["fieldDecisions"]),
                ]
            )
    return sheet(
        "分组结果",
        "分类 分组 表数 有答复表 口径 分母 原命中 新命中 原比例 新比例 百分点 新增命中 退步 新增错答 错转对 指定字段".split(),
        rows,
        [12, 12, 9, 13, 14, 10, 11, 11, 12, 12, 12, 12, 11, 12, 11, 12],
        "F2",
    )


def export(out, metrics, doc, labels, split, before, after, evidence, left, right):
    guide = [
        ["评测类别", evidence["kind"]],
        [
            "去重直取关系",
            "每个目标表、目标字段与参照物理来源列的组合只计一次，任一整路配对中命中即算。可区分覆盖重复场景和找到新来源。",
        ],
        ["问题包指纹", evidence["plan"]],
        [
            "对照范围",
            f"目标 {len(labels)} 张，有参照 {len(left)} 张，无参照 {len(labels) - len(left)} 张。未答复的表保留元数据初稿。",
        ],
        [
            "直取来源",
            "按整张表的场景配对后，直取的物理系统、表和列相同。严格一致还要求加工方式及常量相同。",
        ],
        [
            "整组一致",
            "同一目标字段各场景取法的完整集合一致，含重复次数。条件、汇总、关联基数没有评分。",
        ],
        [
            "分母",
            "保留漏路、未答和错答。复杂加工、别名未解等在明细中列出，不计严格分。额外分支在逐表结果中列出。",
        ],
        [
            "配对变化",
            "两次分别按主表及附表线索整路配对。同一参照组换了初稿分支时标出，不按字段命中挑选。",
        ],
        [
            "错答",
            "严格项中提出了错误取法。新增错答含从未答变错答。错转对不含从未答变正确。最后三列按严格项计数。",
        ],
        [
            "人工信息",
            "专家指定来源表、常量、日期、置空或暂缓在明细和逐表结果中单列，不能归为独立推断收益。",
        ],
        [
            "适用边界",
            {
                "历史范围回放": "仅复现旧表清单的结构线索，不代表真实访谈或独立泛化。旧字典可能来自原 Mapping。",
                "专家确认": "离线签认为填写人声明，身份和授权需另行核验。",
                "合成演练": "全部题目和口径均为合成，不能代表客户项目。",
            }[evidence["kind"]],
        ],
    ]
    overview, details, extras, errors, scope = [], [], [], Counter(), []
    for t in doc["targets"]:
        k = t["id"]
        name = t["label"] or t["table"]
        part = NAMES[split[k]]
        reply = evidence["records"].get(k)
        if reply:
            for j, route in enumerate(reply["reply"]["routes"], 1):
                scope.append(
                    [
                        part,
                        name,
                        k,
                        str(j),
                        str(route["base"] or "新增"),
                        " / ".join(after[k]["branches"][j - 1]["main"]),
                        route["title"],
                        route["scope"],
                        "限定来源" if route["closed"] else "仅范围",
                        str(len(route["links"])),
                        str(len(route["rules"])),
                        reply["basis"],
                    ]
                )
        if k not in left:
            continue
        scene = NAMES[left[k]["group"]]
        a, b = left[k]["stats"], right[k]["stats"]
        diff = scenario_compare.paired(
            labels[k], before[k], after[k], a, b, left[k]["audit"], right[k]["audit"]
        )
        c = diff["counts"]
        overview.append(
            [
                part,
                scene,
                name,
                k,
                "是" if reply else "否",
                str(a["groups"]),
                str(a["pred"]),
                str(b["pred"]),
                str(b["missing"]),
                str(b["extra"]),
                str(b["matched"]),
                *(v for metric, _ in METRICS for v in change(a, b, metric)[:3]),
                *[
                    str(c[z])
                    for z in (
                        "新增命中",
                        "退步",
                        "enteredWrong",
                        "rematched",
                        "fieldDecisions",
                        "manualGain",
                    )
                ],
                str(a["wrong"]),
                str(b["wrong"]),
                str(a["unanswered"]),
                str(b["unanswered"]),
            ]
        )
        fields = {f["id"]: f for f in t["fields"]}
        for group in diff["groups"]:
            for row in group["rows"]:
                f = fields[row["fid"]]
                ref = row.get("ref", {})
                revised = row["after"] or {}
                prefix = [
                    part,
                    scene,
                    name,
                    str(group.get("index", "—")),
                    f["field"],
                    f["name"],
                    row["state"],
                ]
                if group.get("extra"):
                    extras.append(
                        prefix
                        + [
                            scenario_sheet.string(row["before"]),
                            scenario_sheet.string(row["after"]),
                        ]
                    )
                    continue
                errors[
                    (part, scene, row["state"], row["errorBefore"], row["errorAfter"])
                ] += 1
                details.append(
                    prefix
                    + [
                        str((group["before"] or {}).get("index", "")),
                        str((group["after"] or {}).get("index", "")),
                        scenario_sheet.string(row["before"]),
                        scenario_sheet.string(row["after"]),
                        scenario_sheet.string(ref),
                        str(ref["line"] or ""),
                        row["errorBefore"],
                        row["errorAfter"],
                        "是" if row["newWrong"] else "",
                        "是" if group.get("rematch") else "",
                        revised.get("decision", ""),
                        "是" if ref["implicitAlias"] else "",
                        k,
                        row["fid"],
                        " / ".join(ref["rawSource"]),
                        ("是" if row["directBefore"] else "否")
                        if row["direct"]
                        else "—",
                        ("是" if row["directAfter"] else "否")
                        if row["direct"]
                        else "—",
                    ]
                )
    parts = [
        sheet("说明", ["项目", "内容"], guide, [20, 98]),
        summary(metrics),
        sheet(
            "逐表结果",
            "分组 分类 目标表 目标ID 有答复 参照组 原路 新路 漏路 多路 主表有锚 直取项 原直取 新直取 严格项 原严格 新严格 整组项 原整组 新整组 新增命中 退步 新增错答 重新配对 字段指定 指定增益 原错答 新错答 原未答 新未答".split(),
            overview,
            [12, 12, 30, 24] + [12] * 26,
            "D2",
        ),
        sheet(
            "范围答复",
            "分组 目标表 目标ID 新路 原路 主表 场景 条件 关联边界 关联数 例外数 依据".split(),
            scope,
            [12, 30, 24, 10, 10, 42, 30, 44, 16, 10, 10, 35],
            "D2",
        ),
        sheet(
            "变化归因",
            "分组 分类 严格对照 原诊断 新诊断 数量".split(),
            [[*k, str(n)] for k, n in errors.most_common()],
            [13, 13, 18, 30, 30, 12],
        ),
    ]
    header = "分组 分类 目标表 参照组 目标字段 中文名 严格对照 原路 新路 仅元数据 答复后 参照答案 参照行 原诊断 新诊断 新增错答 重新配对 字段指定 隐含别名 目标ID 字段ID 原始来源 原直取命中 新直取命中".split()
    for i in range(0, len(details), 20000):
        parts.append(
            sheet(
                "逐字段对照" + (str(i // 20000 + 1) if i else ""),
                header,
                details[i : i + 20000],
                [
                    12,
                    12,
                    28,
                    10,
                    23,
                    24,
                    16,
                    9,
                    9,
                    45,
                    45,
                    48,
                    10,
                    23,
                    23,
                    13,
                    12,
                    16,
                    13,
                    23,
                    23,
                    46,
                    14,
                    14,
                ],
                "H2",
            )
        )
    if extras:
        parts.append(
            sheet(
                "额外分路",
                header[:7] + ["仅元数据", "答复后"],
                extras,
                [12, 12, 25, 10, 23, 24, 16, 43, 43],
                "H2",
            )
        )
    save(out / "Mapping-访谈前后逐字段.xlsx", mapping_excel.write_workbook(parts))
