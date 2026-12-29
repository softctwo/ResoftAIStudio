"""Generate Markdown and DOCX from project task metadata, without private row data."""

import datetime as dt
from collections import Counter

# 其他模块继续从 report 读取既有名称，拆分后保持原导入路径。
from .report_blocks import (
    _ACCEPTANCE,
    _CASE_STEPS,
    _batch_block,
    _case_block,
    _case_snapshot,
    _diagnosis_block,
    _dictionary_block,
    _filter,
    _matrix_block,
    _next_steps,
    _product_block,
    _quality_block,
    _release_at,
    _release_block,
    _review,
    _stats,
    _trace_block,
    _with_release_state,
)
from .report_docx import (
    CJK_FONT,
    CST,
    STAGES,
    STATUS,
    TITLES,
    _date,
    _docx,
    _markdown,
    _md,
    _paragraph,
    _table_block,
    _text,
    _word_table,
    word_package,
)


def templates():
    today = dt.datetime.now(CST).date()
    monday = today - dt.timedelta(days=today.weekday())
    result = {}
    for name in TITLES:
        weekly = name == "weekly"
        result[name] = [
            {
                "key": "start",
                "label": "开始日期",
                "value": monday.isoformat() if weekly else "",
                "help": "YYYY-MM-DD，按北京时间筛选任务创建日期。"
                + ("" if weekly else "留空则包含项目早期任务。"),
            },
            {
                "key": "end",
                "label": "结束日期",
                "value": (monday + dt.timedelta(days=6) if weekly else today).isoformat(),
                "help": "YYYY-MM-DD，含结束日全天。",
            },
            {
                "key": "owner",
                "label": "编制人",
                "value": "",
                "help": "可选，填写负责人姓名或实施团队名称。",
            },
            {
                "key": "notes",
                "label": "下周计划" if weekly else "交接说明",
                "value": "",
                "help": "可选，按行补充计划及协作事项。"
                if weekly
                else "可选，填写交接对象、验收范围或待确认事项。",
            },
        ]
    return result


