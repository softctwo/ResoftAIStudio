"""From an observed reconciliation discrepancy to a controlled resolution, scoped to one project."""

from __future__ import annotations

import json
from . import (
    batches,
    delta_facts as evidence,
    delta_review as review,
    delta_store as store,
    delta_lookup,
    delta_fields,
    delta_mapping,
    source_trial,
    trial_response,
    trial_transfer,
    trial_retest,
    delta_replay,
    delta_reuse,
    materials,
    operations,
    team,
)
from .reconciliation import required


DECISIONS = {"approve", "reject", "withdraw", "void", "verify"}
WRITES = DECISIONS | {"save", "submit", "reusePublish", "reuseLink"}


def candidates(db, project):
    items = []
    for r in db.execute(
        "SELECT * FROM batch_runs WHERE project=? AND state='ready' ORDER BY created DESC,rowid DESC",
        (project,),
    ):
        info = batches._info(r)
        summary = json.loads(r["summary"])
        info.update(
            groupDiff=summary.get("groupDiff", 0), removed=summary.get("changes", {}).get("已移除", 0)
        )
        if info["diff"] or info["groupDiff"] or info["removed"]:
            items.append(info)
    return items


def package(service, db, project, row, body):
    original = store.packet(db, row["id"], row["current"])
    frozen = original["facts"]
    run = frozen["run"]
    src = dict(run=run["id"], view=run["view"], keys=[v["k"] for v in frozen["items"]])
    if "quality" in run:
        src["quality"] = run["quality"]["pin"]
    facts = evidence.prepare(service, db, project, src, verify=True)
    if facts["stamp"] != frozen["stamp"]:
        raise ValueError("原始比对证据已有变化，请核实")
    # Never validate an edited decision, only the stored file, text and explicit evidence.
    proof = original["proof"]
    delta_replay.remember(proof)
    if body["op"] == "approve":
        test = review.inspect(
            service, db, project, facts, proof["form"], verify=True, prior_alert=row["high"]
        )
        if test["missing"] or test["digest"] != proof["digest"]:
            raise ValueError("调查依据或预检条件变化，请退回重提")
    else:
        review.references(service, db, project, proof["form"]["references"], True)
        if proof.get("mapTrace"):
            delta_mapping.validate(db, project, facts, proof["form"]["mappingRef"])
        if proof.get("replayTrace"):
            delta_replay.validate(service, db, project, facts, proof["mapTrace"], proof["form"]["replayRef"])
        if proof.get("trialTrace"):
            current = source_trial.validate(service, db, project, facts, proof, proof["form"]["trialRef"])
            if current != proof["trialTrace"]:
                raise ValueError("取数试算结果已变化，请重新核实")
        if proof.get("replyTrace"):
            reply = trial_response.read(service, db, project, proof["form"]["trialReply"])
            inputs = source_trial.rebuild(service, db, project, facts, proof, proof["form"]["trialRef"])
            if trial_response.link(facts, proof["trialTrace"], reply, inputs) != proof["replyTrace"]:
                raise ValueError("补访答复与已复核的依据不一致")
        for stage in proof.get("fieldTrace", {}).get("sources", []):
            doc = materials.get(db, project, stage["material"])
            if doc["sha"] != stage["sha"]:
                raise ValueError("字段底稿校验已变化，请核实")
            materials.verify(service, project, doc)
    return original


