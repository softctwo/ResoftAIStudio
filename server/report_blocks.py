"""按工作台汇总周报与交付文档中的进度块。

作者：张彦龙
"""

import datetime as dt
from collections import Counter

from .report_docx import CST, STATUS, STAGES, TITLES, _date, _table_block, _text


def _release_at(events, start, end):
    latest = {}
    for row in events:
        day = dt.datetime.fromtimestamp(row["created"], CST).date()
        if start <= day <= end:
            latest[row["id"]] = row
    return latest


def _release_block(latest, blocks, sections, stats):
    if not latest:
        return
    modes = {"ssh": "远程", "drill": "离线演练", "local": "本地沙箱", "package": "取数工程包"}
    rows = []
    signed = 0
    for r in sorted(latest.values(), key=lambda e: e["seq"], reverse=True):
        if r["state"] == "released" and r["mode"] == "ssh":
            signed += 1
        rows.append(
            [
                r["id"][:8].upper(),
                modes[r["mode"]],
                r["version"],
                dt.datetime.fromtimestamp(r["created"], CST).strftime("%m-%d %H:%M"),
                r["label"],
            ]
        )
    stats.update(releaseChanges=len(rows), releaseHealthy=signed)
    blocks.append(
        (
            "p",
            f"发布与演练共 {len(rows)} 项，期内收到远程健康回执 {signed} 项。列示本期最后操作，离线预检、回退和演练不计入远程发布成功。",
        )
    )
    _table_block(
        blocks,
        sections,
        "发布与演练",
        ["记录编号", "类型", "版本", "时间", "最后状态"],
        rows,
        [1500, 1550, 1870, 1800, 2980],
    )


def _with_release_state(tasks, events, end):
    latest = _release_at(events, dt.date.min, end)
    for task in tasks:
        item = latest.get(task["id"])
        if not item or item["mode"] not in ("ssh", "package"):
            yield task
            continue
        status = {
            "checking": "running",
            "deploying": "running",
            "waiting": "waiting",
            "released": "done",
        }.get(item["state"], "failed")
        # Never replace a historic preflight with a later publication or disclose host data.
        if item["mode"] == "package":
            label = "工程包预检通过，尚未切换。" if status == "waiting" else "工程包变更 · " + item["label"]
        else:
            label = "SSH 本地预检通过，尚未连接。" if status == "waiting" else "远程变更 · " + item["label"]
        yield task | dict(status=status, summary=label, filename="", issues=int(status == "failed"))


def _filter(tasks, start, end):
    selected = []
    for task in tasks:
        if task["kind"] in TITLES:
            continue
        created = dt.datetime.fromtimestamp(task["created"], CST)
        if not start <= created.date() <= end:
            continue
        if task["status"] not in STATUS:
            raise ValueError("项目中包含无法识别的任务状态，请核对任务记录")
        selected.append(
            {
                "id": _text(task["id"]),
                "created": created,
                "kind": task["kind"],
                "title": _text(task["title"]),
                "agent": _text(task["agent"]),
                "status": task["status"],
                "reviewed": bool(task.get("reviewed")) and task["kind"] != "ssh",
                "issues": int(task.get("issues") or 0),
                "summary": _text(task.get("summary")),
                "filename": _text(task.get("filename")),
                "generated": bool(task.get("generated")),
            }
        )
    return sorted(selected, key=lambda t: (t["created"], t["id"]), reverse=True)


def _review(task):
    if task["status"] == "failed" and task["kind"] == "ssh":
        return "先核实远端版本和健康回执，确认恢复状态后再安排变更"
    if task["status"] == "failed":
        return "核对失败日志及输入，修复后重新执行"
    if task["status"] == "running":
        return "跟进执行结果并归档"
    if task["kind"] == "ssh" and "预检通过" in task["summary"]:
        return "仅完成本地预检，实际发布需操作人确认"
    if task["kind"] == "package" and "预检通过" in task["summary"]:
        return "仅完成工程包预检，确认后才会切换活动版本"
    if task["status"] == "done" and task["reviewed"]:
        return ""
    if task["issues"]:
        return {
            "policy": "对照原文复核影响范围",
            "metadata": "补全数据字典及映射依据",
            "etl": "复核转换逻辑并重新造数验证",
            "compare": "核实历史基期、币种及汇总维度",
            "detail": "按主键追溯明细差异",
            "cause": "验证归因假设，修正源数据或转换逻辑",
            "compliance": "提交业务负责人复核命中规则",
            "cross": "对齐两套制度的报告日和汇总范围",
            "deploy": "核实本地版本与应用文件",
            "ssh": "核实目标授权及制品状态，暂缓远程变更",
            "package": "核实工程包版本、摘要和回退记录",
        }.get(task["kind"], "复核命中规则并记录复测结果")
    return "确认待办条件与负责人" if task["status"] == "waiting" else ""


