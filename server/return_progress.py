"""Count deliveries, decisions and open returns at period end without using current ticket state."""

import datetime as dt

from .scope_returns import PASS, WITHDRAW
from .report import CST


def events(db, project):
    # No source names, identifiers of customers, report fields, owners or review comments.
    rows = db.execute(
        """
        SELECT 'return' event,ticket,created,revision idx,'' state,'' decision
        FROM scope_returns WHERE project=?
        UNION ALL
        SELECT 'result',k.ticket,r.completed,r.revision,'',''
        FROM scope_rechecks k JOIN quality_runs r ON k.run=r.id
        WHERE r.project=? AND r.state='ready'
        UNION ALL
        SELECT 'case',c.id,json_extract(h.value,'$.time'),CAST(h.key AS INTEGER),
          json_extract(h.value,'$.status'),coalesce(json_extract(s.record,'$.decision'),'')
        FROM cases c JOIN json_each(c.content,'$.history') h
          LEFT JOIN scope_signoffs s ON c.id=s.ticket AND s.version=CAST(h.key AS INTEGER)
        WHERE c.project=? AND EXISTS(SELECT 1 FROM scope_returns k WHERE k.project=c.project AND k.ticket=c.id)
        ORDER BY 3,4""",
        (project, project, project),
    )
    return [dict(x) for x in rows]


def append(rows, start, end, blocks, stats):
    active = {}
    opened = additional = ready = signed = withdrawn = reopened = 0
    for r in rows:
        day = dt.datetime.fromtimestamp(r["created"], CST).date()
        if day > end:
            continue
        when = day >= start
        if r["event"] == "return":
            if when:
                if r["idx"] == 1:
                    opened += 1
                else:
                    additional += 1
        elif r["event"] == "result":
            if when:
                ready += 1
        else:
            closed = r["state"] == "已关闭"
            last = active.get(r["ticket"])
            active[r["ticket"]] = closed
            if when and last is not None and last != closed:
                if not closed:
                    reopened += 1
                elif r["decision"] == PASS:
                    signed += 1
                elif r["decision"] == WITHDRAW:
                    withdrawn += 1
    if not active:
        return
    pending = sum(not v for v in active.values())
    stats["scopeReturns"] = dict(
        opened=opened,
        additional=additional,
        ready=ready,
        signed=signed,
        withdrawn=withdrawn,
        reopened=reopened,
        pending=pending,
    )
    if any(stats["scopeReturns"].values()):
        blocks.append(
            (
                "p",
                f"送测范围本期新建退回单 {opened} 张，在原单追加退回 {additional} 次。按原范围重送并完成检查 {ready} 次，"
                f"已核验范围结案 {signed} 次，撤回原约定 {withdrawn} 次，重开 {reopened} 次。期末待处理 {pending} 张。"
                "仅统计项目材料。退回单纳入问题台账，范围核验不代表数据质量通过。",
            )
        )
