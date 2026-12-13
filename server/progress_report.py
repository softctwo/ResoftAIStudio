"""Time-bounded interview and handover activity. Exclude answer content and approval comments."""

from __future__ import annotations
import datetime as dt
from . import (
    schedule,
    implementation_history,
    govern_progress,
    scope_progress,
    brief_progress,
    return_progress,
)
from .report import CST, _table_block


def events(service, project):
    with service.db() as db:
        db.execute("BEGIN")
        return dict(
            implementation=implementation_history.events(db, project),
            governance=govern_progress.events(db, project),
            register=scope_progress.events(db, project),
            briefs=brief_progress.events(db, project),
            interviewReturns=brief_progress.receipts(db, project),
            scopeReturns=return_progress.events(db, project),
            trialCases=[
                dict(row)
                for row in db.execute(
                    """
            SELECT k.ticket, CAST(h.key AS INTEGER) position, json_extract(h.value,'$.time') created,
              json_extract(h.value,'$.status') status,json_extract(r.record,'$.decision') decision
              FROM trial_case_keys k JOIN cases c ON k.ticket=c.id AND c.project=k.project
              JOIN json_each(c.content,'$.history') h
              LEFT JOIN trial_case_reviews r ON r.ticket=c.id AND r.version=CAST(h.key AS INTEGER)
              WHERE k.project=? ORDER BY k.ticket,position""",
                    (project,),
                )
            ],
            trials=[
                dict(row)
                for row in db.execute(
                    """SELECT t.series,t.created,t.state,t.summary,
                     (t.demo OR m.tab IN ('RPT_LOAN_TRACE','RPT_LOAN_REL') OR instr(m.title,'合成练习')>0) AS demo
                     FROM meeting_trials t JOIN meeting_revisions m
                     ON m.project=t.project AND m.series=t.series AND m.revision=t.revision
                     WHERE t.project=? ORDER BY t.created,t.rowid""",
                    (project,),
                )
            ],
            plans=schedule.records(db, project),
            interviews=[
                dict(r)
                for r in db.execute(
                    """SELECT i.id,i.owner,i.title,i.base,i.due,s.created,s.ended
            FROM interviews i JOIN interview_status s ON s.form=i.id WHERE i.project=? ORDER BY s.created,s.rowid""",
                    (project,),
                )
            ],
            accepted=[
                dict(r)
                for r in db.execute(
                    """SELECT i.id,i.created,i.version,i.form,m.id AS meeting,json_extract(i.summary,'$.rows') AS edits,
                json_extract(i.summary,'$.scenes') AS scenes FROM interview_changes i LEFT JOIN meeting_revisions m
                ON m.id=i.id AND m.project=i.project WHERE i.project=? ORDER BY i.version""",
                    (project,),
                )
            ],
            standards=[
                dict(r)
                for r in db.execute(
                    """SELECT u.created,u.version,e.code,e.version edition,
                     json_extract(u.summary,'$.amount') tables,json_extract(u.summary,'$.counts.fields') added,
                     json_extract(u.summary,'$.counts.mappings') pending,json_extract(u.summary,'$.counts.conflicts') kept,
                     json_extract(u.summary,'$.counts.order') sequence
                     FROM standard_uses u JOIN standard_editions e ON e.id=u.edition
                     WHERE u.project=? AND e.state='已发布' AND (e.project=? OR e.space='*')
                     ORDER BY u.created DESC,u.rowid DESC""",
                    (project, project),
                )
            ],
            pgReturns=[
                dict(r)
                for r in db.execute(
                    """SELECT created,json_extract(summary,'$.date') AS day,
                     json_extract(summary,'$.state') AS state,json_extract(summary,'$.status') AS status,
                     json_extract(summary,'$.scene') AS scene,json_extract(summary,'$.version') AS edition,
                     json_extract(summary,'$.projected') AS amount,json_extract(summary,'$.items') AS issues,
                     json_extract(summary,'$.demo') AS demo
                FROM pg_receipts WHERE project=? ORDER BY created DESC,rowid DESC""",
                    (project,),
                )
            ],
            receipts=[
                dict(r)
                for r in db.execute(
                    """SELECT recorded AS created,decision,received FROM dossier_receipts WHERE project=?""",
                    (project,),
                )
            ],
            handovers=[
                dict(r)
                for r in db.execute(
                    """SELECT d.number,d.stage,d.amount,d.sample,d.scope,e.created,e.state
            FROM dossier_records d JOIN dossier_events e ON e.record=d.id WHERE d.project=? ORDER BY e.created,e.seq""",
                    (project,),
                )
            ],
        )


def _day(event):
    return dt.datetime.fromtimestamp(event["created"], CST).date()


def _at(events, key, start, end):
    latest = {}
    seen = set()
    for row in events:
        if _day(row) > end:
            continue
        latest[row[key]] = row
        if _day(row) >= start:
            seen.add(row[key])
    return latest, seen