_CASE_STEPS = {
    "待处理": "核实范围并确定修复方案",
    "修复中": "提交修复版本、变更说明和自测记录",
    "待复测": "使用相同报告期和样本复测，登记复测结论",
    "已关闭": "归档复测结论",
}
_ACCEPTANCE = {
    "发文与业务分析": "核对原文条号、适用时间、字典定义与受影响字段",
    "ETL 与造数": "核对映射版本、SQL 和造数记录，复跑关键转换",
    "测试与数据比对": "复核报告期、主键、汇总口径和差异复测记录",
    "归因与合规校验": "确认命中规则、处理意见和跨制度勾稽依据",
    "部署验证": "核对环境、版本、发布回执和回退验证记录",
}


def _case_snapshot(items, start, end, cutoff):
    """Include in-period cases and unresolved earlier work; no source evidence rows."""
    selected = []
    for case in items:
        created = dt.datetime.fromtimestamp(case["created"], CST).date()
        if created > end:
            continue
        # New issues carry versioned events. Reconstruct the last state on the
        # requested date instead of treating later closures as already resolved.
        history = case.get("history") or []
        latest = case
        changed = created
        if history:
            events = [e for e in history if dt.datetime.fromtimestamp(e["time"], CST).date() <= end]
            if not events:
                continue
            latest = max(enumerate(events), key=lambda x: (x[1]["time"], x[0]))[1]
            changed = dt.datetime.fromtimestamp(latest["time"], CST).date()
        status = latest["status"]
        if status not in _CASE_STEPS:
            raise ValueError("问题台账含未识别的状态")
        closed = status == "已关闭"
        if closed and changed < start:
            continue
        due = _text(latest.get("due"))
        overdue = not closed and bool(due) and _date(due, "问题截止日期") < cutoff
        selected.append(
            dict(
                id=_text(case.get("id")),
                task=_text(case.get("task")),
                title=_text(latest.get("title")),
                category=_text(latest.get("category")) or "未分类",
                owner=_text(latest.get("owner")) or "待分派",
                priority=_text(latest.get("priority")) or "未分级",
                status=status,
                due=due,
                overdue=overdue,
                carried=created < start,
                closed=closed,
                retest=_text(latest.get("retest")),
                note=_text(latest.get("note")),
                action=_CASE_STEPS[status],
            )
        )
    return sorted(
        selected,
        key=lambda c: (
            c["closed"],
            not c["overdue"],
            {"高": 0, "中": 1, "低": 2}.get(c["priority"], 3),
            c["due"] or "9999",
            c["title"],
        ),
    )


def _phase_stats(tasks):
    phases = []
    for label, kinds in STAGES.items():
        group = [t for t in tasks if t["kind"] in kinds]
        if not group:
            continue
        counts = Counter(t["status"] for t in group)
        phases.append(
            dict(
                label=label,
                total=len(group),
                done=counts["done"],
                waiting=counts["waiting"],
                running=counts["running"],
                failed=counts["failed"],
                alerts=sum(t["issues"] for t in group),
                followUp=sum(bool(_review(t)) for t in group),
                outputs=sum(bool(t["filename"]) for t in group),
            )
        )
    return phases


