"""Project operations for read-only database analysis and post-ETL evidence."""

from __future__ import annotations

import time

from . import (
    logbook,
    dbx_connector as cx,
    mart_agent,
    mart_books,
    mart_compare,
    mart_export,
    mart_evidence,
    mart_find,
    mart_recheck,
    mart_drill,
    mart_history,
    mart_lookup,
    mart_pair,
    mart_plan,
    mart_query,
)
from . import mart_store as store, operations, rulebooks, standards
from .workbench import checked

RIGHTS = {
    "index": ("internal", ""),
    "status": ("internal", ""),
    "result": ("internal", ""),
    "breakdown": ("internal", ""),
    "inspect": ("batch", "核验只读视图"),
    "find": ("batch", "查找已登记视图和字段"),
    "registration": ("batch", "下载报送系统接入清单"),
    "analyze": ("batch", "分析集市加工口径"),
    "book": ("batch", "核对制度列与授权字段"),
    "history": ("batch", "识别历史报送列"),
    "queryPlan": ("batch", "预览数据库查询"),
    "query": ("batch", "执行只读数据库查询"),
    "lookupPlan": ("batch", "预览单笔跨层追查"),
    "lookup": ("batch", "执行单笔跨层追查"),
    "detailPlan": ("batch", "预览问数分组明细"),
    "followPlan": ("batch", "预览数据库追问"),
    "recheckPlan": ("batch", "预览同口径换批复查"),
    "pairPlan": ("batch", "预览两批逐笔核对"),
    "pair": ("batch", "复算换批差额并配对业务键"),
    "queryBook": ("batch", "导出数据库问数内部底稿"),
    "preview": ("batch", "预检集市联测"),
    "save": ("batch", "保存集市联测方案"),
    "open": ("batch", ""),
    "run": ("batch", "提交集市与报送联测"),
    "cancel": ("batch", "停止集市联测"),
    "ticket": ("issue", "转入项目问题台账"),
    "export": ("internal", "导出集市联测内部底稿"),
}


def _index(service, project, person):
    profiles, error = cx.profiles(project)
    with service.db() as db:
        data = store.catalog(db, project)
        for log in data["logs"]:
            log["operationLabel"] = mart_query.OPS.get(
                log["operation"], log["operation"]
            )
        books = rulebooks.index(db, project, person, dict(state="已发布"))["items"]
    return dict(
        **data,
        profiles=[cx.public(p) for p in profiles],
        drafts={p["id"]: mart_plan.initial(p) for p in profiles},
        books=books,
        error=error,
        notice=cx.query_notice(project, profiles),
    )


def _live(project, preview):
    profile = cx.resolve(project, preview["profile"])
    if cx.digest(profile) != preview["stamp"]:
        raise ValueError("连接配置已变更，请重新预览")
    return profile


def _query_plan(service, project, profile, who, body):
    if "stamp" in body and body["stamp"] != cx.digest(profile):
        raise ValueError("项目字典已变动，请刷新并重新核对视图和字段")
    view = mart_query.with_binding(
        cx.find(profile, body.get("view")), body.get("binding")
    )
    bounds = cx.scope(profile, body.get("scope"))
    intent = mart_query.interpret(view, body.get("question"), body.get("model") is True)
    plan = mart_query.plan(profile, view, bounds, intent)
    proof = dict(
        profile=profile["id"],
        stamp=cx.digest(profile),
        view=view["id"],
        scope=bounds,
        schemaDigest=cx.digest(cx.inspect(profile, [view])),
        plan=plan,
        engine=intent["engine"],
        binding=body.get("binding"),
    )
    with service.db() as db:
        token = store.permit(db, project, who, "query", proof)
    return dict(token=token, **proof)


def _query(service, project, actor, who, body):
    with service.db() as db:
        preview = store.consume(db, project, who, "query", body)
    recheck = "recheck" in preview["plan"]
    if recheck:
        with service.db() as db:
            facts = mart_evidence.verify(db, project, who, body.get("baseline"))
        if facts["id"] != preview["previous"] or not facts["eligible"]:
            raise ValueError("原批次结果已更换，请重新预览复查")
    profile = _live(project, preview)
    view = mart_query.with_binding(
        cx.find(profile, preview["view"]), preview["binding"]
    )
    scoped = cx.scope(profile, preview["scope"])
    plan = preview["plan"]
    if (
        cx.digest(cx.inspect(profile, [view])) != preview["schemaDigest"]
        or mart_query.statement(profile, view, scoped, plan) != plan["sql"]
    ):
        raise ValueError("视图结构发生变化，请重新预览")
    result = mart_query.execute(profile, view, scoped, plan)
    _live(project, preview)
    with service.db() as db:
        key = store.query_log(db, project, actor, preview, result)
        receipt = mart_evidence.issue(
            db, project, who, profile, view, preview, result, key
        )
        answer = dict(id=key, receipt=receipt, **result)
        if recheck:
            answer["comparison"] = mart_recheck.compare(body["baseline"], answer)
            answer["blocked"] = [
                mart_pair.blocked(profile, view, plan, row)
                for row in answer["comparison"]["rows"]
            ]
        else:
            answer.update(
                mart_drill.offer(
                    db, project, who, profile, view, preview, result, receipt["facts"]
                )
            )
    return answer


