"""Read project facts from a single snapshot. Model input is separately allowlisted."""

import re
from collections import Counter

from . import schedule, requirements, dossier_sources, dossiers, knowledge, operations
from .assistant_route import FILTERS, SCOPES, TOOLS, normal

TESTS = {"extract", "test", "cross", "compliance", "batch"}
GROUPS = ["监管要求", "客户字典", "取数工作簿", "源表联调", "单表测试或合规", "报送比对"]


def decision(kind, key="", *, title, fact, action, label, n=1, rank=2):
    # Label is always a constant chosen here. Free text must never enter the model request.
    return dict(kind=kind, id=key, title=title, fact=fact, action=action, label=label, n=int(n), rank=rank)


def record(kind, ident, title, category, summary, note, level, version=""):
    return dict(
        kind=kind,
        id=str(ident),
        title=title,
        category=category,
        summary=summary,
        note=note,
        level=level,
        version=str(version),
    )


def section(label, items, total=None):
    return dict(label=label, items=items, total=len(items) if total is None else total)


def _issues(db, project, today, filters, who):
    if "mine" in filters and not who:
        raise ValueError("请先在系统设置中填写当前姓名")
    query = """WITH live AS (
       SELECT id,version,updated,json_extract(content,'$.title') title,json_extract(content,'$.category') category,
       json_extract(content,'$.priority') priority,json_extract(content,'$.status') status,
       coalesce(json_extract(content,'$.owner'),'') owner,coalesce(json_extract(content,'$.due'),'') due
       FROM cases WHERE project=? AND json_extract(content,'$.status')!='已关闭')
    """
    where = ["1=1"]
    params = [project]
    if "mine" in filters:
        where.append("owner=?")
        params.append(who)
    if "late" in filters:
        where.append("due!='' AND due<?")
        params.append(today)
    for opt, statement in {
        "product": "category='产品问题'",
        "data": "category='数据问题'",
        "high": "priority='高'",
        "unassigned": "owner IN ('','待分派')",
        "retest": "status='待复测'",
    }.items():
        if opt in filters:
            where.append(statement)
    prefix = query + "SELECT * FROM live WHERE " + " AND ".join(where)
    stats = dict(total=0, late=0, high=0, unassigned=0, retest=0, data=0, product=0)
    leaders = Counter()
    categories = Counter()
    examples = []
    for row in db.execute(
        prefix
        + """ ORDER BY (due!='' AND due<?) DESC,priority='高' DESC,
       (due!='' AND due=?) DESC,priority='中' DESC, due='',due,updated DESC,id""",
        (*params, today, today),
    ):
        late = bool(row["due"] and row["due"] < today)
        high = row["priority"] == "高"
        owner = row["owner"] or "待分派"
        stats["total"] += 1
        stats["late"] += late
        stats["high"] += high
        stats["unassigned"] += owner == "待分派"
        stats["retest"] += row["status"] == "待复测"
        stats["data"] += row["category"] == "数据问题"
        stats["product"] += row["category"] == "产品问题"
        categories[row["category"]] += 1
        leaders[owner] += 1
        if len(examples) < 24:
            due = row["due"] or "未设期限"
            mark = "已逾期" if late else "今日到期" if due == today else row["status"]
            examples.append(
                record(
                    "case",
                    row["id"],
                    row["title"],
                    row["category"],
                    f"{row['priority']}优先级 · {owner} · {due}",
                    mark + (" · " + row["status"] if mark != row["status"] else ""),
                    "risk" if high or late else "watch",
                    row["version"],
                )
            )
    stats.update(owners=leaders.most_common(8), categories=categories.most_common())
    return stats, examples


def _ticket_action(st, examples):
    if not examples:
        return []
    s = examples[0]
    return [
        decision(
            "case",
            s["id"],
            title="先核实「" + s["title"] + "」",
            fact=s["summary"] + " · " + s["note"],
            action="检查责任人、期限与最近证据，明确下一次验证安排。",
            label="问题跟进",
            n=st["total"],
            rank=0 if st["late"] or st["high"] else 2,
        )
    ]


def _metrics(values):
    return [dict(label=k, value=v) for k, v in values]