def _stats(tasks, reviews, cases, counts):
    open_cases = [case for case in cases if not case["closed"]]
    return dict(
        total=len(tasks),
        done=counts["done"],
        running=counts["running"],
        failed=counts["failed"],
        waiting=counts["waiting"],
        followUp=len(reviews),
        alerts=sum(t["issues"] for t in tasks),
        reviewed=sum(t["reviewed"] and t["status"] == "done" for t in tasks),
        completionRate=round(100 * counts["done"] / len(tasks), 1) if tasks else None,
        artifacts=sum(bool(t["filename"]) for t in tasks),
        samples=sum(t["generated"] for t in tasks),
        openCases=len(open_cases),
        highPriority=sum(c["priority"] == "高" for c in open_cases),
        overdue=sum(c["overdue"] for c in open_cases),
        closedCases=len(cases) - len(open_cases),
        pendingRetest=sum(c["status"] == "待复测" for c in open_cases),
        carried=sum(c["carried"] for c in open_cases),
        unscheduled=sum(not c["due"] for c in open_cases),
        stages=_phase_stats(tasks),
    )


def _case_block(cases, stats, cutoff, blocks, sections):
    if not cases:
        return
    blocks.append(
        (
            "p",
            f"问题台账有 {stats['openCases']} 项未关闭，其中高优先级 {stats['highPriority']} 项、"
            f"待复测 {stats['pendingRetest']} 项、以前期间转入 {stats['carried']} 项。"
            f"截至 {cutoff} 逾期 {stats['overdue']} 项，未定期限 {stats['unscheduled']} 项。"
            f"本次列示的已关闭问题共 {stats['closedCases']} 项。",
        )
    )
    blocks.append(
        (
            "meta",
            "按问题编号独立列示，不与任务提示数相加。保留期前未结事项，按截止时可用的台账记录还原进展。",
        )
    )
    rows = []
    breakdown = Counter(c["category"] for c in cases)
    blocks.append(("p", "分类统计　" + "　".join(f"{k} {v} 项" for k, v in breakdown.items())))
    if len(cases) > 100:
        blocks.append(("meta", "以下明细与复测安排按优先顺序各列示前 100 项，完整记录见项目问题台账。"))
    for item in cases[:100]:
        title = item["title"]
        if item["task"]:
            title += f" · 任务 {item['task']}"
        if item["retest"]:
            title += f" · 复测 {item['retest']}"
        deadline = item["due"] or "待排期"
        if item["overdue"]:
            deadline += " · 已逾期"
        note = item["note"] or "暂无说明"
        if len(note) > 160:
            note = note[:160] + "…（详见问题台账）"
        rows.append([title, f"{item['priority']} · {item['status']}", item["owner"], deadline, note])
    _table_block(
        blocks,
        sections,
        "问题台账",
        ["问题与关联任务", "优先级与状态", "责任人", "截止日期", "进展或结论"],
        rows,
        [2500, 1500, 1050, 1500, 3150],
    )


def _next_steps(reviews, cases):
    actions = []
    for c in cases:
        if c["closed"]:
            continue
        actions.append(
            dict(
                kind="case",
                id=c["id"],
                title=c["title"],
                owner=c["owner"],
                due=c["due"],
                priority=c["priority"],
                status=c["status"],
                action=c["action"],
                task=c["task"],
            )
        )
    for t, advice in reviews:
        actions.append(
            dict(
                kind="task",
                id=t["id"],
                title=t["title"],
                owner="",
                due="",
                priority="",
                status=STATUS[t["status"]],
                action=advice,
                task=t["id"],
            )
        )
    return actions


def _trace_block(records, start, end, blocks, sections, stats):
    now = dt.datetime.now(CST).date()
    cutoff = min(end, now)
    latest = {}
    changed = set()
    for r in records:
        day = dt.datetime.fromtimestamp(r["created"], CST).date()
        if day > cutoff:
            continue
        latest[r["id"]] = r
        if day >= start:
            changed.add(r["id"])
    if not latest:
        return
    counts = {}
    for key, r in latest.items():
        c = counts.setdefault(r["source"], Counter())
        status = "待重验" if cutoff == now and r["stale"] else r["state"]
        c["total"] += 1
        c["changed"] += key in changed
        c[status] += 1
        c["late"] += bool(r["due"] and r["due"] < cutoff.isoformat() and status not in ("已验收", "不适用"))
    stats["requirements"] = len(latest)
    stats["acceptedRequirements"] = sum(c["已验收"] for c in counts.values())
    blocks.append(
        (
            "p",
            f"监管要求追踪截至 {cutoff}，已识别 {len(latest)} 个发文片段，本期新增或更新 {len(changed)} 个。"
            "不适用单独列示。历史区间按当时的评审记录统计，当前区间另核查引用是否有效。",
        )
    )
    _table_block(
        blocks,
        sections,
        "监管要求追踪",
        ["发文", "总数", "本期变动", "待研判", "实施中", "待验收", "通过", "不适用", "待重验", "逾期"],
        [
            [
                f"V{v}",
                c["total"],
                c["changed"],
                c["待研判"],
                c["实施中"] + c["已退回"],
                c["待验收"],
                c["已验收"],
                c["不适用"],
                c["待重验"],
                c["late"],
            ]
            for v, c in sorted(counts.items(), reverse=True)
        ],
        [900, 800, 1250, 1050, 1050, 1050, 800, 1050, 1050, 820],
    )


