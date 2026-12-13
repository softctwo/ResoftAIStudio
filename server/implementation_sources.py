"""Versioned evidence from discovery, rules, investigations and supplemental registers."""

from __future__ import annotations
import hashlib
import json
from . import (
    batches,
    deltas,
    delta_store,
    ledger_store,
    materials,
    meetings,
    rulebooks,
    implementation_history,
)

KINDS = set(implementation_history.LABELS)


def heads(db, table, fields, project):
    return db.execute(
        f"""SELECT {fields} FROM {table} r WHERE project=? AND revision=(
        SELECT max(x.revision) FROM {table} x WHERE x.project=r.project AND x.series=r.series)
        ORDER BY created DESC,rowid DESC""",
        (project,),
    )


def _book_hashes(db, project):
    seen = {}
    for row in db.execute(
        """SELECT version,data FROM mapping_books WHERE project=? AND version IN
       (SELECT version FROM meeting_revisions WHERE project=? AND version IS NOT NULL)""",
        (project, project),
    ):
        seen[row["version"]] = hashlib.sha256(row["data"]).hexdigest()
    return seen


def records(db, project, groups, current_mapping):
    from .dossier_sources import _entry

    if "meeting" in groups:
        hashes = _book_hashes(db, project)
        for r in heads(db, "meeting_revisions", meetings.META, project):
            n = r["version"]
            ready = r["state"] == "已入版" and n in hashes and not r["pending"]
            note = f" · 工作簿 V{n}" if n else ""
            check = db.execute(
                "SELECT state,demo,revision,number FROM meeting_trials WHERE project=? AND series=? ORDER BY number DESC LIMIT 1",
                (project, r["series"]),
            ).fetchone()
            if check:
                result = (
                    "待重验"
                    if r["pending"] or (r["state"] == "草稿" and check["revision"] < r["revision"])
                    else check["state"]
                )
                note += f" · 验算第 {check['number']} 轮{result}"
            yield _entry(
                "meeting",
                r["series"],
                r["id"],
                r["title"],
                "R" + str(r["revision"]),
                f"{r['state']} · {r['fields']} 个字段 · 待追问 {r['pending']} 项" + note,
                r["created"],
                raw=[dict(r), hashes.get(n), current_mapping],
                blocks=[] if ready else ["核实待追问字段并复核归档到工作簿"],
                warnings=["当前工作簿已有后续版本，请核实是否改变访谈口径"]
                if ready and n != current_mapping
                else [],
                sample=r["tab"] in ("RPT_LOAN_TRACE", "RPT_LOAN_REL")
                or "合成练习" in r["title"]
                or bool(check and check["demo"]),
            )
    if "rulebook" in groups:
        for r in heads(db, "rule_editions", rulebooks.META, project):
            blocked = []
            if r["state"] != "已发布":
                blocked.append("请核实规则发布或停用状态")
            else:
                try:
                    rulebooks.check_live(db, project, rulebooks.get(db, project, r["id"]), r["start"])
                except (ValueError, KeyError) as e:
                    blocked.append(str(e))
            yield _entry(
                "rulebook",
                r["series"],
                r["id"],
                r["title"],
                "R" + str(r["revision"]),
                f"{r['state']} · {r['nrules']} 条规则 · {r['ncases']} 个用例 · {r['start'] or '待定'} 至 {r['end'] or '未限定'}",
                max(r["created"], r["reviewed"]),
                raw=[dict(r), blocked],
                blocks=blocked,
                sample=r["demo"],
            )
    if "delta" in groups:
        for r in db.execute(delta_store.HEAD + "ORDER BY d.updated DESC,d.rowid DESC", (project,)):
            yield _entry(
                "delta",
                r["id"],
                r["id"],
                r["title"],
                "R" + str(r["current"]),
                f"{r['state']} · {r['size']} 项 · 核对 V{r['batchRevision']}",
                r["updated"],
                raw=dict(r),
                blocks=[] if r["state"] == "已验证" else ["核实调查状态、复测或处置回执"],
                warnings=["含专项核查事项，交接前请核实传阅权限"] if r["high"] else [],
                sample=r["demo"],
            )
    if "ledger" in groups:
        for r in db.execute(ledger_store.HEAD + "ORDER BY b.updated DESC,b.rowid DESC", (project,)):
            h = ledger_store.header(r, None)
            blocked = []
            if r["state"] != "已发布":
                blocked.append("核实最新台账的发布状态")
            if r["held"]:
                blocked.append("关联调查需重新复核")
            if r["live"] and not h["valid"] and not r["held"]:
                blocked.append("台账材料已停用或到期")
            status = "快照查重" if h["merged"] else "独立登记"
            yield _entry(
                "ledger",
                r["id"],
                r["id"],
                r["name"],
                "R" + str(r["current"]),
                f"{r['state']} · {r['day']} · {status} · 登记 {r['size']} 笔 · 新增 {r['added']} 笔",
                r["updated"],
                raw=h,
                blocks=blocked,
                warnings=[] if h["merged"] else ["独立登记未与系统查重，须单独使用"],
                sample=r["demo"],
            )


def verify(service, db, project, item, checked):
    k, key = item["kind"], item["id"]

    def check(doc):
        if not doc or doc["id"] in checked:
            return
        current = materials.get(db, project, doc["id"])
        if doc["sha"] != current["sha"]:
            raise ValueError("交接依据与项目材料摘要不符")
        materials.verify(service, project, current)
        checked.add(doc["id"])

    if k == "meeting":
        r = meetings.get(db, project, dict(id=key))
        from . import meeting_trials

        meeting_trials.verify(db, project, meetings.unpack(r))
    elif k == "rulebook":
        r = rulebooks.get(db, project, key)
        rulebooks.packet(r)
    elif k == "delta":
        row = delta_store.get(db, project, key)
        packet = deltas.package(service, db, project, row, dict(op="inspect"))
        seen = packet.get("verification", {}).get("later")
        if seen:
            run = batches._run(db, project, seen["id"], True)
            if run["sha"] != seen["sha"]:
                raise ValueError("差异调查的复测依据变化")
            batches.verify_result(service, project, run)
            for doc in batches._docs(db, project, json.loads(run["config"])).values():
                check(doc)
        for doc in packet["facts"]["run"]["docs"].values():
            checked.add(doc["id"])
    elif k == "ledger":
        row = ledger_store.get(db, project, key)
        packet = ledger_store.packet(db, row, row["current"])
        check(packet["proof"]["source"])
        check(packet.get("material"))