def _case_brief(result, db, project, who):
    selected = result["filters"]
    stats, issues = _issues(db, project, result["date"], selected, who)
    total = stats["total"]
    title = "、".join(FILTERS[k] for k in selected) if selected else "全部未结"
    result["title"] = title + " · 问题盘点"
    result["summary"] = (
        f"当前范围有 {total:,} 个未关闭问题。其中 {stats['late']:,} 个已逾期，{stats['unassigned']:,} 个未分派，{stats['retest']:,} 个在等待复测。"
        if total
        else "当前项目没有符合所选条件的未关闭问题。"
    )
    result["note"] = (
        "多个条件同时满足才会纳入。不同指标可能统计同一问题，已关闭问题未计入。按逾期和优先级列出前 24 项。"
    )
    result["metrics"] = _metrics(
        [
            ("未关闭", total),
            ("高优先级", stats["high"]),
            ("产品问题", stats["product"]),
            ("数据问题", stats["data"]),
        ]
    )
    result["actions"] = _ticket_action(stats, issues)
    if stats["retest"]:
        result["actions"].append(
            decision(
                "rerun",
                title="对照修复情况组织复测",
                fact=f"{stats['retest']} 个问题待复测",
                action="核实哪些问题已有专项测试记录，更换修正文件后执行。",
                label="复测安排",
                n=stats["retest"],
            )
        )
    if stats["product"]:
        result["actions"].append(
            decision(
                "product",
                title="核实研发需求关联",
                fact=f"当前范围含 {stats['product']} 个产品问题",
                action="先查已有需求和版本计划，脱敏并复核后再共享。",
                label="研发需求",
                n=stats["product"],
            )
        )
    if stats["unassigned"]:
        result["actions"].append(
            decision(
                "issues",
                title="分配责任人",
                fact=f"{stats['unassigned']} 个问题未分派",
                action="在台账按条件核实选择范围，设置经办人和期限。",
                label="分派问题",
                n=stats["unassigned"],
                rank=1,
            )
        )
    result["distribution"] = [dict(label=k, value=v) for k, v in stats["owners"]]
    result["sections"] = [section("优先跟进", issues, total)]


def _asset_record(i):
    label = dossier_sources.TYPES[i["kind"]]
    state = "演练" if i["sample"] else "需处理" if i["blocks"] else "需核实" if i["warnings"] else "已有记录"
    notes = i["blocks"] + i["warnings"]
    return record(
        i["kind"],
        i["id"],
        i["title"],
        label,
        i["revision"] + " · " + i["summary"],
        state + (" · " + "；".join(notes[:3]) if notes else ""),
        "sample" if i["sample"] else "risk" if i["blocks"] else "watch" if notes else "ok",
        i["revision"],
    )


def _by_risk(items):
    return sorted(
        items,
        key=lambda r: (r["sample"], not bool(r["blocks"]), not bool(r["warnings"]), -r["updated"], r["key"]),
    )


def _open_action(x, count):
    return decision(
        x["kind"],
        x["id"],
        title="核实" + dossier_sources.TYPES[x["kind"]] + " · " + x["title"],
        fact=x["revision"] + " · " + x["summary"],
        action=(x["blocks"] + x["warnings"] + ["回查原记录中的证据。"])[0],
        label="执行依据",
        n=count,
        rank=1 if x["blocks"] else 2,
    )


def _delivery(items):
    gaps = []
    for group, name in zip(dossiers.PROFILES["项目验收"], GROUPS, strict=True):
        rows = [r for r in items if r["kind"] in group and not r["sample"]]
        if not rows:
            gaps.append(
                record(group[0], "", name, "验收依据", "登记或补齐本项目的正式成果", "未找到项目记录", "risk")
            )
        elif all(x["blocks"] for x in rows):
            lead = _by_risk(rows)[0]
            gaps.append(
                record(
                    lead["kind"],
                    lead["id"],
                    name,
                    "验收依据",
                    f"{len(rows)} 份均有待解决事项",
                    lead["blocks"][0],
                    "risk",
                )
            )
    return gaps