def _dictionary_block(records, start, end, blocks, sections, stats):
    scope = [
        item for item in records if start <= dt.datetime.fromtimestamp(item["created"], CST).date() <= end
    ]
    if not scope:
        return
    stats["dictionaryVersions"] = len(scope)
    stats["dictionaryRisks"] = sum(r["high"] for r in scope)
    blocks.append(
        (
            "p",
            f"本期归档客户字典 {len(scope)} 版，记录高风险变化 {stats['dictionaryRisks']} 项。按每次归档与前一版的差异计数，初版全部计为新增，风险提示需由项目组核实。",
        )
    )
    rows = [
        [
            dt.datetime.fromtimestamp(r["created"], CST).strftime("%m-%d"),
            r["system"],
            f"V{r['version']}",
            r["tables"],
            r["fields"],
            r["added"],
            r["modified"],
            r["removed"],
            r["high"],
        ]
        for r in scope
    ]
    _table_block(
        blocks,
        sections,
        "客户字典归档与变更",
        ["归档", "来源系统", "版本", "表", "字段", "新增", "变更", "移除", "高风险"],
        rows,
        [960, 2200, 850, 820, 1120, 920, 920, 920, 1000],
    )


def _diagnosis_block(records, start, end, blocks, sections, stats):
    def day(value):
        return dt.datetime.fromtimestamp(value, CST).date()

    last = {}
    for r in records:
        if day(r["created"]) <= end:
            last[r["record"]] = r
    rows = []
    for r in sorted(last.values(), key=lambda x: x["created"], reverse=True):
        stale = r["changed"] and day(r["changed"]) <= end
        if not stale and r["stage"] == "已复核" and day(r["created"]) < start:
            continue
        rows.append(
            [
                r["record"][:8].upper(),
                r["version"],
                r["theme"],
                r["layer"],
                r["total"],
                "待更新" if stale else r["stage"],
            ]
        )
    if not rows:
        return
    stats.update(diagnoses=len(rows), diagnosesReviewed=sum(r[-1] == "已复核" for r in rows))
    blocks.append(
        (
            "p",
            "复盘只汇总排查方向和处置进度。来源问题变化后需重新复核，同一问题可参与不同复盘，关联数不可相加。",
        )
    )
    _table_block(
        blocks,
        sections,
        "问题归因与防复发",
        ["编号", "版本", "信号", "根因环节", "关联问题", "复盘状态"],
        rows,
        [1600, 850, 2250, 2150, 1450, 1500],
    )


def _matrix_block(records, start, end, blocks, sections, stats):
    latest = {}
    runs = 0
    for r in sorted(records, key=lambda x: x["revision"], reverse=True):
        if start <= dt.datetime.fromtimestamp(r["completed"], CST).date() <= end:
            latest.setdefault(r["family"], r)
            runs += 1
    if not latest:
        return
    stats.update(crossPlans=len(latest), crossRuns=runs)
    rows = [
        [
            ("合成演练 · " if r["demo"] else "") + _text(r["title"]) + " · R" + str(r["revision"]),
            r["rules"],
            r["records"],
            r["groupsCount"],
            r["checks"],
            r["hits"],
            r["blockers"],
            "初检" if not r["priorRows"] else "完整" if r["covered"] else "缺组",
        ]
        for r in latest.values()
    ]
    blocks.append(
        (
            "p",
            f"本期完成 {runs} 轮跨表勾稽。每个计划展示本期最后一次完成的检查。覆盖仅针对分组，逐笔情况请回查明细。",
        )
    )
    _table_block(
        blocks,
        sections,
        "跨制度勾稽",
        ["计划与轮次", "规则", "明细", "维度组", "核对", "异常", "阻断", "复测覆盖"],
        rows,
        [2600, 750, 1150, 1050, 1200, 1050, 900, 1200],
    )


