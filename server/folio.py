"""Compile deterministic internal workbooks and a separate narrow customer projection at review time."""

from __future__ import annotations
from collections import Counter
from . import dossier_sources as sources, folio_evidence as facts, folio_plan as plan, knowledge, handover
from .etl_runtime import dump


def coverage(rows):
    counts = Counter(x["kind"] for x in rows)
    return [[label, str(counts[key])] for key, label in sources.TYPES.items() if counts[key]]


def overview(info, v, rows, client):
    code = v["code"]
    advice = plan.SPECS[code][3]
    counts = info["counts"]
    amount = len(rows)
    categories = coverage(rows)
    summary = f"本册涉及 {len(categories)} 类、{amount} 份成果，覆盖范围以本次交接清单为准。"
    total = (
        f"项目问题累计 {counts['total']} 项，未关闭 {counts['open']} 项，其中高优先级 {counts['high']} 项。"
    )
    if code == "issue":
        summary = f"本册采用项目问题台账的预检快照。{total}"
    elif code == "summary":
        summary += total
    sections = [dict(heading="范围与结论依据", note=summary)]
    if client:
        sections.append(facts.table("交接范围", ["工作项", "份数"], categories, [68, 32]))
        if any(x["warnings"] for x in rows) or counts["open"]:
            sections.append(
                dict(heading="遗留与风险", note=info["outward"] or "请核实本次交接的遗留与说明。")
            )
        elif info["outward"]:
            sections.append(dict(heading="交接说明", note=info["outward"]))
    else:
        blockers = sum(1 for x in rows if x["blocks"])
        warnings = sum(1 for x in rows if not x["blocks"] and x["warnings"])
        notices = f"按成果计，{blockers} 份需处理，{warnings} 份需补充说明，{amount - blockers - warnings} 份满足当前清单检查。"
        sections[0]["note"] += notices
    sections.append(dict(heading="复核要点", note=advice))
    return sections


def details(db, info, opened, code, rows, items=None):
    if code == "issue":
        counts = Counter((r["category"], r["priority"]) for r in opened)
        categories = sorted(set(r["category"] for r in opened))
        if categories:
            yield facts.table(
                "未结问题分布",
                ["问题类型", "高", "中", "低", "小计"],
                (
                    [
                        label,
                        *(counts[(label, k)] for k in ("高", "中", "低")),
                        sum(n for (c, _), n in counts.items() if c == label),
                    ]
                    for label in categories
                ),
                [36, 15, 15, 15, 19],
            )
            yield facts.table(
                "整改安排",
                ["工单", "待解决问题", "责任人", "计划日期", "进度"],
                ([r["id"][:8], r["title"], r["owner"], r["due"] or "待安排", r["status"]] for r in opened),
                [15, 39, 13, 17, 16],
                note="按优先级与到期日排列。完整编号与全部记录见交接范围工作簿。",
            )
        else:
            yield dict(
                heading="待办清单", note="编制时项目台账无未关闭事项。仍需按交接范围核对测试覆盖和例外情况。"
            )
        return
    if code == "summary":
        yield facts.table("交付范围", ["工作项", "份数"], coverage(rows), [70, 30])
    indices = {x["key"]: i + 1 for i, x in enumerate(info["items"] if items is None else items)}

    def entries():
        for i in rows:
            yield [
                f"E{indices[i['key']]:03}",
                i["title"],
                i["revision"],
                i["summary"],
                "需处理" if i["blocks"] else "需说明" if i["warnings"] else "可归档",
            ]

    yield facts.table(
        "本册依据",
        ["索引", "成果名称", "版本", "结果摘要", "核对"],
        entries(),
        [10, 24, 13, 40, 13],
        limit=200,
        note="E 编号对应交接范围工作簿的成果索引顺序。详见项目原始记录和摘要指纹。",
    )
    yield from facts.details(db, info["project"], code, rows)
    if code == "release":
        records = []
        for item in rows:
            r = db.execute(
                "SELECT target,mode,version,actor,reviewer,approved,updated FROM release_jobs WHERE id=? AND project=?",
                (item["id"], info["project"]),
            ).fetchone()
            records.append(
                [
                    r["target"],
                    {"ssh": "远程", "package": "工程包", "local": "本地沙箱"}.get(r["mode"], "演练"),
                    r["actor"],
                    r["reviewer"],
                    handover._when(r["updated"]),
                ]
            )
        yield facts.table(
            "发布记录",
            ["发布目标", "方式", "经办", "复核", "最后操作"],
            records,
            [34, 12, 14, 14, 26],
            note="请在受控环境核对健康回执、运行日志和回退版本。部署演练不作为远程上线证明。",
        )
    risks = [
        [f"E{indices[x['key']]:03}", label, note]
        for x in rows
        for label, key in [("需处理", "blocks"), ("需说明", "warnings")]
        for note in x[key]
    ]
    if risks:
        yield facts.table("遗留事项与例外", ["索引", "级别", "核实事项"], risks, [12, 16, 72])


def compile_set(db, info, opened, raw, source=None):
    cfg = plan.profile(raw)
    source = info["items"] if source is None else source
    plan.check_scope(db, info, cfg, source)
    name = db.execute("SELECT name FROM projects WHERE id=?", (info["project"],)).fetchone()[0]
    result = dict(config=cfg, internal=[], client=[])
    # No page headers, identifiers, excerpts or action text are inherited from internal documents.
    for v in cfg["volumes"]:
        code = v["code"]
        no, title, *_ = plan.SPECS[code]
        internal_rows = plan.related(source, code)
        client_rows = [x for x in plan.related(info["items"], code) if not x.get("drill")]
        for client in [False, True] if v["share"] else [False]:
            rows = client_rows if client else internal_rows
            if client and not rows:
                continue
            check, tests = facts.rule_coverage(db, info["project"], rows) if code == "quality" else ("", None)
            sections = overview(info, v, rows, client)
            if check:
                sections.insert(1, dict(heading="执行依据与覆盖边界", note=check))
            if not client:
                sections.extend(details(db, info, opened, code, rows, source))
                if tests:
                    sections.append(tests)
                if code == "test":
                    trends = facts.changes(db, info["project"], rows)
                    if trends:
                        sections.append(trends)
                if info["note"]:
                    sections.append(dict(heading="移交安排", note=info["note"]))
            prose = plan.text(v["outward" if client else "note"], info, len(rows), cfg["day"])
            if prose:
                sections.append(dict(heading="补充说明", note=prose))
            header = cfg["alias"] or "交付成果" if client else cfg["publisher"] or name
            label = title if client else v["title"]
            scope = "客户摘要" if client else "项目内部"
            if info["sample"]:
                scope = "合成演练 · " + scope
            sub = [scope, info["stage"], cfg["day"]]
            if not client:
                sub.extend([cfg["edition"], info["title"]])
            volume = dict(
                code=code,
                no=no,
                title=label,
                header=header,
                subtitle="　·　".join(sub),
                style=cfg["style"],
                sections=sections,
            )
            if client:
                knowledge.screen(db, "\n".join([header, prose, info["outward"]]))
            result["client" if client else "internal"].append(volume)
    if len(dump(result).encode()) > 5 * 1024 * 1024:
        raise ValueError("文档正文超过 5 MiB，请缩小成果范围后按阶段分册")
    return result
