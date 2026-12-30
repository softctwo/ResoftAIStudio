"""Reconcile the exact promoted output twice when necessary. Never overwrite the historical filing."""

from __future__ import annotations

import json
import time
from . import batch_filing, batches, delta_facts, delta_review, delta_store, etl_design, extracts, materials
from . import reconciliation as rec, source_trial, standard_spec as spec, standards
from . import operations, trial_assembly, trial_baseline, trial_transfer


OPS = {"trialRetestPlan", "trialRetest"}


def receipts(db, report, revision):
    rows = db.execute(
        """SELECT a.*,r.state,r.step,r.sha,r.config,r.review,r.summary,r.family,r.parent,
                        r.revision AS edition,r.demo FROM trial_retests a
                        JOIN batch_runs r ON r.id=a.batch AND r.project=a.project
                        WHERE a.report=? AND a.revision<=? ORDER BY a.rowid""",
        (report, revision),
    )
    result = []
    for r in rows:
        plan = json.loads(r["payload"])
        if (
            r["stamp"] != spec.digest(plan)
            or plan["configHash"] != spec.digest(json.loads(r["config"]))
            or bool(r["demo"]) != plan["demo"]
            or plan["parent"] != r["parent"]
            or plan["family"] != r["family"]
            or plan["edition"] != r["edition"]
            or any(plan[k] != r[k] for k in ("batch", "project", "report", "revision"))
        ):
            raise ValueError("转版复测回执或比对参数已变化，请核实备份")
        result.append(
            plan
            | dict(state=r["state"], step=r["step"], sha=r["sha"], diff=json.loads(r["summary"]).get("diff"))
        )
    return result


def active(history, revision):
    return [v for v in history if v["revision"] == revision and v["state"] not in ("failed", "cancelled")]


def output(service, db, project, row, data):
    edition = trial_transfer.receipt(db, row["id"], row["current"])
    if not edition or edition["revision"] != row["current"] or edition["investigation"] != row["digest"]:
        raise ValueError("请先按本版核准的补访答复转版并完成联调")
    if edition["merge"] and not edition.get("assembly"):
        raise ValueError("原批次使用合并材料，须覆盖原有所有分支，不能只用新联调的单个场景复测")
    if edition["state"] != "ready" or not edition["output"]:
        raise ValueError("转版联调未通过，请先核实联调结果")
    run = extracts._get(db, project, edition["run"])
    doc = materials.get(db, project, edition["output"])
    cfg = json.loads(run["config"])
    proof = data["proof"]
    inputs = source_trial.rebuild(service, db, project, data["facts"], proof, proof["form"]["trialRef"])
    result = inputs[-1]
    if (
        doc.get("extractId") != run["id"]
        or doc["sha"] != result["outputDigest"]
        or result["stamp"] != edition["result"]
        or cfg["bindings"] != result["bindings"]
        or any(cfg[k] != edition[k] for k in ("scene", "version", "digest", "date"))
    ):
        raise ValueError("转版结果与原试算的输出、版本或源表绑定不一致")
    book = etl_design.Workbook.load(service, project, cfg, hints=False)
    if book.digest != edition["digest"] or extracts._sql(book.scene(cfg["scene"]).require()) != cfg["sql"]:
        raise ValueError("转版程序或工作簿摘要发生变化")
    materials.verify(service, project, doc)
    with extracts.evidence(service, project, run):
        pass
    if edition.get("assembly"):
        return (edition, *trial_assembly.product(service, db, project, edition, doc))
    return edition, doc, run["sha"], json.loads(run["summary"])["rows"]


def linked(service, db, project, history, edition, doc, run_sha):
    for item in history:
        if (
            item["left"] != delta_facts.snapshot(doc)
            or item["run"] != edition["run"]
            or item["runSha"] != run_sha
            or item["investigation"] != edition["investigation"]
        ):
            raise ValueError("复测与改版依据不一致")
        batch = batches._run(db, project, item["batch"], True)
        batches._latest(db, batch)
        batches.verify_result(service, project, batch)
        for side, material in batches._docs(db, project, json.loads(batch["config"])).items():
            if item[side] != delta_facts.snapshot(material):
                raise ValueError("转版复测所用材料已变化")
            materials.verify(service, project, material)
        if item.get("priorTest") and item["priorTest"] != dict(
            batch=history[0]["batch"], sha=history[0]["sha"]
        ):
            raise ValueError("原基准复测结果与更正时的依据不一致")