def _quality_block(records, start, end, blocks, sections, stats):
    latest = {}
    runs = 0
    for r in sorted(records, key=lambda item: item["revision"], reverse=True):
        if start <= dt.datetime.fromtimestamp(r["completed"], CST).date() <= end:
            latest.setdefault(r["family"], r)
            runs += 1
    if not latest:
        return
    stats.update(qualityPlans=len(latest), qualityRuns=runs)
    scoped = [r for r in latest.values() if r.get("perimeter")]
    if scoped:
        production = [r for r in scoped if not r["demo"]]
        stats["population"] = dict(
            plans=len(production),
            sample=len(scoped) - len(production),
            total=sum(r["fileRows"] for r in production),
            included=sum(r["records"] for r in production),
            outside=sum(r["excluded"] for r in production),
        )
    blocks.append(
        (
            "p",
            f"单表测试与复测共执行 {runs} 轮。每个计划仅列本期最后一次完成的结果，异常项按命中的规则和记录计数。",
        )
    )
    rows = []
    for r in sorted(latest.values(), key=lambda item: item["completed"], reverse=True):
        coverage = (
            "未完整覆盖"
            if r["unchecked"]
            else "初测"
            if not r["priorRows"]
            else "覆盖完整"
            if r["covered"]
            else "覆盖不足"
        )
        rows.append(
            [
                ("合成演练 · " if r["demo"] and not r["title"].startswith("合成演练 · ") else "")
                + _text(r["title"])
                + f" · R{r['revision']} · {r['family'][:8].upper()}",
                r["rules"],
                r["records"],
                r["affected"],
                r["hits"],
                r["blockers"],
                coverage,
            ]
        )
    _table_block(
        blocks,
        sections,
        "单表测试与复测",
        ["计划与轮次", "规则", "记录", "异常行", "异常项", "阻断项", "覆盖"],
        rows,
        [3050, 700, 1180, 1100, 1100, 1100, 1470],
    )
    if scoped:
        blocks.append(
            (
                "p",
                "下表按本期各计划最后一轮列出送测范围。范围外记录没有执行质量规则，同一材料用于多个计划时按计划分别计数。",
            )
        )
        _table_block(
            blocks,
            sections,
            "送测范围核对",
            ["计划与轮次", "核对方式", "逐行报告日", "原材料", "参检", "范围外"],
            [
                [
                    ("合成演练 · " if r["demo"] else "")
                    + _text(r["title"])
                    + f" · R{r['revision']} · {r['family'][:8].upper()}",
                    "整份核对" if r["perimeter"] == "strict" else "按范围取数",
                    r["checkedDay"] or "未核对",
                    r["fileRows"],
                    r["records"],
                    r["excluded"],
                ]
                for r in scoped
            ],
            [2960, 1300, 1520, 1360, 1280, 1280],
        )