class Stopped(Exception):
    pass


def _authority(db, person, project):
    if person:
        r = db.execute(
            """SELECT u.enabled,u.admin,r.role FROM team_users u LEFT JOIN team_roles r
                     ON r.member=u.id AND r.project=? WHERE u.id=?""",
            (project, person.id),
        ).fetchone()
        if (
            not r
            or not r["enabled"]
            or not (r["admin"] or r["role"] in ("owner", "engineer", "tester"))
        ):
            raise ValueError("项目联测权限已变更，请重新提交")


def execute(service, project, key, person):
    def progress(label):
        with service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            _authority(db, person, project)
            if not db.execute(
                "UPDATE mart_runs SET step=?,state='running' WHERE project=? AND id=? AND state IN ('queued','running')",
                (label, project, key),
            ).rowcount:
                raise Stopped()

    try:
        progress("核验项目、视图与已发布依据")
        with service.db() as db:
            row = store.get(db, project, key, True)
            frozen = standards.unpack(row["config"])
        profile = _live(project, frozen)
        cfg = mart_plan.prepare(service, profile, store.draft(frozen))
        if cx.digest(cfg) != cx.digest(frozen):
            raise ValueError("检查依据已变化，请重新预检")
        results = mart_compare.run(service, profile, cfg, progress)
        progress("核对规则版本与证据摘要")
        with service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            _authority(db, person, project)
            if store.get(db, project, key)["state"] != "running":
                raise Stopped()
            for view in cfg["bindings"]:
                for bundle in view["checks"]:
                    if bundle["book"]:
                        rulebooks.execution(db, project, bundle["book"])
            store.complete(db, row, cfg, results)
        return
    except Stopped:
        state, note = "cancelled", "已停止，未保存局部结果"
    except ValueError as exc:
        state, note = "failed", str(exc)[:320]
    except Exception as exc:
        state = "failed"
        note = logbook.explain(exc, "联测未完成，请核查沙箱、输入格式和只读视图", "批后联测", key)
    with service.db() as db:
        db.execute(
            """UPDATE mart_runs SET state=?,step=?,completed=? WHERE id=? AND project=?
                    AND state IN ('queued','running','stopping')""",
            (state, note, int(time.time()), key, project),
        )


def _preview(service, project, profile, who, actor, body, save):
    cfg = mart_plan.prepare(service, profile, body.get("draft"))
    with service.db() as db:
        if save:
            return store.save(db, project, actor, cfg)
        token = store.permit(db, project, who, "test", cfg)
    items = [
        dict(
            id=v["id"],
            sql=v["sql"],
            label=v["label"],
            layer=v["layer"],
            unit=v["unit"],
            rules=sum(len(g["plan"]["rules"]) for g in v["checks"]),
            books=[g["title"] for g in v["checks"] if g["book"]],
            unmapped=v["unmapped"],
        )
        for v in cfg["bindings"]
    ]
    return dict(
        token=token,
        views=items,
        mode=cfg["mode"],
        contract=store.contract(cfg),
        scope=cfg["scope"],
        history=cfg["history"],
        metrics=cfg["metrics"],
    )


