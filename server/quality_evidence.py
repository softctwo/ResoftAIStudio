"""Read-only, hash-checked evidence browsing and streaming, project-internal downloads."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import zipfile
from contextlib import contextmanager, closing

from . import (
    batches,
    handover,
    mapping_excel,
    materials,
    quality_cases,
    quality_core,
    quality_wire,
    quality_direct,
    quality_plan,
    quality_population as population,
    quality_roster,
    rule_conditions,
    volume_limits,
)
from .workbench import checked


def path_for(service, row):
    path = service.root / row["project"] / "quality" / (row["id"] + ".sqlite3")
    if row["state"] != "ready" or not path.is_file() or batches.digest(path) != row["sha"]:
        raise ValueError("测试底稿未生成或校验值不符，请恢复备份后重试")
    return path


@contextmanager
def evidence(service, row, parent=None):
    with closing(sqlite3.connect(path_for(service, row).as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        if parent:
            if row["parent"] != parent["id"] or row["project"] != parent["project"]:
                raise ValueError("无法关联上轮测试")
            db.execute(
                "ATTACH DATABASE ? AS old", (path_for(service, parent).as_uri() + "?mode=ro&immutable=1",)
            )
        db.execute("PRAGMA query_only=ON")
        yield db


def query(parent, body):
    filters = []
    args = []
    for param in ("rule", "change"):
        value = checked(body.get(param, ""), 64)
        if value:
            filters.append("h." + param + "=?")
            args.append(value)
    where = " FROM hits h LEFT JOIN records r ON r.line=h.line "
    if parent:
        where += " LEFT JOIN old.records p ON p.line=h.prior "
        identity = "coalesce(r.k,p.k,'')"
    else:
        identity = "coalesce(r.k,'')"
    if body.get("current") is True:
        filters.append("h.line IS NOT NULL")
    term = checked(body.get("q", ""), 128)
    if term:
        filters.append(
            f"(instr(lower({identity}),lower(?)) OR instr(lower(h.actual),lower(?)) OR CAST(h.line AS TEXT)=? OR CAST(h.prior AS TEXT)=?)"
        )
        args.extend([term] * 4)
    if filters:
        where += " WHERE " + " AND ".join(filters)
    return "SELECT h.rowid id,h.*," + identity + " identity", where, args


def records(service, row, parent, body):
    page = body.get("page", 1)
    if type(page) is not int or not 1 <= page <= volume_limits.page_cap(quality_core.MAX_FINDINGS):
        raise ValueError("页码无效")
    size = 25
    head, where, args = query(parent, body)
    with evidence(service, row, parent) as db:
        total = db.execute("SELECT count(*)" + where, args).fetchone()[0]
        cells = [
            dict(r)
            for r in db.execute(
                head + where + " ORDER BY h.rowid LIMIT ? OFFSET ?", [*args, size, (page - 1) * size]
            )
        ]
    return dict(items=cells, page=page, total=total, size=size)


def provenance(service, run, cfg):
    spec = cfg.get("source") or {}
    if (
        cfg.get("single")
        or cfg.get("wire")
        or cfg["plan"]["kind"] == "cross"
        or spec.get("delimiter") != ","
        or spec.get("header") != 1
        or spec.get("sheet")
    ):
        return ""
    with service.db() as project:
        doc = materials.get(project, run["project"], spec.get("id"))
    if doc.get("format") != "csv" or doc["sha"] != cfg["sha"]:
        return ""
    return "合并送测" if doc.get("mergeId") else "联调输出" if doc.get("extractId") else ""


def detail(service, row, parent, body, *, show_original=False, trace_context=False):
    with evidence(service, row, parent) as db:

        def describe(rule, *snapshots):
            for record in snapshots:
                if record and (note := rule_conditions.explain(rule, record["values"])):
                    record["decision"] = note

        def result(rule, current, previous, **extra):
            if trace_context:
                extra["rule"] = rule
                for snapshot, schema in [(current, "main"), (previous, "old")]:
                    if snapshot is not None:
                        snapshot["hit"] = bool(
                            db.execute(
                                f"SELECT 1 FROM {schema}.hits WHERE line=? AND rule=?",
                                (snapshot["line"], rule["id"]),
                            ).fetchone()
                        )
            return dict(current=current, previous=previous, **extra)

        def fetch(schema, run, line, key=None):
            if not run or (line is None and not key):
                return None
            selector = "line" if line is not None else "k"
            found = db.execute(
                f"SELECT line,k,raw FROM {schema}.records WHERE {selector}=?",
                (line if line is not None else key,),
            ).fetchone()
            if not found:
                return None
            config = json.loads(run["config"])
            headers = config["headers"]
            values = json.loads(found["raw"])
            origin = provenance(service, run, config)
            return dict(
                **(
                    quality_direct.original(
                        service, run["project"], db, schema, config, found["line"], values
                    )
                    if show_original
                    else {}
                ),
                **({"wire": config["wire"]} if config.get("wire") else {}),
                **({"origin": origin} if origin else {}),
                line=found["line"],
                identity=found["k"],
                values=dict(zip(headers, values, strict=True)),
            )

        if "composition" in body:
            sweep = json.loads(row["summary"]).get("sweep")
            index = body["composition"]
            if (
                not trace_context
                or not parent
                or not sweep
                or sweep.get("reason")
                or type(index) is not int
                or not 1 <= index <= sweep["rows"]
            ):
                raise ValueError("请先选择已核实的组成变动项")
            rec = db.execute("SELECT * FROM composition_changes WHERE rowid=?", (index,)).fetchone()
            if not rec or rec["held"]:
                raise ValueError("本笔超出核对范围，请分路核实")
            rule = next(
                (
                    r
                    for r in json.loads(row["config"])["plan"]["rules"]
                    if r["id"] == rec["rule"] and r["field"] == rec["field"]
                ),
                None,
            )
            if rule is None:
                raise ValueError("原计划未包含所选组合字段")
            current = fetch("main", row, rec["line"])
            previous = fetch("old", parent, rec["prior"])
            if (
                not current
                or not previous
                or not current["identity"]
                or current["identity"] != previous["identity"]
            ):
                raise ValueError("两轮原行未按键对齐")
            describe(rule, current, previous)
            return result(rule, current, previous)

        if "condition" in body:
            rid = checked(body.get("condition"), 40)
            line = body.get("line")
            cfg = json.loads(row["config"])
            s = json.loads(row["summary"])
            if (
                type(line) is not int
                or not 1 <= line <= materials.MAX_RECORDS
                or not any(c["id"] == rid for c in s.get("conditions", []))
            ):
                raise ValueError("请选择本轮条件规则的待核源行")
            current = fetch("main", row, line)
            rule = next(r for r in cfg["plan"]["rules"] if r["id"] == rid)
            state = rule_conditions.condition(rule)(current["values"]) if current else ""
            held = bool(
                db.execute("SELECT 1 FROM condition_holds WHERE rule=? AND line=?", (rid, line)).fetchone()
            )
            if not current or (state not in (rule_conditions.UNKNOWN, rule_conditions.EXEMPT) and not held):
                raise ValueError("该行不在本轮触发值待核、历史异常未重验或例外清单中")
            previous = fetch("old", parent, None, current["identity"])
            describe(rule, current, previous)
            return result(rule, current, previous, condition=state, held=held)
        ident = body.get("hit")
        if type(ident) is not int or not 1 <= ident <= quality_core.MAX_FINDINGS:
            raise ValueError("请选择证据行")
        hit = db.execute("SELECT * FROM hits WHERE rowid=?", (ident,)).fetchone()
        if not hit:
            raise ValueError("本轮不存在该项证据")
        previous = fetch("old", parent, hit["prior"])
        current = fetch("main", row, hit["line"], previous and previous["identity"])
        rule = next(r for r in json.loads(row["config"])["plan"]["rules"] if r["id"] == hit["rule"])
        describe(rule, current, previous)
        return result(rule, current, previous)


def download(service, row, parent, body):
    if body.get("confirmed") is not True:
        raise ValueError("底稿含客户业务键和字段值，请确认导出授权")
    with service.db() as db:
        cases = quality_cases.linked(db, row)
    cfg = json.loads(row["config"])
    summary = json.loads(row["summary"])
    plan = cfg["plan"]
    sheets = [
        handover._sheet(
            "测试范围",
            ["项目", "值"],
            [
                ("计划", plan["name"]),
                ("口径备注", plan["scope"]),
                ("业务键", " + ".join(plan["keys"]) or "未配置"),
                ("轮次", row["revision"]),
                ("输入材料", cfg["name"]),
                ("输入工作表", cfg["source"].get("sheet") or "无"),
                *(
                    quality_direct.evidence(cfg, summary["singleReport"])
                    if "single" in cfg
                    else quality_wire.evidence(cfg)
                ),
                ("输入 SHA-256", cfg["sha"]),
                ("底稿 SHA-256", row["sha"]),
                ("上轮底稿 SHA-256", parent["sha"] if parent else ""),
                ("记录", summary["rows"]),
                ("异常记录", summary["bad"]),
                ("异常项", summary["issues"]),
                ("阻断项", summary["blockers"]),
                ("未覆盖规则", summary["unchecked"]),
                ("复测键覆盖", "完整" if summary["coverage"]["covered"] else "不足或初测"),
                *summary["changes"].items(),
            ],
            [26, 86],
        ),
        quality_plan.rule_sheet(quality_plan.rows(plan["rules"])),
        handover._sheet(
            "执行结果",
            ["规则编号", "执行条数", "跳过条数", "异常条数"],
            [[r[k] for k in ("id", "checked", "skipped", "failed")] for r in summary["counts"]],
            [20, 16, 16, 16],
        ),
        handover._sheet(
            "关联问题",
            ["问题编号", "规则", "状态", "分类", "责任人", "本轮", "上轮", "标题", "版本"],
            [
                [
                    r[k]
                    for k in (
                        "id",
                        "rule",
                        "status",
                        "category",
                        "owner",
                        "count",
                        "prior",
                        "title",
                        "version",
                    )
                ]
                for r in cases
            ],
            [38, 18, 12, 14, 16, 12, 12, 48, 12],
        ),
    ]
    if linked := cfg.get("mirror"):
        sheets[0]["rows"].extend(
            [
                ["首次对侧计划来源", linked["id"]],
                ["原核对批次", linked["run"]],
                ["来源侧", "本次" if linked["side"] == "left" else "基准"],
                ["来源测试底稿 SHA-256", linked["sha"]],
                ["来源原件 SHA-256", linked["fileSha"]],
                ["对侧计划校验摘要", linked["token"]],
            ]
        )
        sheets.append(
            handover._sheet(
                "对侧字段对应",
                ["来源列", "送测列", "使用位置或规则"],
                [[r["source"], r["target"], "、".join(r["roles"])] for r in linked["fields"]],
                [34, 34, 70],
            )
        )
    if conditions := summary.get("conditions"):
        sheets.append(
            handover._sheet(
                "条件覆盖",
                [
                    "规则",
                    "目标字段",
                    "条件",
                    "实际触发",
                    "未触发",
                    "符合例外",
                    "触发值待核",
                    "历史异常未重验",
                    "待核示例行",
                    "未重验示例行",
                    "例外示例行",
                ],
                [
                    [
                        s["id"],
                        s["field"],
                        s["condition"],
                        s["triggered"],
                        s["inactive"],
                        s.get("exempt", 0),
                        s["unknown"],
                        s["holds"],
                        "、".join(map(str, s["examples"])),
                        "、".join(str(x["line"]) for x in s["pending"]),
                        "、".join(map(str, s.get("exclusions", []))),
                    ]
                    for s in conditions
                ],
                [18, 24, 38, 14, 14, 14, 16, 20, 26, 26, 26],
            )
        )
    elif rule_conditions.legacy(plan, summary):
        sheets[0]["rows"].append(["条件规则提示", "旧版未区分是否触发，请按原口径复测"])
    bounds = summary.get("population")
    if bounds:
        sheets[0]["rows"].extend(
            [
                [k, str(v)]
                for k, v in [
                    *population.describe(plan["population"], bounds["day"]),
                    ("材料总行数", bounds["total"]),
                    ("参检行数", bounds["included"]),
                    ("范围外行数", bounds["outside"]),
                    ("未定行数", bounds["invalid"]),
                    ("范围核对 SHA-256", cfg["populationProof"]),
                ]
            ]
        )
        if bounds.get("roster"):
            sheets.append(
                quality_roster.sheet(handover._sheet, plan["population"]["roster"], bounds["roster"])
            )
        if bounds["groups"]:
            sheets.append(
                quality_roster.coverage_sheet(
                    handover._sheet,
                    "范围代码覆盖",
                    ["范围字段", "代码", "当前参检行数", "覆盖要求"],
                    [
                        [
                            g["field"],
                            item["code"],
                            item["rows"],
                            "须逐码覆盖" if g["requireAll"] else "允许缺码",
                        ]
                        for g in bounds["groups"]
                        for item in g["counts"]
                    ],
                    [24, 25, 20, 24],
                )
            )
        if bounds["outside"]:
            sheets.append(
                handover._sheet(
                    "范围外汇总",
                    ["排除原因组合", "行数"],
                    [[r["reason"], r["rows"]] for r in bounds["reasons"]],
                    [88, 22],
                )
            )
    if cfg.get("book"):
        rulebook = cfg["book"]
        sheets[0]["rows"].extend(
            [
                ["检查报告日", rulebook["day"]],
                ["引用发文", rulebook["reference"]],
                ["原文摘要", rulebook["sourceDigest"]],
                ["规则版本", f"{rulebook['title']} · R{rulebook['revision']} · {rulebook['id']}"],
                ["规则摘要", rulebook["digest"]],
                ["独立人工核验", "、".join(rulebook["manual"]) or "无"],
            ]
        )
        sheets.append(
            handover._sheet(
                "发文对应",
                ["规则编号", "段号", "条号", "原文行", "PDF 页", "条文", "业务依据"],
                [
                    [c[k] for k in ("id", "ref", "article", "line", "page", "text", "basis")]
                    for c in rulebook["clauses"]
                ],
                [20, 13, 15, 11, 10, 76, 62],
            )
        )
    handle = tempfile.SpooledTemporaryFile(max_size=8 * materials.MIB)
    try:
        with (
            evidence(service, row, parent) as db,
            zipfile.ZipFile(handle, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as archive,
        ):
            package = handover.Package(archive)
            if sweep := summary.get("sweep"):
                if reason := sweep.get("reason"):
                    sheets[0]["rows"].append(["组成核对未完成", reason])
                else:
                    from . import quality_sweep

                    sheets[0]["rows"].extend(
                        [
                            [
                                "组成核对",
                                "只比较在两轮均参检且唯一的业务键。逐笔变动不计入规则命中。留空时净变动仅代表可核实贡献。",
                            ],
                            ["对齐业务键", str(sweep["pairs"])],
                            ["核对组合字段项", str(sweep["checked"])],
                            ["有变化的字段项", str(sweep["changes"])],
                            ["待核项", str(sweep["counts"]["held"])],
                            ["两轮均无行异常的变动项", str(sweep["counts"]["quiet"])],
                        ]
                    )
                    quality_sweep.archive(db, package)
            package.data("测试底稿.xlsx", mapping_excel.write_workbook(sheets))
            if conditions:
                if any(c["holds"] for c in conditions):
                    package.csv(
                        "历史异常未重验.csv",
                        ["规则", "本轮输入源行", "原因"],
                        db.execute("SELECT rule,line,reason FROM condition_holds ORDER BY rule,line"),
                    )
                for key, status in (("unknown", rule_conditions.UNKNOWN), ("exempt", rule_conditions.EXEMPT)):
                    if any(c.get(key) for c in conditions):
                        package.csv(
                            status + ".csv",
                            ["规则", "本轮输入源行", "原因"],
                            rule_conditions.samples(db, plan, cfg["headers"], summary, key, status),
                        )
            if bounds and bounds["outside"]:
                labels = {v["mask"]: v["reason"] for v in bounds["reasons"]}
                package.csv(
                    "范围外行号.csv",
                    ["输入源行", "排除原因"],
                    (
                        [line, labels[mask]]
                        for line, mask in db.execute("SELECT line,mask FROM excluded ORDER BY line")
                    ),
                )
            package.json(
                "plan.json",
                dict(
                    run=row["id"],
                    parent=row["parent"],
                    actor=row["actor"],
                    revision=row["revision"],
                    config=cfg,
                    summary=summary,
                ),
            )
            fields = {r["id"]: r["field"] for r in plan["rules"]}
            head, where, args = query(parent, {})

            def lines():
                for r in db.execute(head + where + " ORDER BY h.rowid", args):
                    yield [
                        r["rule"],
                        fields[r["rule"]],
                        r["change"],
                        r["identity"],
                        r["line"],
                        r["prior"],
                        r["actual"],
                        r["reason"],
                    ]

            package.csv(
                "异常及复测明细.csv",
                [
                    "规则",
                    "检查字段",
                    "复测结果",
                    "业务键 JSON",
                    "本次异常源行",
                    "上轮对应行",
                    "触发值摘要",
                    "核验要求",
                ],
                lines(),
            )
            package.data(
                "说明.txt",
                (
                    "启用范围核对时请先检查测试范围、代码覆盖及范围外行号。未纳入部分没有接受本计划的质量检查。\n"
                    "项目内部底稿，含敏感标识，禁止直接对外转发。\n每行对应一个规则和一条记录。无本次异常行的记录显示上轮触发值与要求。"
                    "触发值摘要与要求最多 600 字，完整行请用源行号与 SHA-256 回查原始材料。CSV 以文本方式导入，危险前缀已保护。\n"
                    "条件规则只对实际触发的记录检查目标值。历史异常未重验包含往轮异常中本轮未触发、符合例外或触发值待核的同键记录，清单可能重叠。例外码仅反映源行取值，须核对业务依据。\n"
                    "同一条记录可能触发多条规则。未再检出、缺行、跳过和未对齐均不能单独证明问题已修复。\n"
                ).encode(),
            )
            package.json("manifest.json", dict(format="regpilot.quality.v1", files=list(package.manifest)))
        size = handle.tell()
        handle.seek(0)
        return handover.Download(handle, size, f"quality-{row['id'][:8]}-R{row['revision']}.zip")
    except Exception:
        handle.close()
        raise
