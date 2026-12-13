"""Review a selected set of independent remedies with one pass over each source edition."""

from __future__ import annotations
from . import govern_cohort, govern_evidence, govern_store as store

LIMIT = 300


def preflight(service, db, r, body, who):
    b = store.require_active(db, r)
    versions = body.get("versions")
    if not isinstance(versions, dict) or not 1 <= len(versions) <= LIMIT:
        raise ValueError(f"每批请选择 1 至 {LIMIT} 个待复测分组")
    tasks = store.items(db, r)
    items = []
    for code, version in versions.items():
        item = tasks.get(code)
        if not item or type(version) is not int or item["version"] != version or item["status"] != "待复测":
            raise ValueError("选择的整改项已发生变化或不在待复测状态，请刷新清单后核对")
        items.append(item)
    verified = govern_cohort.reconcile(service, db, r, b["dimension"], items)
    executor = (
        who[1]
        and db.execute(
            "SELECT 1 FROM team_submission WHERE project=? AND task=? AND member=?",
            (r["project"], r["id"], who[1]),
        ).fetchone()
    )
    rows = []
    for item in items:
        proof = verified[item["code"]]
        flags = list(proof["blocks"])
        if who[1] and item["author"] == who[1]:
            flags.append("请由反馈提交人以外的成员核验")
        if executor:
            flags.append("请由复测执行人以外的成员核验")
        rows.append(dict(item=store.public(item), proof=proof, blocks=flags, ready=not flags))
    return dict(
        rows=rows,
        ready=sum(e["ready"] for e in rows),
        total=sum(e["proof"]["total"] for e in rows),
        passed=sum(e["proof"]["counts"]["passed"] for e in rows),
    )


def handle(service, db, r, body, person):
    from . import govern

    who = store.actor(body, person)
    plan = preflight(service, db, r, body, who)
    if body["op"] == "govAudit":
        return plan
    proofs = body.get("proofs")
    if (
        not isinstance(proofs, dict)
        or proofs.keys() != body["versions"].keys()
        or body.get("confirmed") is not True
    ):
        raise ValueError("请选择并确认逐组核验范围和依据")
    for row in plan["rows"]:
        if not row["ready"]:
            raise ValueError("所选范围含未通过或需其他成员核验的分组，本批未写入")
        if proofs.get(row["item"]["code"]) != row["proof"]["digest"]:
            raise ValueError("核验依据已变更，请重新核对")
    db.rollback()
    db.execute("BEGIN IMMEDIATE")
    latest = govern_evidence.latest(db, r["project"], r["id"], current=True)
    if latest["sha"] != r["sha"]:
        raise ValueError("最新底稿摘要变化，请重新复核")
    for row in plan["rows"]:
        code = row["item"]["code"]
        sign = dict(
            code=code,
            version=body["versions"][code],
            decision="核验",
            confirmed=True,
            note=body.get("note"),
            digest=proofs[code],
        )
        task = govern.resolve(db, latest, sign)
        govern.review(db, latest, task, sign, who, row["proof"])
    return dict(updated=len(plan["rows"]), total=plan["total"])
