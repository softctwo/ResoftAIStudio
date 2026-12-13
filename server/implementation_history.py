"""Period-end progress for delivery work, reconstructed only from immutable event headers."""

from __future__ import annotations

from collections import Counter
import datetime as dt
from . import report

LABELS = {"meeting": "需求访谈", "rulebook": "质量规则", "delta": "差异调查", "ledger": "补录台账"}
TARGETS = {"meeting": "已入版", "rulebook": "已发布", "delta": "已验证", "ledger": "已发布"}
HINTS = {
    "meeting": "核对未决口径与提报版本",
    "rulebook": "核实条款、用例和适用期",
    "delta": "补齐原始凭据并逐键复测",
    "ledger": "检查重复、审批及使用期限",
}
STATEMENTS = {
    "meeting": """SELECT series,id,revision,created,state,pending,
 (tab IN ('RPT_LOAN_TRACE','RPT_LOAN_REL') OR instr(title,'合成练习')>0 OR coalesce((SELECT demo FROM meeting_trials t
      WHERE t.project=m.project AND t.series=m.series AND t.revision<=m.revision ORDER BY number DESC LIMIT 1),0)) AS demo
 FROM meeting_revisions m WHERE project=? ORDER BY created,rowid""",
    "rulebook": """SELECT b.series,b.id,b.revision,e.created,e.state,b.demo
 FROM rule_editions b JOIN rule_events e ON e.edition=b.id WHERE b.project=? ORDER BY e.created,e.rowid""",
    "delta": """SELECT d.id AS series,d.id,v.revision,v.created,v.state,r.demo
 FROM delta_reports d JOIN delta_versions v ON v.report=d.id JOIN batch_runs r ON r.id=d.run AND r.project=d.project
 WHERE d.project=? ORDER BY v.created,v.rowid""",
    "ledger": """SELECT b.id AS series,b.id,e.revision,e.created,e.state,b.demo
 FROM ledger_books b JOIN ledger_events e ON e.ledger=b.id WHERE b.project=? ORDER BY e.created,e.rowid""",
}


def events(db, project):
    return {k: [dict(r) for r in db.execute(sql, (project,))] for k, sql in STATEMENTS.items()}


def day(r):
    return dt.datetime.fromtimestamp(r["created"], report.CST).date()


def period(records, start, end):
    """Retain the latest revision known then, not the current status of today's head."""
    result = []
    for k in LABELS:
        active = set()
        reached = set()
        reviews = set()
        current = {}
        for item in records.get(k, []):
            when = day(item)
            if when > end:
                continue
            sid = item["series"]
            if when >= start:
                active.add(sid)
                if k == "delta" and item["state"] == "待验证":
                    reviews.add(sid)
                if item["state"] == TARGETS[k]:
                    reached.add(sid)
            if sid not in current or current[sid]["revision"] <= item["revision"]:
                current[sid] = item
        if not current:
            continue
        sample = {s for s, v in current.items() if v["demo"]}
        real = {s: v for s, v in current.items() if s not in sample}
        states = Counter(r["state"] for r in real.values())
        pending = sum(n for state, n in states.items() if state not in (TARGETS[k], "已停用", "已作废"))
        outstanding = sum(r.get("pending", 0) for r in real.values()) if k == "meeting" else 0
        if outstanding:
            pending += sum(1 for r in real.values() if r["state"] == "已入版" and r["pending"])
        result.append(
            dict(
                kind=k,
                label=LABELS[k],
                active=len(active - sample),
                reached=len(reached - sample),
                reviewed=len(reviews - sample),
                target=TARGETS[k],
                total=len(real),
                states=dict(sorted(states.items())),
                pending=pending,
                sample=len(sample),
                outstanding=outstanding,
                hint=f"跟进 {outstanding} 个未决字段" if outstanding else HINTS[k] if pending else "—",
            )
        )
    return result


def append(records, start, end, blocks, sections, stats):
    metrics = period(records, start, end)
    if not metrics:
        return
    stats["implementation"] = {v["kind"]: v for v in metrics}
    rows = []
    demo = sum(v["sample"] for v in metrics)
    for v in metrics:
        states = "、".join(k + " " + str(n) for k, n in v["states"].items()) or "—"
        reached = v["target"] + " " + str(v["reached"])
        if v["kind"] == "delta":
            reached = "通过复核 " + str(v["reviewed"]) + "，" + reached
        rows.append([v["label"], v["active"], reached, states, v["hint"]])
    blocks.extend(
        [
            ("section", "实施成果与后续核实"),
            (
                "p",
                "按系列统计。期内有操作和曾达成节点分别去重，期末只看最后编制版本。规则与台账的历史发布记录不代表仍在适用期。"
                + (f"另有 {demo} 个标记为演练的系列，未计入下表。" if demo else ""),
            ),
        ]
    )
    report._table_block(
        blocks,
        sections,
        "实施成果与后续核实",
        ["工作项", "期内有操作", "期内达成", "期末编制状态", "建议核实"],
        rows,
        [1290, 1360, 1530, 2830, 2690],
    )
