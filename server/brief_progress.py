"""Time-bounded preparation statistics and project-local pointers. No answer text or catalogue rows."""

from __future__ import annotations
import datetime as dt

# Keep the same reserved examples as the interview trial register.
DEMO = "(tab IN ('RPT_LOAN_TRACE','RPT_LOAN_REL') OR instr(title,'合成练习')>0)"


def events(db, project):
    return [
        dict(r)
        for r in db.execute(
            f"""SELECT brief,revision,created,day,total,answered,resolved,kind,meeting!='' AS handed,
                     {DEMO} AS demo FROM brief_versions WHERE project=? ORDER BY brief,revision""",
            (project,),
        )
    ]


def append(rows, start, end, blocks, stats):
    from .report import CST

    current = {}
    opened = issued = written = handed = samples = 0
    for x in rows:
        d = dt.datetime.fromtimestamp(x["created"], CST).date()
        if d > end:
            continue
        if x["demo"]:
            samples += int(d >= start and x["revision"] == 1)
            continue
        current[x["brief"]] = x
        if d >= start:
            opened += int(x["revision"] == 1)
            issued += int(x["kind"] == "回收答复")
            written += int(x["kind"] == "现场记录")
            handed += int(x["handed"])
    active = [x for x in current.values() if not x["handed"]]
    if not (opened or issued or written or handed or active or samples):
        return
    missing = sum(x["total"] - x["answered"] for x in active)
    need = sum(x["answered"] - x["resolved"] for x in active)
    ready = sum(x["resolved"] for x in active)
    due = sum(x["day"] <= end.isoformat() and x["resolved"] < x["total"] for x in active)
    stats["briefs"] = dict(
        opened=opened,
        imports=issued,
        notes=written,
        handed=handed,
        sample=samples,
        active=len(active),
        due=due,
        missing=missing,
        evidence=need,
        answered=ready,
    )
    if current and (opened or issued or written or handed or active):
        blocks.append(
            (
                "p",
                f"本期新建访谈提纲 {opened} 份，现场记录或更正 {written} 次，采纳回传表 {issued} 次，转入访谈草稿 {handed} 份。期末仍有 {len(active)} 份未转入，其中 {due} 份已到访谈日且仍有未决项。未转入提纲中 {missing} 题未答、{need} 题需补证、{ready} 题已答复。答复仍需核对字段口径。",
            )
        )
    if samples:
        blocks.append(("p", f"另有 {samples} 份会前提纲练习，未计入正式访谈。"))


def collect(db, project, q, inbox, today, limit, append):
    soon = (dt.date.fromisoformat(today) + dt.timedelta(days=7)).isoformat()
    rows = db.execute(
        f"""WITH heads AS (
        SELECT id,brief,title,tab,day,revision,total,answered,resolved,meeting,created,actor,{DEMO} demo
        FROM brief_versions b WHERE project=:project AND NOT EXISTS (
            SELECT 1 FROM brief_versions x WHERE x.project=b.project AND x.brief=b.brief AND x.revision>b.revision)
        ) SELECT * FROM heads
        WHERE (:q='' OR instr(lower('会前提纲 '||id||' '||brief||' '||title||' '||tab||' '||day||' '||actor),:q)>0)
        AND (NOT :inbox OR (NOT demo AND meeting='' AND (day<=:soon OR answered>resolved)))
        ORDER BY (:inbox AND day<=:today AND resolved<total) DESC,created DESC,id LIMIT :size""",
        dict(q=q, project=project, inbox=inbox, soon=soon, today=today, size=limit),
    )
    for r in rows:
        waiting = r["total"] - r["answered"]
        needs = r["answered"] - r["resolved"]
        past = r["day"] <= today and r["resolved"] < r["total"]
        action = "已转草稿" if r["meeting"] else "补充依据" if needs else "待答复" if waiting else "待整理"
        meta = f"{r['day']} · {r['tab']} · R{r['revision']} · 未答 {waiting} · 需补证 {needs}"
        append("brief", r["id"], r["title"], meta, action, r["created"], 1 if past else 3)
