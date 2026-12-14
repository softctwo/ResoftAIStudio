"""Synthetic blind challenges for RegPilot-Analysis-Practice, and project-local sample evidence."""

from __future__ import annotations

import csv
from io import BytesIO, StringIO
from zipfile import ZIP_DEFLATED, ZipFile
from . import handover, mapping_excel, standards
from .meeting_export import sheet


DAY = "2026-11-30"
SYSTEMS = ["信贷系统", "小微贷系统", "网贷系统"]
KEYS = ["loan_no", "as_of", "ccy"]
COLUMNS = [["principal_fen"], ["balance_fen"], ["unpaid_fen", "principal_other"]]


def dump(rows):
    buf = StringIO()
    csv.writer(buf, quoting=csv.QUOTE_ALL).writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def rows():
    return [
        [["0001", DAY, "CNY", "10000"], ["0002", DAY, "CNY", "23057"], ["0001", DAY, "USD", "18810"]],
        [["0003", DAY, "CNY", "30208"], ["0004", DAY, "CNY", "0"]],
        [
            ["0005", DAY, "CNY", "46080", "46080"],
            ["0006", DAY, "CNY", "020305", "20605"],
            ["0007", DAY, "CNY", "9001", "9301"],
        ],
        [
            ["0001", DAY, "CNY", "100.00"],
            ["0001", DAY, "USD", "188.10"],
            ["0002", DAY, "CNY", "230.57"],
            ["0003", DAY, "CNY", "302.08"],
            ["0004", DAY, "CNY", "0.00"],
            ["0005", DAY, "CNY", "460.80"],
            ["0007", DAY, "CNY", "90.01"],
            ["0006", DAY, "CNY", "203.05"],
        ],
    ]


def files(content=None):
    items = content or rows()
    return [dump([[*KEYS, *x], *v]) for x, v in zip([*COLUMNS, ["principal"]], items, strict=True)]


def overlap():
    items = rows()
    items[2][1][0] = "0001"
    return files(items)[2]


def package():
    buf = BytesIO()
    with ZipFile(buf, "w", compression=ZIP_DEFLATED) as z:
        for i, (s, b) in enumerate(zip([*SYSTEMS, "独立凭据"], files(), strict=True), 1):
            z.writestr(f"0{i}-{s}.csv", b)
        z.writestr("备选-网贷跨系统重号.csv", overlap())
    return buf.getvalue()


def download():
    b = package()
    return handover.Download(BytesIO(b), len(b), "RegPilot-Candidate-Samples.zip")


def export(value):
    cfg = value["config"]
    plan = value["plan"]
    evidence = value["evidence"]
    original = cfg["baseline"]
    parts = {b["scene"]: b for b in plan["branches"]}
    info = [
        ["资料范围", "仅供项目内部核对。只提供统计和物理行号，样本不能证明全量正确。"],
        ["样本性质", "合成演练" if value["demo"] else "项目材料"],
        ["核验编号", value["id"]],
        ["核样校验", value["digest"]],
        ["初稿校验", value["draft"]],
        ["核验人", value["actor"]],
        ["目标金额", plan["target"]["field"] + " · " + (plan["unit"] or "单位待核")],
        ["目标键", " + ".join(plan["keys"])],
        ["报告日", cfg["day"]],
        ["币种", plan["currency"] or cfg["currency"]],
        ["对照表页", original["sheet"]],
        ["对照表头行", original["header"]],
        ["对照性质", cfg["role"]],
        ["依据", cfg["basis"]],
        ["对照原件", original["name"]],
        ["对照摘要", original["sha"]],
        ["对照行数", evidence["baseline"]["total"]],
        ["有效配对", evidence["baseline"]["comparable"]],
        ["对照独有行", evidence["baseline"]["orphan"]],
        ["跨分支重号键", evidence["totals"]["crossKeys"]],
        ["分支内重号键", evidence["totals"]["repeatKeys"]],
        ["对照重号键", evidence["totals"]["repeatBaseline"]],
        ["对照金额无效", evidence["baseline"]["invalidBaseline"]],
        ["对照维度异常行", evidence["baseline"]["invalid"]],
        ["异币配对", evidence["totals"]["currencyConflicts"]],
        ["导出时适用性", "当前可核对" if value["current"] else "仅供回看 · 评审范围或原稿已变更"],
        [
            "说明",
            "同一主键在多处出现时不做任意配对。相符、不符、无效之和为本场可比键数。币种属于主键时，异币分开核对。",
        ],
    ]
    source = []
    cases = []
    answers = []

    def examples(origin, out, column=""):
        for kind, samples in out["examples"].items():
            for r in samples:
                sibling = parts.get(r.get("sibling"), {}).get("system", "")
                cases.append(
                    [
                        origin,
                        column,
                        kind,
                        r["line"],
                        r.get("baseline", ""),
                        sibling,
                        r.get("other", ""),
                        r.get("reason", ""),
                    ]
                )

    examples(cfg["role"], evidence["baseline"])
    for out in evidence["branches"]:
        part = parts[out["scene"]]
        label = part["system"] + " / " + part["table"]
        f = cfg["bindings"][part["scene"]]
        source.append(
            [
                label,
                f["name"],
                f["sheet"],
                f["header"],
                part["where"] or ("全表" if part["reviewed"] else "待核"),
                out["total"],
                out["filtered"],
                out["invalid"],
                out["duplicate"],
                out["cross"],
                out["orphan"],
                out["comparable"],
                f["sha"],
            ]
        )
        examples(label, out)
        options = {v["option"]: v for v in part["candidates"]}
        for c in out["columns"]:
            option = options[c["option"]]
            answers.append(
                [
                    label,
                    option["column"],
                    option["rule"],
                    out["comparable"],
                    c["equal"],
                    c["different"],
                    c["invalid"],
                    out["status"],
                    "有区分行" if c["option"] == out["contrast"] else "",
                    len(c["against"]),
                ]
            )
            examples(label, c, option["column"])
            for other, line in c["against"].items():
                cases.append(
                    [
                        label,
                        option["column"],
                        "本列相符",
                        line["line"],
                        line["baseline"],
                        "",
                        "",
                        f"{options[other]['column']} 不符，共 {line['count']} 笔",
                    ]
                )
    tabs = [
        sheet("核样依据", ["事项", "依据"], info, [24, 98]),
        sheet(
            "场景覆盖",
            [
                "分支",
                "原件",
                "表页",
                "表头行",
                "筛选",
                "行数",
                "排除",
                "维度异常",
                "内部重号行",
                "跨系统重号行",
                "上游独有",
                "可比",
                "摘要",
            ],
            source,
            [28, 32, 20, 12, 36, 12, 12, 13, 14, 16, 14, 12, 72],
        ),
        sheet(
            "金额候选",
            ["分支", "来源列", "取法", "可比键", "相符", "不符", "无效", "分支研判", "证据提示", "区分列数"],
            answers,
            [28, 28, 16, 12, 12, 12, 12, 25, 18, 14],
        ),
        sheet(
            "原行举例",
            ["来源", "字段", "类型", "原行", "对照行", "另一分支", "另一行", "核实事项"],
            cases,
            [28, 26, 18, 12, 12, 24, 12, 50],
        ),
    ]
    for tab in tabs:
        tab["rows"] = [[str(cell) for cell in row] for row in tab["rows"]]
    return standards.download(
        mapping_excel.write_workbook(tabs), "RegPilot-Candidate-Proof-" + value["id"][:10]
    )