def finalize(service, db, project, row, person, body):
    op = body["op"]
    if not row or row["state"] in store.CLOSED:
        raise ValueError("调查已结束，不能重复操作")
    if body.get("confirmed") is not True:
        raise ValueError("请核实范围后确认处理")
    required(body.get("note", ""), 1200, "请留下处理意见和核实依据")
    state = row["state"]
    if (
        op in ("approve", "reject", "withdraw")
        and state not in store.PENDING
        and not (op == "reject" and state == "待验证")
    ):
        raise ValueError("请先提交复核")
    if op == "verify" and state != "待验证":
        raise ValueError("仅能对已经复核的调查进行验证")
    if op == "withdraw" or op == "void" and not row["control"]:
        if person and person.id != row["editor"]:
            raise team.Denied("仅当前编制人可以撤回或取消草稿")
    elif not store.independent(db, row["id"], person):
        raise team.Denied("请由未参与撰写的其他授权成员核实")
    if op in ("approve", "verify") or op == "void" and row["control"]:
        if row["high"] or op == "void":
            required(body.get("receipt", ""), 240, "请登记专项核查结论或作废批准凭据的存放位置")
        if op == "void" and person:
            person.require(project, "accept")
    if op in ("approve", "verify"):
        data = package(service, db, project, row, body)
        store.available(db, project, data["facts"]["run"])
        if op == "approve" and body.get("allowTrial") is True:
            trial_transfer.consent(row, data, person, body)
    else:
        data = store.packet(db, row["id"], row["current"])
    if op == "verify":
        facts = data["facts"]
        route = data["proof"]["form"]["route"]
        replacement = ""
        if route == review.ROUTES[3]:
            replacement = required(body.get("retest", ""), 40, "请选择更正后的新批次")
            required(body.get("receipt", ""), 240, "请记录历史更正凭证")
        later = evidence.compare_later(
            service, db, project, facts, verify=True, replacement=replacement, proof=data["proof"]
        )
        if route in (review.ROUTES[0], review.ROUTES[3]):
            if not later or not later["clear"]:
                raise ValueError("最新复测尚未覆盖并消除全部调查项，或仍偏离独立复算。记录移除不作为修复")
            if later["id"] != body.get("retest") or later["sha"] != body.get("sha"):
                raise ValueError("复测依据已更新，请刷新后核对最新结果")
            if "quality" in later and body.get("qualityToken") != later["quality"]["token"]:
                raise ValueError("两侧质量复测依据已更新，请刷新后重新核实")
            trial_retest.verify(service, db, project, row, data, later)
            latest = batches._run(db, project, later["id"], True)
            for doc in batches._docs(db, project, json.loads(latest["config"])).values():
                materials.verify(service, project, doc)
        else:
            required(body.get("receipt", ""), 240, "请填写正式更正回执或经批准的例外凭据位置")
        data["verification"] = dict(route=route, later=later)
    stage = {
        "withdraw": "已撤回",
        "reject": "已退回",
        "approve": "待验证",
        "verify": "已验证",
        "void": "已作废",
    }[op]
    return store.write(db, project, row, data, body, person, stage, op)


