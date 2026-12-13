"""Scoped search over the latest saved delivery work. No register values or interview text."""

from __future__ import annotations
import datetime as dt
from .implementation_history import LABELS

QUERIES = {
    "meeting": """SELECT id,title,revision,created AS updated,state,owner,tab AS tag,pending AS amount, '' due,
       CASE WHEN state='草稿' THEN coalesce((SELECT CASE
          WHEN t.revision<m.revision THEN 3 WHEN t.state='未通过' THEN 1 WHEN t.state='待补例' THEN 2 ELSE 0 END
          FROM meeting_trials t WHERE t.project=m.project AND t.series=m.series ORDER BY t.number DESC LIMIT 1),0)
          ELSE 0 END held
       FROM meeting_revisions m WHERE project=? AND NOT EXISTS (
         SELECT 1 FROM meeting_revisions e WHERE e.project=m.project AND e.series=m.series AND e.revision>m.revision)""",
    "rulebook": """SELECT id,title,revision,max(created,reviewed) AS updated,state,author owner,object AS tag,nrules amount, '' due,0 held
       FROM rule_editions m WHERE project=? AND NOT EXISTS (
         SELECT 1 FROM rule_editions e WHERE e.project=m.project AND e.series=m.series AND e.revision>m.revision)""",
    "delta": """SELECT id,title,current revision,updated,state,owner,'' tag,size amount,due,0 held FROM delta_reports WHERE project=?""",
    "ledger": """SELECT b.id,b.name title,b.current revision,b.updated,b.state,b.owner,b.code tag,b.size amount,
        coalesce(r.expires,'') due,
       (b.live>0 AND b.inquiry!='' AND NOT EXISTS(SELECT 1 FROM delta_reports d WHERE d.project=b.project AND d.id=b.inquiry
           AND d.state IN ('待验证','已验证') AND instr(d.causes,'手工台账缺口'))) held
       FROM ledger_books b LEFT JOIN ledger_releases r ON r.ledger=b.id AND r.revision=b.live WHERE b.project=?""",
}
NOUN = {"meeting": "待追问", "rulebook": "规则", "delta": "差异", "ledger": "登记"}
QUEUE = {"待复核", "待专项核查", "待验证", "已退回"}


def collect(db, project, q, inbox, today, limit, append):
    soon = (dt.date.fromisoformat(today) + dt.timedelta(days=7)).isoformat()
    for kind, sql in QUERIES.items():
        # Keep overdue files ahead of recently changed files even when there are many pending.
        condition = """state IN ('待复核','待专项核查','待验证','已退回') OR
         (state='已入版' AND amount>0) OR (:kind='meeting' AND held>0) OR
         (:kind='ledger' AND state!='已停用' AND (held=1 OR (due!='' AND due<=:soon)))"""
        stmt = f"""WITH heads AS ({sql.replace("?", ":project")})
        SELECT * FROM heads WHERE (:q='' OR instr(lower(:label||' '||title||' '||owner||' '||tag||' '||id||' '||state||' '||due),:q)>0)
         AND (:inbox=0 OR {condition})
        ORDER BY (:inbox=1 AND (state='待专项核查' OR held=1 OR (due!='' AND due<:today))) DESC,
            updated DESC, id LIMIT :size"""
        for r in db.execute(
            stmt,
            dict(
                project=project,
                q=q,
                kind=kind,
                label=LABELS[kind],
                inbox=inbox,
                today=today,
                soon=soon,
                size=limit,
            ),
        ):
            state = r["state"]
            meta = [f"R{r['revision']}", r["owner"], r["tag"], f"{NOUN[kind]} {r['amount']}"]
            rank = 1 if state in QUEUE else 4
            action = state
            if kind == "meeting" and r["held"]:
                action = {1: "验算未通过", 2: "验算待补例", 3: "待重新验算"}[r["held"]]
                rank = 0 if r["held"] == 1 else 1
            elif kind == "meeting" and state == "已入版" and r["amount"]:
                action = "待追问"
                rank = 1
            elif kind == "delta" and state not in ("已验证", "已作废"):
                if r["due"]:
                    meta.append(r["due"])
                if state == "待专项核查" or r["due"] and r["due"] < today:
                    rank = 0
                    if r["due"] and r["due"] < today:
                        action = "逾期 · " + state
            elif kind == "ledger" and state != "已停用":
                if r["due"]:
                    meta.append(r["due"] + " 停用")
                if r["held"] or r["due"] and r["due"] <= soon:
                    rank = 0
                    meta.append(state)
                    action = "核实调查" if r["held"] else "已到期" if r["due"] <= today else "即将到期"
            append(kind, r["id"], r["title"], " · ".join(filter(None, meta)), action, r["updated"], rank)
