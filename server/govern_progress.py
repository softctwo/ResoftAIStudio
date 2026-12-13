"""Period-correct, aggregate projections for delivery reports, agent briefs and inbox cards."""

from __future__ import annotations
from collections import Counter
import datetime as dt
from . import report


def events(db, project):
    # Collect only immutable headers. Keep owner names, institution codes, explanations,
    # references, file names and source rows out of the report context.
    rows = [
        dict(v)
        for v in db.execute(
            """SELECT e.family,e.code,e.at,e.event,
          json_extract(e.snapshot,'$.status') status,json_extract(e.snapshot,'$.due') due,
          json_extract(e.snapshot,'$.cause') cause,json_extract(e.snapshot,'$.level') level
          FROM govern_events e JOIN govern_boards b ON e.family=b.family
          WHERE b.project=? ORDER BY e.at,e.rowid""",
            (project,),
        )
    ]
    if not rows:
        return {}
    tests = [
        dict(v)
        for v in db.execute(
            """SELECT q.family,q.revision,q.completed,
          coalesce(json_extract(q.config,'$.demo'),0) demo,
          coalesce(g.applied,(SELECT min(at) FROM govern_events e WHERE e.run=q.id),
            CASE WHEN b.run=q.id THEN b.updated END) applied
          FROM govern_boards b JOIN quality_runs q ON q.family=b.family AND q.project=b.project
          LEFT JOIN govern_rounds g ON g.run=q.id AND g.family=q.family
          WHERE b.project=? AND q.state='ready' ORDER BY q.revision""",
            (project,),
        )
    ]
    return dict(rows=rows, tests=tests)


def day(at):
    return dt.datetime.fromtimestamp(at, report.CST).date()


def period(records, start, end):
    if not records:
        return {}
    boundary = min(dt.datetime.now(report.CST).date(), end).isoformat()
    latest = {}
    active = set()
    sample = set()
    synced = {}
    completed = {}
    for t in records["tests"]:
        if day(t["completed"]) > end:
            continue
        family = t["family"]
        if t["demo"]:
            sample.add(family)
        completed[family] = max(completed.get(family, 0), t["revision"])
        if t["applied"] and day(t["applied"]) <= end:
            synced[family] = max(synced.get(family, 0), t["revision"])
    counts = Counter()
    excluded = set()
    for row in records["rows"]:
        when = day(row["at"])
        if when > end:
            continue
        family = row["family"]
        if family in sample:
            excluded.add(family)
            continue
        key = family, row["code"]
        latest[key] = row
        if when >= start:
            active.add(key)
            counts[row["event"]] += 1
    by_state = Counter(v["status"] for v in latest.values())
    causes = Counter(v["cause"] for v in latest.values() if v["cause"] and v["status"] == "已核验")
    pending = [v for v in latest.values() if v["status"] != "已核验"]
    families = {v["family"] for v in latest.values()}
    if not families and not excluded:
        return {}
    return dict(
        total=len(latest),
        plans=len(families),
        active=len(active),
        issued=counts["建立分组"],
        sent=counts["提交整改"] + counts["回收整改"],
        verified=counts["核验通过"],
        returned=counts["退回整改"] + counts["复测仍异常"],
        reopened=counts["复发重开"],
        statuses=dict(by_state),
        pending=len(pending),
        high=sum(v["level"] == "阻断" for v in pending),
        overdue=sum(bool(v["due"]) and v["due"] < boundary for v in pending),
        causes=dict(causes),
        stale=sum(synced.get(f, 0) < completed.get(f, 0) for f in families),
        sample=len(excluded),
    )


def append(records, start, end, blocks, sections, stats):
    p = period(records, start, end)
    if not p:
        return
    stats["governance"] = p
    if not p["total"]:
        blocks.append(("p", f"另有 {p['sample']} 个合成演练计划启用分组整改，未计入正式成果。"))
        return
    phases = p["statuses"]
    blocks.extend(
        [
            ("section", "数据治理与整改"),
            (
                "p",
                f"按测试计划、规则和责任范围分组。本期 {p['active']} 组有操作，新增 {p['issued']} 组，收到反馈 {p['sent']} 次，核验通过 {p['verified']} 次，退回 {p['returned']} 次，复发重开 {p['reopened']} 次。多次操作分别计数。",
            ),
        ]
    )
    report._table_block(
        blocks,
        sections,
        "期末整改情况",
        ["测试计划", "整改组", "待分派", "整改中", "待复测", "已核验", "未核验逾期"],
        [
            [
                p["plans"],
                p["total"],
                phases.get("待分派", 0),
                phases.get("整改中", 0),
                phases.get("待复测", 0),
                phases.get("已核验", 0),
                p["overdue"],
            ]
        ],
        [1410, 1280, 1280, 1280, 1320, 1360, 1770],
    )
    suffix = f"其中 {p['high']} 组为阻断级别。"
    if p["stale"]:
        suffix += f"有 {p['stale']} 个计划的复测尚未同步，期末状态沿用最近同步记录，不能据此验收。"
    if p["sample"]:
        suffix += f"另有 {p['sample']} 个演练计划未计入。"
    blocks.append(("p", f"期末仍需跟进 {p['pending']} 组。" + suffix))
    if p["causes"]:
        values = "、".join(
            f"{k} {v} 组" for k, v in sorted(p["causes"].items(), key=lambda it: (-it[1], it[0]))
        )
        blocks.append(
            (
                "p",
                "已核验组的原因分类为" + values + "。同一处产品缺陷可涉及多组，须合并研判后再提交产品需求。",
            )
        )