def handle(service, body, person=None):
    op = checked(body.get("op"), 20)
    project = checked(body.get("project"), 50)
    if op not in RIGHTS or set(body) & {
        "sql",
        "command",
        "binary",
        "path",
        "password",
        "dsn",
        "connection",
        "plan",
    }:
        raise ValueError("本入口仅支持已授权视图和平台生成的操作")
    if person:
        person.require(project, RIGHTS[op][0])
        person.require(project, "internal")
    who = person.id if person else "local"
    actor = person.name if person else checked(body.get("actor", ""), 40) or "本机用户"
    with service.db() as db:
        operations._require_project(db, project)
        if op == "result":
            return store.page(db, project, body)
        if op == "breakdown":
            return store.breakdown(db, project, body)
        if op == "ticket":
            return store.handoff(db, project, actor, body)
        if op == "status":
            return store.receipt(store.get(db, project, body.get("id")))
        if op == "cancel":
            db.execute("BEGIN IMMEDIATE")
            row = store.get(db, project, body.get("id"))
            if row["state"] not in ("queued", "running", "stopping"):
                raise ValueError("联测已结束")
            db.execute(
                "UPDATE mart_runs SET state='stopping',step='等待当前读取结束' WHERE id=?",
                (row["id"],),
            )
            return store.receipt(store.get(db, project, row["id"]))
        if op == "queryBook":
            return mart_evidence.export(db, project, who, body.get("chain"))
        if op == "export":
            return mart_export.export(
                store.get(db, project, body.get("id"), True),
                body.get("structured") is True,
            )
        if op == "open":
            draft = store.get_plan(db, project, checked(body.get("id"), 40))
            _live(project, draft)
            return draft
    if op == "registration":
        from . import dbx_registration

        return standards.download(
            dbx_registration.workbook(project), "mart-registration"
        )
    if op == "index":
        return _index(service, project, person)
    if op == "pairPlan":
        return mart_pair.preview(service, project, who, body)
    if op == "pair":
        with service.db() as db:
            preview = store.consume(db, project, who, "pairs", body)
        profile = _live(project, preview)
        result = mart_pair.execute(profile, preview)
        _live(project, preview)
        view = mart_query.with_binding(
            cx.find(profile, preview["view"]), preview["binding"]
        )
        log = dict(preview, plan=dict(operation="换批逐笔解释"))
        with service.db() as db:
            key = store.query_log(db, project, actor, log, result)
            receipt = mart_evidence.issue(
                db, project, who, profile, view, preview, result, key
            )
        return dict(id=key, receipt=receipt, **result)
    if op == "recheckPlan":
        return mart_drill.recheck(service, project, who, body)
    if op == "followPlan":
        return mart_drill.follow(service, project, who, body)
    if op == "detailPlan":
        return mart_drill.preview(service, project, who, body)
    if op == "lookup":
        with service.db() as db:
            preview = store.consume(db, project, who, "lookup", body)
        result = mart_lookup.execute(_live(project, preview), preview)
        _live(project, preview)
        # The audit retains counts, scope, view IDs and digest. No literal
        # question, key, workbook or returned row belongs in the query log.
        log = dict(
            preview,
            view=" / ".join(v["id"] for v in preview["bindings"]),
            plan=dict(operation="跨层追查"),
        )
        with service.db() as db:
            key = store.query_log(db, project, actor, log, result)
        return dict(id=key, **result)
    if op == "query":
        return _query(service, project, actor, who, body)
    if op == "run":
        with service.db() as db:
            cfg = store.consume(db, project, who, "test", body)
        _live(project, cfg)
        with service.db() as db:
            job = store.enqueue(db, project, actor, cfg)
        service.workers.submit(execute, service, project, job["id"], person)
        return job
    profile = cx.resolve(project, checked(body.get("profile"), 48))
    if op == "book":
        with service.db() as db:
            return mart_books.propose(db, profile, body)
    if op == "find":
        return mart_find.find(profile, body)
    if op == "inspect":
        selected = [cx.find(profile, i) for i in cx._unique(body.get("views"), 10)]
        return dict(schema=cx.inspect(profile, selected), stamp=cx.digest(profile))
    if op == "analyze":
        if "bindings" in body:
            bindings = body["bindings"]
            selected = cx._unique(body.get("views"), 10)
            if not isinstance(bindings, dict) or set(bindings) != set(selected):
                raise ValueError("请按本次选定视图核对各层业务字段")
            profile = profile | dict(
                views=[
                    mart_query.with_binding(cx.find(profile, vid), bindings[vid])
                    for vid in selected
                ]
            )
        return mart_agent.analyze(
            profile,
            body.get("views"),
            body.get("excerpt", ""),
            body.get("model") is True,
        )
    if op == "history":
        if body.get("mode") != "history":
            raise ValueError("首次报送不读取历史材料")
        layer = checked(body.get("layer"), 10)
        return mart_history.peek(
            service,
            profile,
            cx.scope(profile, body.get("scope")),
            layer,
            body.get("source"),
        )
    if op == "lookupPlan":
        preview = mart_lookup.prepare(profile, body)
        with service.db() as db:
            key = store.permit(db, project, who, "lookup", preview)
        return dict(token=key, **preview)
    if op == "queryPlan":
        return _query_plan(service, project, profile, who, body)
    return _preview(service, project, profile, who, actor, body, op == "save")