def _plans(result, db, project):
    plan = schedule.latest(db, project)
    stage = schedule.assess(plan, result["date"])
    ar = result["actions"]
    if not plan["version"]:
        ar.append(
            decision(
                "schedule",
                title="确定项目里程碑",
                fact="项目尚未保存实施计划",
                action="登记阶段负责人和计划完成日，后续可自动识别逾期。",
                label="制定计划",
                rank=3,
            )
        )
    active = [s for s in stage["items"] if s["open"] and (s["late"] or s["soon"] or s["status"] == "受阻")]
    active.sort(key=lambda s: (s["status"] != "受阻", s["due"]))
    if active:
        a = active[0]
        ar.append(
            decision(
                "schedule",
                a["id"],
                title=a["label"] + " · 跟进里程碑",
                fact=f"{a['status']} · {a['owner'] or '待分派'} · 原定 {a['due']}",
                action=a["criterion"],
                label="里程碑进度",
                n=len(active),
                rank=0 if a["status"] == "受阻" or a["late"] else 2,
            )
        )
        result["sections"].append(
            section(
                "近期里程碑",
                [
                    record(
                        "schedule",
                        s["id"],
                        s["label"],
                        s["owner"] or "未分派",
                        s["due"] + " · " + s["criterion"],
                        "已逾期" if s["late"] else s["status"],
                        "risk" if s["late"] or s["status"] == "受阻" else "watch",
                        plan["version"],
                    )
                    for s in active
                ],
            )
        )
    return stage


def _recent_checks(result, db, project):
    from .workbench import NAMES
    from .reruns import NAMES as GROUP_NAMES

    quick = []
    sql = """SELECT id,title,kind,status,issues,created,count(*) OVER () total
          FROM tasks t WHERE project=? AND kind IN ('test','compliance','cross','compare','detail','cause','etl')
          AND NOT EXISTS(SELECT 1 FROM quality_runs q WHERE q.id=t.id)
          AND NOT EXISTS(SELECT 1 FROM extract_runs e WHERE e.id=t.id)
          ORDER BY created DESC,rowid DESC LIMIT 16"""
    total = 0
    for t in db.execute(sql, (project,)):
        title = {
            "running": "执行中",
            "done": "已完成",
            "failed": "未完成",
            "waiting": "待处理",
            "cancelled": "已停止",
        }.get(t["status"], "请查看原任务")
        note = f"任务返回 {t['issues']} 项异常" if t["status"] in ("done", "waiting") else "请核对执行状态"
        quick.append(
            record(
                "task",
                t["id"],
                t["title"],
                NAMES[t["kind"]],
                note,
                title,
                "watch" if t["status"] != "done" else "ok",
                t["created"],
            )
        )
        total = t["total"]
    if quick:
        result["summary"] += f"另有 {total} 项快速检查记录。"
        result["note"] += " 快速任务可含演练，仅供排查，未计入正式系列。"
        result["sections"].append(section("智能体快速检查", quick, total))
    groups = []
    for g in db.execute(
        """SELECT id,name,actor,state,created,json_array_length(manifest,'$.steps') total,
                json_extract(manifest,'$.demo') demo,count(*) OVER () amount FROM rerun_groups WHERE project=?
                ORDER BY rowid DESC LIMIT 10""",
        (project,),
    ):
        groups.append(
            record(
                "rerun",
                g["id"],
                g["name"],
                "演练" if g["demo"] else "批量复测",
                f"{g['actor']} · {g['total']} 项检查",
                GROUP_NAMES[g["state"]],
                "ok" if g["state"] == "completed" else "watch",
                g["created"],
            )
        )
        total = g["amount"]
    if groups:
        result["sections"].insert(0, section("近期批量复测", groups, total))