def trials(rows, start, end, blocks, stats):
    import json

    current = {}
    runs = demo = checked = bad = cases = 0
    for row in rows:
        if _day(row) > end:
            continue
        current[row["series"]] = row
        if _day(row) < start:
            continue
        if row["demo"]:
            demo += 1
            continue
        sample = json.loads(row["summary"])
        runs += 1
        bad += int(row["state"] != "通过")
        cases += sample["total"]
        checked += sample["checked"]
    if not current:
        return
    left = sum(not v["demo"] and v["state"] != "通过" for v in current.values())
    stats["trials"] = dict(
        runs=runs, examples=cases, checked=checked, failedRounds=bad, sample=demo, pending=left
    )
    if runs or left:
        blocks.append(
            (
                "p",
                f"本期执行映射业务验算 {runs} 轮，累计运行 {cases} 个样例，逐格核对 {checked} 格。{bad} 轮未通过或待补例。按各访谈期末最后一次执行记录，仍有 {left} 组未通过或待补例。验算含重复执行，不能代替全量联调。",
            )
        )
    if demo:
        blocks.append(("p", f"另有 {demo} 轮样例演练，未计入正式验算。"))


def trial_tickets(rows, start, end, blocks, stats):
    """Count genuine status changes, including reopens. Never read current status into an old report."""
    active = {}
    opened = repeat = changed = reopened = 0
    for item in rows:
        day = _day(item)
        if day > end:
            continue
        closed = item["status"] == "已关闭"
        ticket = item["ticket"]
        prior = active.get(ticket)
        active[ticket] = closed
        if day < start:
            continue
        if prior is None:
            opened += 1
        elif prior and not closed:
            reopened += 1
        elif not prior and closed:
            if item["decision"] == "原样复测":
                repeat += 1
            elif item["decision"]:
                changed += 1
    if not active:
        return
    left = sum(not v for v in active.values())
    stats["trialCases"] = dict(opened=opened, repeat=repeat, changed=changed, reopened=reopened, pending=left)
    if opened or repeat or changed or reopened or left:
        blocks.append(
            (
                "p",
                f"业务验算问题本期新建 {opened} 项，原样复测结案 {repeat} 次，按样例或口径变更结案 {changed} 次，重开 {reopened} 次。期末仍有 {left} 项待核实。变更结案不计入原样修复。",
            )
        )