def overview(db, project, today, q="", limit=40):
    query = """WITH recent AS (
      SELECT b.family,b.run,b.updated,q.id,q.revision,
        json_extract(q.config,'$.plan.kind') type,
        json_extract(q.config,'$.plan.name') title,
        coalesce(json_extract(q.config,'$.demo'),0) sample
      FROM govern_boards b JOIN quality_runs q ON q.project=b.project AND q.family=b.family
      WHERE b.project=:project AND q.state='ready'
      AND q.revision=(SELECT max(n.revision) FROM quality_runs n WHERE n.family=b.family AND n.project=b.project AND n.state='ready')
    )
    SELECT r.*,COUNT(*) total,SUM(t.status!='已核验') pending,
         SUM(t.status='待复测') waiting,SUM(t.status='待分派') unassigned,
         SUM(t.status!='已核验' AND t.due!='' AND t.due<:today) overdue,
         SUM(t.status!='已核验' AND json_extract(t.data,'$.level')='阻断') high,
         MAX(json_extract(t.data,'$.updated')) stamp
      FROM recent r JOIN govern_tasks t ON t.family=r.family
      GROUP BY r.family
      HAVING (:q='' OR MAX(instr(lower('分组整改 数据治理 '||r.title||' '||t.owner||' '||t.status||' '||
         json_extract(t.data,'$.unit')||' '||json_extract(t.data,'$.rule')||' '||
         json_extract(t.data,'$.field')||' '||json_extract(t.data,'$.cause')),:q))>0)
      ORDER BY (r.id!=r.run OR overdue>0) DESC,pending DESC,stamp DESC,r.family LIMIT :limit"""
    return [dict(r) for r in db.execute(query, dict(project=project, today=today, q=q, limit=limit))]


def collect(db, project, q, inbox, today, limit, append):
    for r in overview(db, project, today, q, limit):
        stale = r["run"] != r["id"]
        if inbox and not stale and not r["pending"]:
            continue
        action = (
            "待同步"
            if stale
            else "已逾期"
            if r["overdue"]
            else "待分派"
            if r["unassigned"]
            else "待复测"
            if r["waiting"]
            else "整改中"
            if r["pending"]
            else "已核验"
        )
        note = f"第 {r['revision']} 轮 · 未核验 {r['pending']}/{r['total']} 组 · 逾期 {r['overdue']} 组 · 待复测 {r['waiting']} 组"
        append(
            "govern",
            r["id"],
            ("演练 · " if r["sample"] else "") + "分组整改 · " + r["title"],
            note,
            action,
            max(r["updated"], r["stamp"]),
            0 if stale or r["overdue"] else 1,
            group=r["type"],
        )