def _status(result, db, project):
    scope = result["scope"]
    items = list(dossier_sources.inventory(db, project).values())
    tests = _by_risk([i for i in items if i["kind"] in TESTS])
    tracked = [x for x in tests if not x["sample"]]
    needs = [x for x in tracked if x["blocks"] or x["warnings"]]
    examples = len(tests) - len(tracked)
    sections = result["sections"]
    actions = result["actions"]
    if scope == "tests":
        counts = Counter(i["kind"] for i in tracked)
        result["metrics"] = _metrics(
            [
                ("正式联调", counts["extract"]),
                ("单表与合规", counts["test"] + counts["compliance"]),
                ("跨表勾稽", counts["cross"]),
                ("报送比对", counts["batch"]),
            ]
        )
        result["summary"] = (
            f"当前 {len(tracked)} 个项目系列中，{len(needs)} 个需要处理或复核。另有 {examples} 个演练系列单列。"
        )
        if needs:
            actions.append(_open_action(needs[0], len(needs)))
            actions.append(
                decision(
                    "rerun",
                    title="核实复测范围",
                    fact=f"{len(needs)} 个系列需要核实",
                    action="查看最新可复测任务，按修复文件选择关联项。",
                    label="复测安排",
                    n=len(needs),
                )
            )
        else:
            actions.append(
                decision(
                    "test",
                    title="核实规则和样本覆盖",
                    fact=f"已登记 {len(tracked)} 个正式系列",
                    action="核实应测试的制度、数据范围和规则是否都已列入。",
                    label="测试范围",
                    rank=3,
                )
            )
        result["note"] = (
            "每个系列取最近未取消、未失败的一轮。运行中、联调被拦截、待签收及证据问题均需核实。演练不计入正式系列，任务失败记录请在各专项工作台查阅。"
        )
        if tests:
            sections.append(section("最新联调与测试", [_asset_record(i) for i in tests[:40]], len(tests)))
        _recent_checks(result, db, project)
        return
    gaps = _delivery(items)
    stats, issues = _issues(db, project, result["date"], [], "")
    if issues:
        actions.extend(_ticket_action(stats, issues))
    attention = _by_risk([x for x in items if not x["sample"] and (x["blocks"] or x["warnings"])])
    if attention:
        actions.append(_open_action(attention[0], len(attention)))
    distinct = next(
        (gap for gap in gaps if not any((gap["kind"], gap["id"]) == (a["kind"], a["id"]) for a in actions)),
        None,
    )
    if distinct:
        g = distinct
        actions.append(
            decision(
                g["kind"],
                g["id"],
                title="补齐" + g["title"],
                fact=f"验收参考清单有 {len(gaps)} 类缺口",
                action=g["note"],
                label="交接缺口",
                n=len(gaps),
                rank=1 if scope == "delivery" else 2,
            )
        )
    if scope == "delivery":
        result["metrics"] = _metrics(
            [
                ("验收参考项", len(GROUPS)),
                ("缺口类型", len(gaps)),
                ("待核成果", len(attention)),
                ("未结问题", stats["total"]),
            ]
        )
        result["summary"] = (
            f"项目验收参考清单中，{len(gaps)} 类成果缺失或当前都存在待处理事项。全项目仍有 {stats['total']:,} 个未结问题。"
        )
        sections.append(section("验收缺口", gaps))
        actions.append(
            decision(
                "handover",
                title="核实交接范围",
                fact="当前按项目验收的六类参考成果检查",
                action="按实际合同和项目阶段编制交接单，核对文件和独立复核要求。",
                label="交接清单",
                rank=3,
            )
        )
    else:
        stage = _plans(result, db, project)
        result["metrics"] = _metrics(
            [
                ("未结问题", stats["total"]),
                ("高优先级", stats["high"]),
                ("逾期问题", stats["late"]),
                ("待核成果", len(attention)),
            ]
        )
        result["summary"] = (
            f"有 {stats['late']:,} 个逾期问题、{stats['high']:,} 个高优先级未结问题，{len(attention)} 份项目成果需要核实。"
        )
        if stage["items"]:
            result["summary"] += f"实施阶段中 {stage['late']} 个已逾期，{stage['blocked']} 个受阻。"
        else:
            result["summary"] += "实施计划尚未登记。"
        if needs:
            actions.append(
                decision(
                    "rerun",
                    title="优先核对受影响的测试",
                    fact=f"{len(needs)} 个正式系列需要处理",
                    action="按材料关联单表、合规、勾稽和报送比对。",
                    label="复测安排",
                    n=len(needs),
                )
            )
        if gaps:
            sections.append(section("验收缺口", gaps))
    if issues:
        sections.insert(
            0 if scope == "overview" else len(sections), section("优先跟进", issues[:10], stats["total"])
        )
    if attention:
        sections.append(section("待核成果", [_asset_record(i) for i in attention[:20]], len(attention)))
    if not actions:
        actions.append(
            decision(
                "handover",
                title="复核项目交接范围",
                fact="已登记参考成果",
                action="核实项目合同、验收状态和回执。",
                label="交接清单",
                rank=3,
            )
        )
    result["note"] = (
        "问题按全项目未结台账统计，可含演练记录。正式成果按工作台项目验收参考范围核实，已标识的演练不计入。这里只检查登记状态，签收仍需独立复核及校验实际文件。"
    )