def append(records, start, end, blocks, sections, stats):
    schedule.progress(records.get("plans", []), end, blocks, sections, stats)
    implementation_history.append(records.get("implementation", {}), start, end, blocks, sections, stats)
    govern_progress.append(records.get("governance", {}), start, end, blocks, sections, stats)
    scope_progress.append(records.get("register", {}), start, end, blocks, sections, stats)
    brief_progress.append(records.get("briefs", []), start, end, blocks, stats)
    brief_progress.append_receipts(records.get("interviewReturns", []), start, end, blocks, stats)
    trials(records.get("trials", []), start, end, blocks, stats)
    trial_tickets(records.get("trialCases", []), start, end, blocks, stats)
    return_progress.append(records.get("scopeReturns", []), start, end, blocks, stats)
    forms, active = _at(records.get("interviews", []), "id", start, end)
    edits = [r for r in records.get("accepted", []) if start <= _day(r) <= end]
    active.update(r["form"] for r in edits if r["form"])
    active.update(k for k, r in forms.items() if not r["ended"])
    open_forms = [r for r in forms.values() if not r["ended"]]
    boundary = min(end, dt.datetime.now(CST).date()).isoformat()
    if active or edits:
        stats.update(
            interviewsOpen=len(open_forms),
            interviewsOverdue=sum(bool(r["due"] and r["due"] < boundary) for r in open_forms),
            mappingAdoptions=len(edits),
            adoptedRows=sum(x["edits"] for x in edits),
        )
        blocks.append(
            (
                "p",
                f"期末 {len(open_forms)} 批访谈待结，逾期 {stats['interviewsOverdue']} 批。本期采纳 {len(edits)} 次、共修改 {stats['adoptedRows']} 行，按每次归档计数。",
            )
        )
        selected = sorted(
            (v for k, v in forms.items() if k in active),
            key=lambda r: (r["ended"], r["due"] or "9999", r["id"]),
        )
        _table_block(
            blocks,
            sections,
            "业务访谈与待确认事项",
            ["主题", "基线", "责任人", "计划日期", "截至期末"],
            [
                [
                    r["title"],
                    "V" + str(r["base"]),
                    r["owner"],
                    r["due"] or "待定",
                    "已结束" if r["ended"] else "逾期" if r["due"] and r["due"] < boundary else "待结",
                ]
                for r in selected
            ],
            [3270, 1080, 1900, 1880, 1570],
        )
        _table_block(
            blocks,
            sections,
            "工作簿采纳记录",
            ["归档日期", "来源", "版本", "变更行", "涉及场景"],
            [
                [
                    _day(r),
                    "访谈答复" if r["form"] else "需求访谈" if r.get("meeting") else "字典匹配",
                    "V" + str(r["version"]),
                    r["edits"],
                    r["scenes"],
                ]
                for r in edits
            ],
            [2130, 2350, 1250, 1900, 2070],
        )
    adoption = [r for r in records.get("standards", []) if start <= _day(r) <= end]
    if adoption:
        stats.update(
            standardAdoptions=len(adoption),
            standardFields=sum(r["added"] for r in adoption),
            standardPending=sum(r["pending"] for r in adoption),
        )
        blocks.append(
            (
                "p",
                f"本期登记 {len(adoption)} 次标准接口采纳和核对，新增 {stats['standardFields']:,} 个目标字段与 {stats['standardPending']:,} 条待补映射。按采纳时记录，后续完善情况以当前工作簿为准。",
            )
        )
        _table_block(
            blocks,
            sections,
            "报送接口复用",
            ["登记日期", "标准及版本", "工作簿", "表数", "新增字段", "保留差异 / 列序"],
            [
                [
                    _day(r),
                    r["code"] + " · V" + str(r["edition"]),
                    "V" + str(r["version"]),
                    r["tables"],
                    r["added"],
                    str(r["kept"]) + " / " + str(r["sequence"] or 0),
                ]
                for r in adoption
            ],
            [1660, 2300, 1000, 850, 1440, 2450],
        )
    returned = [r for r in records.get("pgReturns", []) if start <= _day(r) <= end]
    if returned:
        production = [r for r in returned if not r["demo"]]
        stats.update(
            pgReturns=len(production),
            pgBlocked=sum(r["state"] == "blocked" for r in production),
            pgMismatched=sum(r["status"] == "同源不符" for r in production),
            pgAttachmentOnly=sum(r["status"] == "仅核对附件" for r in production),
            pgExercises=len(returned) - len(production),
        )
        blocks.append(
            (
                "p",
                f"按登记时间统计，本期 PostgreSQL 工程回执 {stats['pgReturns']} 份，其中异常拦截 {stats['pgBlocked']} 份、同源不符 {stats['pgMismatched']} 份、仅核对附件 {stats['pgAttachmentOnly']} 份。各项可重叠，不计入问题总数。另有合成演练 {stats['pgExercises']} 份。",
            )
        )
        _table_block(
            blocks,
            sections,
            "取数工程回执",
            ["登记日", "场景及版本", "报送日", "外部结果", "本地核对"],
            [
                [
                    _day(r),
                    r["scene"] + " · V" + str(r["edition"]),
                    r["day"],
                    f"拦截 {r['issues']:,} 项" if r["state"] == "blocked" else f"通过 {r['amount']:,} 行",
                    r["status"],
                ]
                for r in production
            ],
            [1750, 1790, 1750, 2050, 2360],
        )
    receipts = [r for r in records.get("receipts", []) if start <= _day(r) <= end]
    if receipts:
        stats.update(
            handoverSigned=sum(r["decision"] == "已签收" for r in receipts),
            handoverConditional=sum(r["decision"] == "附条件签收" for r in receipts),
            handoverReturned=sum(r["decision"] == "退回整改" for r in receipts),
        )
        blocks.append(
            (
                "p",
                f"按登记日期统计，本期收到 {len(receipts)} 份客户回执。签收 {stats['handoverSigned']} 份，附条件签收 {stats['handoverConditional']} 份，退回整改 {stats['handoverReturned']} 份。",
            )
        )
    timeline = [x for x in records.get("handovers", []) if x["state"] != "登记回执"]
    states, changed = _at(
        [x for x in timeline if x["state"] not in ("导出底稿", "导出摘要")], "number", start, end
    )
    exports = [x for x in timeline if start <= _day(x) <= end and x["state"] in ("导出底稿", "导出摘要")]
    pending = {k for k, v in states.items() if v["state"] == "待复核"}
    if not (changed or exports or pending):
        return
    members = changed | pending | {r["number"] for r in exports}
    stats.update(
        handoversPending=len(pending),
        handoverExports=len(exports),
        handoversReviewed=sum(states[k]["state"] == "已复核" for k in changed),
    )
    blocks.append(
        (
            "p",
            f"本期有 {len(changed)} 份交接单发生进度变化，期末其中 {stats['handoversReviewed']} 份已复核。项目累计待复核 {len(pending)} 份。本期生成交接包 {len(exports)} 次，下载记录不代表客户签收。",
        )
    )
    _table_block(
        blocks,
        sections,
        "项目交接进度",
        ["交接单", "阶段", "范围", "成果数", "截至期末", "状态日期"],
        [
            [
                "#" + str(n),
                v["stage"] + (" · 演练" if v["sample"] else ""),
                "客户摘要" if v["scope"] == "client" else "内部移交",
                v["amount"],
                v["state"],
                _day(v),
            ]
            for n, v in sorted(states.items(), reverse=True)
            if n in members
        ],
        [1100, 2400, 1700, 1150, 1500, 1850],
    )