def _batch_block(records, start, end, blocks, sections, stats):
    def day(timestamp):
        return dt.datetime.fromtimestamp(timestamp, CST).date()

    latest = {}
    versions = 0
    for b in sorted(records, key=lambda r: r["revision"], reverse=True):
        tested = start <= day(b["completed"]) <= end
        signed = b["signed"] and start <= day(b["signed"]) <= end
        if tested:
            versions += 1
        if tested or signed:
            latest.setdefault(b["family"], b)
    if not latest:
        return
    signed = sum(bool(r["signed"] and day(r["signed"]) <= end) for r in latest.values())
    gap_count = sum(bool(r.get("conditionGaps")) for r in latest.values())
    kinds = Counter((r.get("filing") or "原报") for r in latest.values())
    stats.update(
        batchCount=len(latest),
        batchVersions=versions,
        batchSigned=signed,
        batchConditionGaps=gap_count,
        batchOriginal=kinds.get("原报", 0),
        batchSupplement=kinds.get("补报", 0),
        batchResubmit=kinds.get("重报", 0),
    )
    blocks.append(
        (
            "p",
            f"交付批次 {len(latest)} 个，本期完成 {versions} 次核对，期末已有 {signed} 个批次签收。"
            f"其中原报 {kinds.get('原报', 0)}、补报 {kinds.get('补报', 0)}、重报 {kinds.get('重报', 0)}。"
            "每批仅列本期完成核对或签收的最新版本。重报不覆盖被替换批次的验收结论。",
        )
    )
    if gap_count:
        blocks.append(
            (
                "p",
                f"有 {gap_count} 个批次的条件覆盖需要复核或保留人工依据，已按最新版本去重。触发值待核与历史未重验可能重叠，请结合逐笔底稿。",
            )
        )
    rows = []
    for b in sorted(latest.values(), key=lambda r: r["completed"], reverse=True):
        decision = b["decision"] if b["signed"] and day(b["signed"]) <= end else "待复核"
        filing = b.get("filing") or "原报"
        if filing == "补报":
            filing = f"第 {int(b.get('filingSeq') or 0)} 次补报"
        elif filing == "重报" and b.get("replaces"):
            filing = f"重报 · 替换 {str(b['replaces'])[:8].upper()}"
        rows.append(
            [
                ("演练 · " if b["demo"] else "")
                + _text(b["name"])
                + f" · {filing} · V{b['revision']} · {b['family'][:8].upper()}",
                b["date"],
                b["total"],
                b["diff"],
                b["groups"],
                f"{b['cleared'] or 0} / {b['added'] or 0} / {b['recurring'] or 0}",
                decision
                + (
                    f" · 条件待核 {b['conditionGaps']}"
                    if b.get("conditionGaps") and decision == "待复核"
                    else ""
                ),
            ]
        )
    _table_block(
        blocks,
        sections,
        "交付批次进度",
        ["批次与版本", "报送日", "核对项", "差异", "异常组", "消除 / 新增 / 复发", "复核"],
        rows,
        [2550, 1300, 950, 850, 900, 1800, 1350],
    )
    blocks.append(
        ("meta", "消除指相较上次复测未再检出的差异，移除记录单列复核。分组与明细可能重叠，不能直接加总。")
    )


def _product_block(products, start, end, blocks, sections, stats):
    def day(value):
        return dt.datetime.fromtimestamp(value, CST).date()

    rows = []
    decisions = Counter()
    for product in products:
        links = [(when, issue) for when, issue in product["links"] if day(when) <= end]
        versions = [v for v in product["versions"] if day(v["updated"]) <= end]
        if not links or not versions:
            continue
        value = versions[-1]
        changes = [
            e for e in product["events"] if day(e["created"]) <= end and e["version"] <= value["version"]
        ]
        cycle = sum(e["state"] == "待验收" for e in changes)
        stage = value["status"]
        replies = [r for r in product["feedback"] if day(r["created"]) <= end and r["cycle"] == cycle]
        if stage == "已验收" and max([day(t) for t, _ in links] + [day(value["updated"])]) < start:
            continue
        latest = changes[-1] if changes else {}
        response = "—"
        if stage in ("待验收", "已验收"):
            response = replies[-1]["state"] if replies else ("待回访" if stage == "待验收" else "未反馈")
        decisions[response] += 1
        rows.append(
            [
                "REQ-" + product["id"][:8].upper() + " · " + _text(value["title"]),
                sum(int(flag) for _, flag in links),
                stage,
                latest.get("owner") or "待分派",
                value["release"] or "待定",
                latest.get("due") or "—",
                response,
            ]
        )
    if not rows:
        return
    stats.update(
        productRequests=len(rows), productPending=decisions["待回访"], productFailed=decisions["未通过"]
    )
    blocks.append(
        (
            "p",
            f"涉及产品需求 {len(rows)} 项，当前轮次本项目待回访 {decisions['待回访']} 项，回访未通过 {decisions['未通过']} 项。",
        )
    )
    _table_block(
        blocks,
        sections,
        "产品需求与本项目回访",
        ["需求与编号", "问题数", "研发阶段", "负责组", "版本", "计划完成", "本项目回访"],
        sorted(rows, key=lambda r: (r[-1] not in ("待回访", "未通过"), r[5], r[0])),
        [2850, 730, 1110, 1250, 1050, 1470, 1240],
    )
    blocks.append(
        (
            "meta",
            "按报告期末还原本项目已关联的需求，含前期未验收项。研发阶段与本项目问题关闭状态分别管理，排期以产品组确认为准。",
        )
    )