def _search(result, db, project):
    term = normal(result.pop("term", ""))
    query = re.findall(r"[a-z0-9_.-]+|[\u4e00-\u9fff]+", term)
    matches = []
    grams = {w[j : j + 2] for w in query for j in range(len(w) - 1)}
    for item in knowledge._items(db, project):
        name = normal(item["title"] + " " + item["area"])
        text = name + normal(item["context"] + " " + item["solution"] + " " + item["acceptance"])
        hits = [w for w in grams if w in text]
        score = (100 if term and term in name else 50 if term and term in text else 0) + len(hits)
        if term and not score:
            continue
        matches.append((score, item, sorted(hits)[:4]))
    matches.sort(key=lambda x: (-x[0], -x[1]["uses"], -x[1]["updated"], x[1]["id"]))
    result.update(
        summary=f"在公司已发布的条目中找到 {len(matches)} 个候选。请核对适用条件、修改版本和验收方式。",
        note="按名称、适用场景和处理办法的关键词匹配，优先精确命中，再参考复用次数。只检索已发布内容，引用需在原条目中确认。",
    )
    found = []
    for score, item, hits in matches[:24]:
        hint = ("命中 " + "、".join(hits) + " · " if hits else "") + f"引用 {item['uses']} 次"
        found.append(
            record(
                "product" if item["kind"] == "产品需求" else "knowledge",
                item["id"],
                item["title"],
                item["kind"],
                item["area"] + " · V" + str(item["version"]) + " · " + item["solution"][:180],
                hint,
                "ok",
                item["version"],
            )
        )
    result["sections"] = [section("已发布经验", found, len(matches))]
    if found:
        a = found[0]
        result["actions"] = [
            decision(
                a["kind"],
                a["id"],
                title=a["title"],
                fact=a["note"],
                action="核对适用场景及验收标准，确认是否引用至当前项目。",
                label="知识检索",
            )
        ]
    else:
        result["actions"] = [
            decision(
                "knowledge",
                title="查看交付经验库",
                fact="未找到匹配内容",
                action="尝试使用更短的业务关键词，或核对发布状态。",
                label="知识检索",
            )
        ]


def collect(db, project, plan, who):
    operations._require_project(db, project)
    scope = plan["scope"]
    title = db.execute("SELECT name FROM projects WHERE id=?", (project,)).fetchone()[0]
    result = dict(
        project=project,
        projectName=title,
        date=requirements.today(),
        title=SCOPES[scope],
        scope=scope,
        filters=plan["filters"],
        metrics=[],
        distribution=[],
        sections=[],
        actions=[],
        summary="",
        note="",
    )
    if scope == "issues":
        _case_brief(result, db, project, who)
    elif scope == "tools":
        matches = plan["tools"] or list(TOOLS)
        result["summary"] = "按当前需求列出可用工具。打开后核对项目、材料和执行范围。"
        result["actions"] = [
            decision(k, title=TOOLS[k][0], fact=TOOLS[k][1], action="打开工作台", label="工作台")
            for k in matches
        ]
        result["note"] = "只打开相应操作界面，不提交任务、发布或写入数据。"
    elif scope == "knowledge":
        result["term"] = plan["term"]
        _search(result, db, project)
    elif scope == "register":
        from . import scope_progress

        scope_progress.advise(result, db, project)
    elif scope != "governance":
        _status(result, db, project)
    if scope in ("overview", "tests", "governance"):
        from . import govern_progress

        govern_progress.advise(result, db, project)
    result["actions"].sort(key=lambda a: a["rank"])
    result["digest"] = dossier_sources.signature(result)
    return result
