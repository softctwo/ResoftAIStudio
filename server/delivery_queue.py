"""Project landing queue. Preserve inbox permissions and keep inactive drafts separate."""

import datetime as dt
from collections import Counter

from . import brief_progress, implementation_queue as implementation


def drafts(db, project, q, today, cap):
    soon = (dt.date.fromisoformat(today) + dt.timedelta(days=7)).isoformat()
    for kind, sql in implementation.QUERIES.items():
        # No payloads. A failed trial or a register that needs attention
        # remains exclusively in the inbox, even if that list is paginated.
        query = f"""WITH heads AS ({sql.replace("?", ":project")})
            SELECT * FROM heads WHERE state='草稿' AND NOT ({implementation.ATTENTION})
            AND (:q='' OR instr(lower(:label||' '||title||' '||owner||' '||tag||' '||id||' '||state||' '||due),:q)>0)
            ORDER BY updated DESC,id LIMIT :size"""
        for row in db.execute(
            query,
            dict(project=project, q=q, label=implementation.LABELS[kind], kind=kind, soon=soon, size=cap),
        ):
            parts = [f"R{row['revision']}", row["owner"], row["tag"]]
            if kind == "rulebook":
                parts.append("待验证")
            elif row["amount"] is not None:
                parts.append(f"{implementation.NOUN[kind]} {row['amount']}")
            yield dict(
                kind=kind,
                id=row["id"],
                title=row["title"],
                meta=" · ".join(filter(None, parts)),
                action="草稿",
                updated=row["updated"],
                demo=bool(row["demo"]),
                rank=4,
            )
    query = f"""WITH heads AS ({brief_progress.HEADS})
        SELECT * FROM heads WHERE meeting='' AND NOT ({brief_progress.ATTENTION})
           AND {brief_progress.MATCH}
           ORDER BY created DESC,id LIMIT :size"""
    for row in db.execute(query, dict(project=project, q=q, soon=soon, size=cap)):
        yield dict(
            kind="brief",
            id=row["id"],
            title=row["title"],
            meta=f"R{row['revision']} · {row['day']} · 已答 {row['answered']}/{row['total']}",
            action="筹备中",
            updated=row["created"],
            demo=bool(row["demo"]),
            rank=4,
        )


def snapshot(db, project, items, q, today, limit):
    # Each type can have a different count. Signal a genuine extra record
    # instead of claiming truncation when the last row happens to meet a cap.
    def window(rows):
        count = Counter()
        result = []
        for item in rows:
            k = item["kind"]
            if k == "case":
                continue  # Open issues are independently counted and assigned on the right.
            count[k] += 1
            if count[k] <= limit:
                result.append(item)
        return dict(items=result, more=sorted(k for k, n in count.items() if n > limit))

    todo = window(sorted(items, key=lambda v: (v["rank"], -v["updated"], v["kind"], v["id"])))
    copies = window(
        sorted(drafts(db, project, q, today, limit + 1), key=lambda v: (-v["updated"], v["kind"], v["id"]))
    )
    return dict(todo=todo, drafts=copies, limit=limit)