def run(kind, payload, context):
    if kind not in TITLES:
        raise ValueError("未知文档类型")
    fields = {f["key"]: f["value"] for f in templates()[kind]}
    for key in fields:
        value = payload.get(key, fields[key])
        if not isinstance(value, str):
            raise ValueError("日期、编制人及补充说明须为文本")
        fields[key] = value.strip()
    weekly = kind == "weekly"
    start = _date(fields["start"], "开始日期") if weekly or fields["start"] else dt.date.min
    end = _date(fields["end"], "结束日期")
    if start > end:
        raise ValueError("开始日期不能晚于结束日期")
    owner = _text(fields["owner"]) or "待填写"
    if len(owner) > 80 or len(fields["notes"]) > 4000:
        raise ValueError("编制人最多 80 字，补充说明最多 4000 字")
    project = _text(context["project"])
    changes = context.get("releaseEvents", [])
    release_events = _release_at(changes, start, end)
    tasks = _filter(_with_release_state(context["tasks"], changes, end), start, end)
    counts = Counter(t["status"] for t in tasks)
    reviews = [(t, followup) for t in tasks if (followup := _review(t))]
    period = f"{fields['start'] or '项目开始'} 至 {end}"
    cutoff = min(end, dt.datetime.now(CST).date())
    cases = _case_snapshot(context.get("cases", []), start, end, cutoff)
    stats = _stats(tasks, reviews, cases, counts)
    total_issues = stats["alerts"]
    actions = _next_steps(reviews, cases[:100])
    sections = []
    summary = (
        f"共纳入 {len(tasks)} 项任务，已完成 {counts['done']} 项，执行中 {counts['running']} 项，"
        f"待处理 {counts['waiting']} 项，失败 {counts['failed']} 项。"
    )
    metrics = [("纳入任务", len(tasks)), ("已完成", counts["done"]), ("需跟进", len(reviews))]
    blocks = [
        ("title", TITLES[kind]),
        ("p", project),
        ("meta", f"统计区间　{period}　　 编制人　{owner}"),
        ("section", "一、本周进展" if weekly else "一、实施范围与进展"),
        ("p", summary),
        (
            "meta",
            "按北京时间和任务创建日期统计，不含文档生成任务。任务完成仅代表执行结束，验收结论由项目人员确认。",
        ),
    ]
    if context.get("project_id") == "huadong":
        blocks.append(("meta", "演示项目含合成样例，交付前请核对入选记录的数据来源。"))
    if tasks:
        blocks.append(
            (
                "p",
                f"任务完成率 {stats['completionRate']:.1f}%，有复核记录 {stats['reviewed']} 项。"
                f"已生成主成果 {stats['artifacts']} 份，附带造数明细 {stats['samples']} 份。",
            )
        )
        phases = [
            [
                g["label"],
                g["total"],
                g["done"],
                g["running"],
                g["waiting"],
                g["failed"],
                g["alerts"],
                g["followUp"],
            ]
            for g in stats["stages"]
        ]
        _table_block(
            blocks,
            sections,
            "阶段进展",
            ["工作阶段", "总数", "完成", "执行中", "待处理", "失败", "提示", "需跟进"],
            phases,
            [2750, 900, 900, 1050, 1050, 900, 1000, 1150],
        )
        if weekly:
            span = (end - start).days + 1
            if start.toordinal() > span:
                prior_start = start - dt.timedelta(days=span)
                prior_end = start - dt.timedelta(days=1)
                previous = _filter(
                    _with_release_state(context["tasks"], changes, prior_end), prior_start, prior_end
                )
                if previous:
                    prior_done = sum(t["status"] == "done" for t in previous)
                    blocks.append(
                        (
                            "meta",
                            f"上一等长区间（{prior_start} 至 {prior_end}）创建 {len(previous)} 项，"
                            f"当前完成 {prior_done} 项。本期新建任务数变化 {len(tasks) - len(previous):+d} 项。"
                            "两期均按生成报告时的任务状态汇总。",
                        )
                    )
    else:
        blocks.append(("p", "本期未找到实施任务记录，请核对项目和统计区间。"))
    blocks.append(("section", "二、执行记录与成果" if weekly else "二、交付物与执行记录"))
    columns = ["创建时间", "实施任务", "智能体", "状态", "问题数", "输出文件"]
    rows, ledger = [], []
    for t in tasks:
        status = STATUS[t["status"]]
        if t["reviewed"] and t["status"] == "done":
            status = "已复核"
        elif t["status"] == "waiting":
            status = "待确认" if t["kind"] in ("ssh", "package") else "待复核"
        filename = t["filename"] or "—"
        rows.append(
            [
                t["created"].strftime("%Y-%m-%d %H:%M"),
                t["title"],
                t["agent"],
                status,
                str(t["issues"]),
                filename,
            ]
        )
        evidence = t["summary"] or "暂无执行摘要"
        if t["filename"]:
            evidence += "　文件 " + t["filename"]
        if t["generated"]:
            evidence += "　附造数明细"
        ledger.append(
            [
                str(t["created"].date()),
                f"{t['title']} · {t['agent']} · {t['id']}",
                f"{status} / {t['issues']}",
                evidence,
            ]
        )
    if ledger:
        blocks.append(
            (
                "table",
                (
                    ["日期", "任务、智能体与编号", "状态 / 提示", "摘要及文件"],
                    ledger,
                    [1650, 2900, 1400, 3750],
                ),
            )
        )
    elif not context.get("batches") and not context.get("quality"):
        blocks.append(("p", "暂无可列示的成果文件。"))
    _release_block(release_events, blocks, sections, stats)
    _quality_block(
        [r for r in context.get("quality", []) if r.get("kind") != "cross"],
        start,
        end,
        blocks,
        sections,
        stats,
    )
    _matrix_block(
        [r for r in context.get("quality", []) if r.get("kind") == "cross"],
        start,
        end,
        blocks,
        sections,
        stats,
    )
    _batch_block(context.get("batches", []), start, end, blocks, sections, stats)
    _dictionary_block(context.get("dictionaries", []), start, end, blocks, sections, stats)
    _trace_block(context.get("requirements", []), start, end, blocks, sections, stats)
    from . import progress_report

    progress_report.append(context.get("activity", {}), start, end, blocks, sections, stats)
    blocks.extend(
        [
            ("section", "三、风险与跟进建议"),
            (
                "p",
                f"需跟进 {len(reviews)} 项任务。累计记录 {total_issues} 条问题提示，含已复核记录，跨任务未去重。修复状态需另行确认。",
            ),
        ]
    )
    _case_block(cases, stats, cutoff, blocks, sections)
    _diagnosis_block(context.get("diagnoses", []), start, end, blocks, sections, stats)
    _product_block(context.get("products", []), start, end, blocks, sections, stats)
    if not cases and "cases" in context:
        blocks.append(("meta", "本期未检索到关联台账事项。任务提示仍需分别复核。"))
    if reviews:
        _table_block(
            blocks,
            sections,
            "任务跟进",
            ["任务与编号", "状态", "提示", "建议动作"],
            [
                [f"{t['title']} · {t['id']}", STATUS[t["status"]], t["issues"], action]
                for t, action in reviews
            ],
            [3700, 1150, 750, 4100],
        )
    blocks.append(("section", "四、下周计划" if weekly else "四、交接与验收"))
    notes = [_text(line) for line in fields["notes"].splitlines() if _text(line)]
    if any(not c["closed"] for c in cases):
        _table_block(
            blocks,
            sections,
            "未结事项安排",
            ["责任人", "事项", "截止日期", "建议下一步"],
            [
                [a["owner"], a["title"], a["due"] or "待排期", a["action"]]
                for a in actions
                if a["kind"] == "case"
            ],
            [1350, 3100, 1450, 3800],
        )
    if weekly and reviews:
        failed = stats["failed"]
        waiting = stats["waiting"]
        if failed:
            blocks.append(("item", f"优先排查 {failed} 项未完成或失败任务，核实现场状态并记录处理依据。"))
        if waiting:
            blocks.append(("item", f"安排 {waiting} 项待处理任务的复核或确认，逐项记录结论。"))
        for label, count in Counter(action for _, action in reviews).most_common(3):
            blocks.append(("item", f"{label}（涉及 {count} 项任务）。"))
    if notes:
        blocks.append(("meta", "编制人补充"))
        blocks.extend(("item", line) for line in notes)
    elif weekly and not actions:
        blocks.append(("p", "请项目负责人补充下周任务、责任人和计划完成日期。"))
    if not weekly:
        evidence = {stage["label"]: stage for stage in stats["stages"]}
        scope = []
        for stage, check in _ACCEPTANCE.items():
            group = evidence.get(stage)
            if not group:
                state = "本期无记录，请确认范围"
            else:
                state = f"{group['outputs']} 份成果，{group['followUp']} 项需跟进"
            scope.append([stage, state, check, "待签认"])
        _table_block(
            blocks,
            sections,
            "验收清单",
            ["交接范围", "记录情况", "核对依据", "验收意见"],
            scope,
            [2150, 2360, 3970, 1220],
        )
        blocks.append(("p", "交接人 __________　接收人 __________　验收意见 __________　日期 __________"))
    return {
        "summary": f"{TITLES[kind]}已生成。{summary}"
        + (f"台账未关闭 {stats['openCases']} 项，逾期 {stats['overdue']} 项。" if cases else ""),
        "metrics": [{"label": label, "value": str(value)} for label, value in metrics],
        "columns": columns,
        "rows": rows,
        "content": _markdown(blocks),
        "filename": f"{kind}-{end.isoformat()}.md",
        "docxBase64": _docx(blocks, f"{project}　·　{TITLES[kind]}"),
        "sections": sections,
        "reportStats": stats,
        "followUps": actions,
        "steps": [
            f"筛选 {period} 的项目记录",
            f"汇总 {len(tasks)} 项实施任务，追溯 {len(cases)} 项台账记录",
            "生成 Markdown 和 Word 文档",
        ],
        "issues": 0,
    }
