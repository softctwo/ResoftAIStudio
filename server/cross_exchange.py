"""Typed plan workbooks, summaries and formula-free evidence packages."""

import io
import json
import tempfile
import zipfile

from . import cross_plan, cross_demo, handover, mapping_excel, quality_cases, quality_evidence
from .analysis_tools import _report, _md

PAGES = {
    "勾稽计划": (
        "plan",
        ["name", "date", "extra", "scope"],
        ["计划名称", "报告日", "扩展维度名", "范围与口径说明"],
        [38, 20, 23, 88],
    ),
    "来源表": (
        "sources",
        ["id", "name", "date", "org", "currency", "extra"],
        ["来源代号", "制度与表名", "报告日列", "机构列", "币种列", "扩展维度列"],
        [17, 37, 24, 23, 23, 24],
    ),
    "核对指标": (
        "metrics",
        ["id", "name", "source", "op", "field", "unit", "where", "values"],
        ["指标代号", "指标名称", "来源代号", "汇总方式", "度量列", "单位", "筛选列", "允许值"],
        [16, 37, 14, 17, 24, 15, 24, 38],
    ),
    "勾稽关系": (
        "rules",
        ["id", "message", "left", "operator", "right", "tolerance", "level", "ref"],
        ["关系编号", "检查目标", "左式", "比较符", "右式", "容差", "级别", "口径依据"],
        [16, 42, 32, 14, 32, 16, 14, 54],
    ),
}
MANUAL = [
    (
        "使用范围",
        "示例为虚构项目约定。需由项目组逐条确认适用制度、报告期、口径和例外。计划不绑定材料，导入后请重新选择项目文件。",
    ),
    (
        "共同维度",
        "全部来源限定同一报告日。按机构、币种及可选扩展维度的文本值核对，保留前导零。不同名称的来源列填在同一列角色下。",
    ),
    (
        "来源表",
        "2 至 24 张不同表。日期取自每行，使用 YYYY-MM-DD 或 YYYYMMDD。若定义扩展维度，所有表都要指定该列。超过上限时按主题分包。",
    ),
    (
        "核对指标",
        "2 至 96 项。求和或单值可选分、元、千元、万元、亿元或笔。单值要求组内恰好一条。计数按筛选后行数统计，单位为笔，不填度量列。",
    ),
    (
        "过滤条件",
        "筛选列和允许值都可留空。多个允许值使用竖线 | 分开，文本去首尾空格后精确比较。全部来源维度组的并集均应参与核对，无匹配不按零处理。",
    ),
    (
        "勾稽关系",
        "1 至 96 条。代号由英文字母开头，可含数字与下划线。每侧至多 8 个代号，支持加减，无等号前缀。每条关系需引用至少两张表，不重复使用同一代号。",
    ),
    (
        "比较符",
        "= 比较绝对差额。<= 允许左式比右式多出容差。>= 允许右式比左式多出容差。金额容差按原币元，笔数按整数笔。不同币种始终分开。",
    ),
    (
        "复测",
        "复测锁定报告日、维度、来源列和关系。变化的口径应另建计划。整组缺失会保留为异常直至恢复，其余问题也须按原规则重新核实。",
    ),
]


def sheets(plan):
    pages = []
    for name, (key, keys, columns, widths) in PAGES.items():
        rows = [plan] if key == "plan" else plan[key]
        table = dict(
            name=name,
            headerRow=1,
            freeze="B2",
            widths=widths,
            rows=[columns] + [[row.get(k, "") for k in keys] for row in rows],
        )
        pages.append(table)
    pages.append(handover._sheet("用法", ["项目", "说明"], MANUAL, [22, 112]))
    return pages