def start(service, db, project, body, person):
    op = body["op"]
    row = store.old_version(db, project, body)
    if op in DECISIONS:
        return finalize(service, db, project, row, person, body)
    if (
        op not in delta_lookup.OPS
        and op not in delta_fields.OPS
        and op not in delta_mapping.OPS
        and op not in trial_response.OPS
        and op not in source_trial.OPS
        and op not in delta_replay.OPS
        and op
        not in (
            "analyze",
            "preview",
            "save",
            "submit",
            "template",
            "import",
            "advise",
            "partSheet",
            "partCheck",
        )
    ):
        raise ValueError("未知差异调查操作")
    facts = evidence.prepare(
        service, db, project, body, verify=op in ("analyze", "save", "submit", "replayParts")
    )
    if op == "analyze":
        return dict(
            facts=facts,
            proof=review.inspect(
                service,
                db,
                project,
                facts,
                {
                    "title": (
                        facts["run"]["name"]
                        + " · "
                        + ("质量命中" if "quality" in facts["run"] else facts["items"][0]["reason"])
                        + "调查"
                    )[:120]
                },
            ),
        )
    if facts["stamp"] != body.get("stamp"):
        raise ValueError("所选差异或核对证据已变化，请重新研判")
    if row:
        original = store.packet(db, row["id"], row["current"])
        delta_replay.remember(original["proof"])
        if facts["stamp"] != original["facts"]["stamp"]:
            raise ValueError("修订时不可替换原调查的差异明细")
        if row["state"] not in ("草稿", "已退回", "已撤回"):
            raise ValueError("当前阶段不支持改写调查")
        if person and person.id != row["editor"]:
            raise team.Denied("请由原编制人继续编辑本次调查")
    if op in ("template", "import"):
        from . import delta_files

        if op == "import":
            return delta_files.parse(facts, body)
        return delta_files.template(facts, body)
    raw = body.get("form")
    if op in trial_response.OPS:
        if not isinstance(raw, dict) or "trialRef" not in raw:
            raise ValueError("请先关联取数试算")
        if op == "trialIntake":
            if "trialReply" in raw:
                raise ValueError("已有关联的补访答复，请先解除再换表")
            raw = raw | dict(trialReply=body.get("material"))
        elif op == "trialRemoveReply":
            if "trialReply" not in raw or body.get("confirmed") is not True:
                raise ValueError("请核实解除的答复")
            raw = {k: v for k, v in raw.items() if k != "trialReply"}
    if op == "sourceDetach":
        if not isinstance(raw, dict) or "trialRef" not in raw or body.get("confirmed") is not True:
            raise ValueError("请确认解除取数试算")
        if "trialReply" in raw:
            raise ValueError("请先解除补访答复")
        raw = {k: v for k, v in raw.items() if k != "trialRef"}
    if op == "sourceAttach":
        if not isinstance(raw, dict) or "trialRef" in raw:
            raise ValueError("调查已有试算，请先解除后再关联")
        if body.get("confirmed") is not True:
            raise ValueError("请核对试算及影响范围")
        raw = raw | dict(trialRef=source_trial.pin(body))
    if op == "replayDetach":
        if not isinstance(raw, dict) or "replayRef" not in raw or body.get("confirmed") is not True:
            raise ValueError("请确认解除回放依据")
        raw = {k: v for k, v in raw.items() if k != "replayRef"}
    if op == "mapDetach":
        if not isinstance(raw, dict) or "mappingRef" not in raw or body.get("confirmed") is not True:
            raise ValueError("请先确认要解除引用的取数版本")
        if "replayRef" in raw:
            raise ValueError("请先解除回放依据")
        raw = {k: v for k, v in raw.items() if k != "mappingRef"}
    if op == "fieldDetach":
        # Removal affects the author’s working copy only. A stale source must not trap the editor.
        if not isinstance(raw, dict) or "fieldProof" not in raw or body.get("confirmed") is not True:
            raise ValueError("请先确认要解除引用的字段底稿")
        raw = {k: v for k, v in raw.items() if k != "fieldProof"}
    proof = review.inspect(
        service,
        db,
        project,
        facts,
        raw,
        verify=op in ("save", "submit"),
        prior_alert=bool(row and row["high"]),
    )
    if row and "coverage" in original["proof"] and "coverage" not in proof:
        raise ValueError("本调查已登记逐笔归因，请保留分段核查范围")
    if op in trial_response.OPS:
        if op in ("trialQuestions", "trialReviewSheet"):
            return trial_response.download(service, db, project, facts, proof, op)
        return proof
    if op in source_trial.OPS:
        return source_trial.handle(service, db, project, facts, body, proof)
    if op in delta_replay.OPS:
        return delta_replay.handle(service, db, project, facts, body, proof)
    if op in delta_mapping.OPS:
        return delta_mapping.handle(service, db, project, facts, body, proof)
    if op in delta_fields.OPS:
        return delta_fields.handle(service, db, project, facts, body, proof)
    if op in delta_lookup.OPS:
        return delta_lookup.handle(service, db, project, facts, body, proof)
    if op in ("partSheet", "partCheck"):
        from . import delta_parts_files

        if "coverage" not in proof:
            raise ValueError("请先开启逐笔归因")
        if op == "partSheet":
            return delta_parts_files.template(facts, proof)
        return delta_parts_files.parse(facts, proof, body.get("data"))
    if op == "advise":
        from . import delta_advice

        prior = delta_advice.similar(db, project, facts, proof)
        db.rollback()
        return delta_advice.rank(facts, proof, prior, body.get("model") is True)
    if op == "preview":
        return proof
    store.available(db, project, facts["run"])
    stage = "草稿"
    if op == "submit":
        if proof["missing"]:
            raise ValueError(proof["missing"][0])
        if proof["digest"] != body.get("proof") or body.get("confirmed") is not True:
            raise ValueError("请重新查看复算与归因依据并确认提报")
        stage = "待专项核查" if proof["high"] or row and row["high"] else "待复核"
    return store.write(db, project, row, dict(facts=facts, proof=proof), body, person, stage, op)