def advise(result, db, project):
    """A project-level governance lead sheet. No copied responsibility text or cell values."""
    from .assistant_evidence import decision, record, section

    plans = overview(db, project, result["date"], limit=-1)
    formal = [r for r in plans if not r["sample"]]
    scope = result["scope"]
    examples = len(plans) - len(formal)
    if scope == "governance":
        result["note"] = (
            "范围为本项目已启用分组整改的单表测试和合规校验。待同步计划按上一次分组结果统计。待跟进单位只列正式计划中已同步、未核验的分组。点击进入计划核对责任单位与逐笔证据。"
        )
        total = sum(r["total"] for r in formal)
        result["summary"] = (
            f"正式计划 {len(formal)} 个，累计 {total} 个整改组。{sum(r['high'] for r in formal)} 组阻断级问题尚未核验。另有 {examples} 个演练计划，不计入正式合计。"
        )
        result["metrics"] = [
            dict(label="待同步计划", value=sum(r["run"] != r["id"] for r in formal)),
            dict(label="待分派组", value=sum(r["unassigned"] for r in formal)),
            dict(label="待复测组", value=sum(r["waiting"] for r in formal)),
            dict(label="逾期组", value=sum(r["overdue"] for r in formal)),
        ]
        result["distribution"] = [
            dict(label="未核验", value=sum(r["pending"] for r in formal)),
            dict(label="已核验", value=sum(r["total"] - r["pending"] for r in formal)),
        ]
    records = []
    decisions = {}
    for r in plans:
        kind = "govern-" + r["type"]
        if r["run"] != r["id"]:
            label, n, rank, action = "整改待同步", 1, 0, "先按轮次同步测试结果，核实新增、退回与复发。"
        elif r["overdue"]:
            label, n, rank, action = (
                "整改逾期",
                r["overdue"],
                0,
                "逐组核实超期原因和最新处置依据，记录改派或期限调整原因。",
            )
        elif r["unassigned"]:
            label, n, rank, action = (
                "整改待分派",
                r["unassigned"],
                1,
                "按责任范围明确经办人和完成日，必要时生成独立反馈表。",
            )
        elif r["waiting"]:
            label, n, rank, action = (
                "整改待复测",
                r["waiting"],
                1,
                "对照反馈安排复测，检查覆盖与原始键，逐组核实证据。",
            )
        elif r["pending"]:
            label, n, rank, action = "整改反馈", r["pending"], 2, "回收处置依据并核对未答复、改派或冲突事项。"
        else:
            label, n, rank, action = "整改已核验", 0, 3, "回到规则总单核实复测签收与产品改进需求。"
        summary = f"第 {r['revision']} 轮 · 未核验 {r['pending']}/{r['total']} 组，逾期 {r['overdue']} 组，待复测 {r['waiting']} 组"
        if r["sample"]:
            summary = "合成演练 · " + summary
        records.append(
            record(
                kind,
                r["id"],
                r["title"],
                label,
                summary,
                action,
                "sample" if r["sample"] else "risk" if rank == 0 else "watch" if n else "ok",
                f"R{r['revision']}",
            )
        )
        if n and not r["sample"] and (label not in decisions or decisions[label]["n"] < n):
            decisions[label] = decision(
                kind,
                r["id"],
                title=label + " · " + r["title"],
                fact=summary,
                action=action,
                label=label,
                n=n,
                rank=rank,
            )
    urgent = sorted(decisions.values(), key=lambda v: (v["rank"], -v["n"]))
    if scope == "governance":
        units = _units(db, project, result["date"])
        if units:
            result["sections"].append(units)
        if records:
            result["sections"].append(section("分组整改计划", records[:40], len(records)))
        result["actions"].extend(
            urgent
            or [
                decision(
                    "test",
                    title="核实检查计划及关联问题",
                    fact=f"正式计划 {len(formal)} 个",
                    action="查看测试结果，按责任范围启用分组整改或核实已签收的规则总单。",
                    label="整改范围",
                    rank=3,
                )
            ]
        )
    elif urgent and urgent[0]["rank"] == 0:
        result["actions"].append(urgent[0])


def _units(db, project, today):
    from .assistant_evidence import record, section

    # Count by plan and unit. Identical branch codes in unrelated plans are not merged.
    rows = db.execute(
        """WITH summary AS (
      SELECT q.id,q.revision,b.dimension,json_extract(q.config,'$.plan.kind') kind,
      json_extract(q.config,'$.plan.name') title,json_extract(t.data,'$.unit') unit,
      COUNT(*) pending,SUM(t.status='待分派') todo,SUM(t.status='待复测') waiting,
      SUM(t.due!='' AND t.due<?) late,min(nullif(t.due,'')) due,
      SUM(json_extract(t.data,'$.level')='阻断') high
      FROM govern_boards b JOIN govern_tasks t ON t.family=b.family
      JOIN quality_runs q ON q.id=b.run AND q.project=b.project
      WHERE b.project=? AND t.status!='已核验' AND NOT coalesce(json_extract(q.config,'$.demo'),0)
      AND NOT EXISTS(SELECT 1 FROM quality_runs later WHERE later.family=b.family AND later.project=b.project AND
                    later.state='ready' AND later.revision>q.revision)
      GROUP BY q.id,unit)
      SELECT *,count(*) OVER() AS total FROM summary
      ORDER BY late DESC,high DESC,todo DESC,pending DESC,id,unit LIMIT 40""",
        (today, project),
    ).fetchall()
    if not rows:
        return None
    items = []
    for r in rows:
        unit = (r["unit"] or "【未填写】") if r["dimension"] else "全辖"
        dest = "govern-" + r["kind"]
        detail = f"未核验 {r['pending']} 组 · 逾期 {r['late']} · 阻断 {r['high']} · 待复测 {r['waiting']}"
        note = (f"最早期限 {r['due']}" if r["due"] else "尚无完成日") + f" · 待分派 {r['todo']} 组"
        items.append(
            record(
                dest,
                r["id"],
                unit + " · " + r["title"],
                r["dimension"] or "按规则",
                detail,
                note,
                "risk" if r["late"] else "watch",
                f"R{r['revision']}",
            )
        )
    return section("待跟进单位", items, rows[0]["total"])