def workbook(plan=None):
    data = mapping_excel.write_workbook(sheets(plan or cross_demo.plan()))
    return handover.Download(
        io.BytesIO(data),
        len(data),
        "RegPilot-cross-plan.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def parse(encoded):
    book = mapping_excel.read_workbook("cross.xlsx", encoded)
    if mapping_excel._WARNING_FORMULAS in book["warnings"]:
        raise ValueError("请将公式转为值。勾稽关系填写指标代号和加减号，无需 Excel 表达式")
    tabs = {t["name"]: t["rows"] for t in book["sheets"] if not t["hidden"]}
    plan = {}
    for name, (key, keys, columns, _) in PAGES.items():
        rows = tabs.get(name)
        if not rows or rows[0] != columns:
            raise ValueError("请保留模板工作表及完整表头 · " + name)
        values = [dict(zip(keys, r, strict=True)) for r in rows[1:] if any(v.strip() for v in r)]
        if key == "plan":
            if len(values) != 1:
                raise ValueError("每个文件请保留一行勾稽计划")
            plan.update(values[0])
        else:
            plan[key] = values
    return cross_plan.normalize(plan)


def relation_rows(plan, result):
    for r, c in zip(plan["rules"], result["counts"], strict=True):
        yield [
            r["id"],
            r["message"],
            r["field"],
            r["level"],
            r["tolerance"],
            r["unit"],
            c["checked"],
            c["failed"],
            c["peak"],
            r["ref"],
        ]


COLUMNS = [
    "编号",
    "检查目标",
    "关系",
    "级别",
    "容差",
    "口径单位",
    "核对组",
    "异常组",
    "最大绝对差",
    "口径依据",
]


def receipt(row, cfg, result):
    plan = cfg["plan"]
    summary = f"{len(plan['sources'])} 张表、{result['rows']:,} 条记录，按 {result['groups']:,} 个维度组执行 {result['checks']:,} 次勾稽，{result['issues']:,} 项异常，涉及 {result['bad']:,} 组。"
    if result["coverage"]["missing"]:
        summary += f"上轮 {result['coverage']['missing']} 组缺失。"
    report = _report(
        "cross",
        _md(plan["name"]),
        summary,
        [("分组", result["groups"]), ("勾稽项", result["checks"]), ("异常", result["issues"])],
        COLUMNS,
        list(relation_rows(plan, result)),
        [
            "核对来源文件摘要与同一报告日",
            "按共同维度汇集各指标，保留来源行",
            "精确计算关系，逐组比较上轮结果",
            summary,
        ],
        result["issues"],
        f"报告日 {plan['date']} · 维度 {_md(' + '.join(plan['keys']))}。金额按原币元核对，笔数单独核对。\n\n{_md(plan['scope'])}。仅反映项目定义的关系，不构成监管机构的认定。",
    )
    report.update(matrixId=row["id"], filename=f"cross-{row['id'][:8]}.md")
    return report


def download(service, run, parent, body):
    if body.get("confirmed") is not True:
        raise ValueError("底稿含全部来源记录，请确认内部导出授权")
    cfg = json.loads(run["config"])
    plan = cfg["plan"]
    result = json.loads(run["summary"])
    with service.db() as db:
        tickets = quality_cases.linked(db, run)
    tabs = [
        handover._sheet(
            "执行范围",
            ["项目", "记录"],
            [
                ["范围", "仅限项目内部。包含全部来源行，不能直接作为对客交付文件。"],
                ["计划", plan["name"]],
                ["演练", "是" if cfg["demo"] else "否"],
                ["轮次", run["revision"]],
                ["经办人", run["actor"]],
                ["报告日", plan["date"]],
                ["底稿 SHA-256", run["sha"]],
                ["上轮 SHA-256", parent["sha"] if parent else ""],
                ["分组", result["groups"]],
                ["关系执行数", result["checks"]],
                ["异常项", result["issues"]],
                ["影响组", result["bad"]],
                *result["changes"].items(),
            ],
            [30, 92],
        ),
        handover._sheet(
            "关系结果", COLUMNS, relation_rows(plan, result), [14, 37, 32, 14, 14, 14, 14, 14, 22, 48]
        ),
        handover._sheet(
            "来源摘要",
            ["代号", "文件", "工作表", "表头行", "文件 SHA-256", "行数", "未命中任一指标"],
            [
                (
                    k,
                    v["name"],
                    v["source"]["sheet"],
                    v["source"]["header"],
                    v["sha"],
                    result["profiles"][k]["rows"],
                    result["profiles"][k]["excluded"],
                )
                for k, v in cfg["inputs"].items()
            ],
        ),
        handover._sheet(
            "关联问题",
            ["编号", "规则", "工单版本", "标题", "责任人", "进度", "本轮", "上轮"],
            [
                [r[k] for k in ("id", "rule", "version", "title", "owner", "status", "count", "prior")]
                for r in tickets
            ],
        ),
    ]
    handle = tempfile.TemporaryFile(dir=service.root)
    try:
        with (
            quality_evidence.evidence(service, run, parent) as db,
            zipfile.ZipFile(handle, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as out,
        ):
            archive = handover.Package(out)
            archive.data("01_执行报告.xlsx", mapping_excel.write_workbook(tabs))
            archive.data("02_复用计划.xlsx", mapping_excel.write_workbook(sheets(plan)))
            archive.csv(
                "03_逐组结果.csv",
                [*plan["keys"], "关系", "左值", "右值", "差额", "结果", "原因", "本轮变化", "上轮结果"],
                (
                    [
                        *json.loads(r["g"]),
                        *(
                            r[k]
                            for k in ("rule", "lv", "rv", "delta", "reason", "problem", "change", "prior")
                        ),
                    ]
                    for r in db.execute("SELECT * FROM checks ORDER BY flag DESC,rule,g")
                ),
            )

            def aggregated():
                for row in db.execute("SELECT * FROM buckets ORDER BY g"):
                    group = json.loads(row["g"])
                    for name, entry in json.loads(row["totals"]).items():
                        yield [*group, name, entry["count"], entry["invalid"], entry["value"], entry["issue"]]

            archive.csv(
                "04_指标贡献.csv",
                [*plan["keys"], "指标", "匹配行数", "无效行数", "折算值", "异常"],
                aggregated(),
            )
            for alias, src in cfg["inputs"].items():
                archive.csv(
                    f"明细/{alias}.csv",
                    ["源行", "贡献指标及折算值", *src["headers"]],
                    (
                        [r["line"], r["matched"], *json.loads(r["cells"])]
                        for r in db.execute("SELECT * FROM raw WHERE src=? ORDER BY line", (alias,))
                    ),
                )
            out.writestr(
                "manifest.json",
                json.dumps(
                    dict(format="regpilot.cross.v1", scope="internal", run=run["id"], files=archive.manifest),
                    ensure_ascii=False,
                    indent=2,
                ),
            )
        size = handle.tell()
        handle.seek(0)
        return handover.Download(handle, size, "RegPilot-cross-" + run["id"][:8] + ".zip")
    except BaseException:
        handle.close()
        raise