def handle(service, body, person=None):
    if body.get("op") in ("proofLines", "proofTrail"):
        from . import delta_trail

        return delta_trail.handle(service, body)
    from . import delta_scan

    with delta_replay.session(person):
        return delta_scan.run(service, lambda: _handle(service, body, person))


def _handle(service, body, person):
    op = required(body.get("op"), 20)
    project = required(body.get("project"), 50)
    if op != body["op"]:
        raise ValueError("无效的调查请求")
    if op in trial_retest.OPS:
        return trial_retest.handle(service, body, person)
    if op in trial_transfer.OPS:
        return trial_transfer.handle(service, body, person)
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE" if op in WRITES else "BEGIN")
        operations._require_project(db, project)
        if op in delta_reuse.OPS:
            return delta_reuse.handle(db, service, project, body, person)
        if op in ("index", "list"):
            result = store.inbox(db, project, body, person)
            if op == "list":
                return result
            docs = [
                dict(r)
                for r in db.execute(
                    "SELECT id,name,sha FROM materials WHERE project=? ORDER BY created DESC,rowid DESC",
                    (project,),
                )
            ]
            return dict(
                **result,
                **review.guide(),
                team=bool(person),
                materials=docs,
                runs=candidates(db, project),
                states=store.STATES,
            )
        if op in ("detail", "excel", "word"):
            row = store.get(db, project, body.get("id"))
            detail = store.detail(service, db, project, row, person, body)
            if op == "detail":
                return detail
            from . import delta_files

            name = db.execute("SELECT name FROM projects WHERE id=?", (project,)).fetchone()[0]
            return delta_files.export(name, detail, op)
        if op == "corrected":
            row = store.get(db, project, body.get("id"))
            d = store.packet(db, row["id"], row["current"])
            if d["proof"]["form"]["route"] != review.ROUTES[3]:
                raise ValueError("当前为其他验证方式")
            return evidence.compare_later(
                service,
                db,
                project,
                d["facts"],
                replacement=required(body.get("retest", ""), 40, "请选择新批次"),
                proof=d["proof"],
            )
        if op in ("patterns", "patternRows", "patternPairs"):
            from . import delta_queue

            return delta_queue.handle(service, db, project, body)
        if op == "assigned":
            run = batches._run(db, project, body.get("run"), True)
            table, _ = evidence.where(json.loads(run["config"]), body.get("view", "results"))
            from .standard_spec import digest

            result = {}
            for k in evidence.source(body):
                ref = digest([project, run["id"], table, k])[:18].upper()
                old = db.execute(
                    """SELECT d.id,d.state,d.title FROM delta_items i JOIN delta_reports d ON i.report=d.id
                  WHERE d.project=? AND i.run=? AND i.token=? AND d.state<>'已作废'""",
                    (project, run["id"], ref),
                ).fetchone()
                if old:
                    result[k] = dict(old)
            return dict(items=result)
        return start(service, db, project, body, person)