def prepare(service, db, project, row, data, body):
    facts = data["facts"]
    proof = data["proof"]
    run = facts["run"]
    original, prior, _, children = source_trial.origin(db, project, facts)
    base = json.loads(original["config"])
    edition, doc, run_sha, rows = output(service, db, project, row, data)
    route = proof["form"]["route"]
    history = receipts(db, row["id"], row["current"])
    live = active(history, row["current"])
    correction = body.get("phase") == "correction"
    if body.get("phase") not in ("original", "correction"):
        raise ValueError("请选择原基准复测或获准更正")
    if correction and route != delta_review.ROUTES[3]:
        raise ValueError("本次未复核更正基准，不能更换历史材料")
    if len(live) != int(correction):
        raise ValueError("请先对原基准复测，同一轮复测不能重复提交")
    latest = delta_store.available(db, project, run)
    if latest["id"] != (live[0]["batch"] if live else row["run"]):
        raise ValueError("原系列已有其他复测，请刷新并按最新批次处理")
    linked(service, db, project, live, edition, doc, run_sha)
    left = base["left"] | dict(id=doc["id"])
    extra = dict(merged=edition.get("merged", ""), branchCount=len(children))
    corrected = base | dict(left=left)
    if correction:
        right = body.get("right")
        if not isinstance(right, dict):
            raise ValueError("请选择独立的历史更正文件")
        material = materials.get(db, project, right.get("id"))
        if right.get("sha") != material["sha"]:
            raise ValueError("更正材料摘要已变化")
        reference = rec.required(body.get("authorization", ""), 240, "请登记历史更正授权或回执位置")
        corrected.update(
            name=("历史更正 · " + base["name"])[:96],
            right=base["right"] | dict(id=material["id"]),
        )
        extra.update(authorization=reference, priorTest=dict(batch=live[0]["batch"], sha=live[0]["sha"]))
    elif "right" in body or "authorization" in body:
        raise ValueError("原基准复测不能修改历史材料")
    cfg = rec.configure(db, project, corrected)
    batch_filing.inherit(cfg, base)
    if cfg["sameSource"] or doc["sha"] == prior["sha"]:
        raise ValueError("两侧材料同源或改版产出未变化，请核实取数")
    if delta_facts.signature(dict(config=spec.dump(cfg))) != delta_facts.signature(original):
        raise ValueError("核对口径发生变化")
    if correction:
        sources = [b for child in children for b in json.loads(child["config"])["bindings"]]
        extra["impact"] = trial_baseline.inspect(service, db, project, data, base, cfg, sources)
    right = materials.get(db, project, cfg["right"]["id"])
    plan = dict(
        project=project,
        report=row["id"],
        revision=row["current"],
        investigation=row["digest"],
        original=row["run"],
        originalSha=run["sha"],
        run=edition["run"],
        runSha=run_sha,
        version=edition["version"],
        scene=edition["scene"],
        target=edition["target"],
        route=route,
        phase=body["phase"],
        date=run["date"],
        keys=cfg["keys"],
        value=cfg["value"],
        units=cfg["units"],
        tolerance=cfg["tolerance"],
        left=delta_facts.snapshot(doc),
        right=delta_facts.snapshot(right),
        previous=run["docs"]["right"],
        rows=rows,
        selected=len(facts["items"]),
        demo=run["demo"],
        configHash=spec.digest(cfg),
        attempt=len(history) + 1,
        **extra,
    )
    plan["token"] = spec.digest(["trial-retest-v1", plan])
    return plan, dict(config=cfg) if correction else dict(parent=row["run"], left=left)


def handle(service, body, person):
    from . import deltas

    save = body["op"] == "trialRetest"
    project = rec.required(body.get("project"), 50)
    if person:
        person.require(project, "batch")
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE" if save else "BEGIN")
        operations._require_project(db, project)
        row = delta_store.old_version(db, project, body)
        if not row or row["state"] != "待验证":
            raise ValueError("请从已转版且待验证的调查提交复测")
        data = deltas.package(service, db, project, row, dict(op="verify"))
        plan, request = prepare(service, db, project, row, data, body)
        if not save:
            return plan
        standards.confirm(body, plan["token"])
        note = rec.required(body.get("reason", ""), 120, "请填写复测说明")
        actor = delta_store.actor(body, person)
        key = batches.enqueue(
            db,
            project,
            request | dict(actor=actor),
            4 if plan["demo"] else 0,
            reuse_filing=plan["phase"] == "correction",
        )
        batch = batches._run(db, project, key)
        if (
            spec.digest(json.loads(batch["config"])) != plan["configHash"]
            or bool(batch["demo"]) != plan["demo"]
        ):
            raise ValueError("提交时口径或演练分类变化，请重新预检")
        receipt = plan | dict(
            actor=actor,
            reason=note,
            batch=key,
            created=int(time.time()),
            family=batch["family"],
            parent=batch["parent"],
            edition=batch["revision"],
        )
        db.execute(
            "INSERT INTO trial_retests VALUES(?,?,?,?,?,?)",
            (project, row["id"], row["current"], key, spec.dump(receipt), spec.digest(receipt)),
        )
        batches.log(db, key, actor, "补访转版复测", f"调查 {row['id'][:12]} · V{plan['version']} · " + note)
    try:
        service.workers.submit(batches.execute, service, project, key)
    except RuntimeError:
        with service.db() as db:
            message = "复测队列已停止，请刷新后重新预检"
            db.execute(
                "UPDATE batch_runs SET state='failed',step=?,completed=? WHERE project=? AND id=? AND state='queued'",
                (message, int(time.time()), project, key),
            )
            batches.log(db, key, "核对智能体", "排队失败", message)
        raise ValueError(message) from None
    return receipt


def verify(service, db, project, row, data, later):
    edition = trial_transfer.receipt(db, row["id"], row["current"])
    if (
        not edition
        or edition["revision"] != row["current"]
        or (edition["merge"] and not edition.get("assembly"))
    ):
        return
    history = active(receipts(db, row["id"], row["current"]), row["current"])
    if (
        len(history) != 1 + int(later["replacement"])
        or history[-1]["batch"] != later["id"]
        or history[-1]["sha"] != later["sha"]
    ):
        raise ValueError("请使用核准改版对应的完整复测记录，不得替换为其他批次")
    edition, doc, run_sha, _ = output(service, db, project, row, data)
    linked(service, db, project, history, edition, doc, run_sha)
    data["retestTrail"] = [
        dict(batch=v["batch"], sha=v["sha"], token=v["token"], phase=v["phase"]) for v in history
    ]
