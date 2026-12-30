"""Asynchronous single-material data tests and compliance plans in the project sandbox."""

from __future__ import annotations

import hashlib
import json
import os
import time
from uuid import uuid4

from .bootstrap import install
from . import (
    batches,
    book_reviews,
    logbook,
    materials,
    operations,
    quality_plan,
    quality_wire,
    quality_direct,
    quality_core,
    quality_cases,
    quality_evidence,
    quality_population as population,
    quality_scope,
    scope_returns,
)
from .analysis_tools import _md, _report
from .etl_runtime import dump
from .reconciliation import required
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS quality_runs (
 id TEXT PRIMARY KEY REFERENCES tasks(id),project TEXT NOT NULL REFERENCES projects(id),
 family TEXT NOT NULL, revision INTEGER NOT NULL, parent TEXT NOT NULL, actor TEXT NOT NULL,created INTEGER,
 state TEXT,step TEXT,processed INTEGER DEFAULT 0,completed INTEGER DEFAULT 0,config TEXT NOT NULL,
 fingerprint TEXT NOT NULL,summary TEXT DEFAULT '{}',sha TEXT DEFAULT '',UNIQUE(family,revision)
);
CREATE INDEX IF NOT EXISTS quality_by_project ON quality_runs(project,created);
CREATE TABLE IF NOT EXISTS quality_hits(
 run TEXT NOT NULL REFERENCES quality_runs(id),ticket TEXT NOT NULL REFERENCES cases(id),
 rule TEXT NOT NULL,amount INTEGER NOT NULL,prior INTEGER NOT NULL,PRIMARY KEY(run,rule),UNIQUE(run,ticket)
);
CREATE INDEX IF NOT EXISTS quality_ticket ON quality_hits(ticket);
"""


def init(db):
    from . import govern_store, govern_packets

    from . import cross_edition

    install(db, SCHEMA)
    install(db, scope_returns.SCHEMA)
    install(db, govern_store.SCHEMA)
    install(db, govern_packets.SCHEMA)
    install(db, cross_edition.SCHEMA)
    now = int(time.time())
    db.execute(
        """UPDATE quality_runs SET state='cancelled',step='已停止测试',completed=?
      WHERE state='stopping'""",
        (now,),
    )
    db.execute(
        """UPDATE tasks SET status='failed',summary='已停止测试' WHERE id IN (
          SELECT id FROM quality_runs WHERE state='cancelled' AND completed=?)""",
        (now,),
    )
    db.execute(
        """UPDATE quality_runs SET state='queued',step='服务重启，正在从断点继续'
      WHERE state IN ('queued','running')"""
    )
    db.execute(
        """UPDATE tasks SET status='running',summary='',filename='',result='{}' WHERE id IN (
          SELECT id FROM quality_runs WHERE state='queued' AND step='服务重启，正在从断点继续')"""
    )


def _get(db, project, key):
    row = db.execute(
        "SELECT * FROM quality_runs WHERE project=? AND id=?", (project, checked(key, 40))
    ).fetchone()
    if not row:
        raise ValueError("当前项目中找不到这轮测试")
    return row


def _view(db, r, detail=False):
    cfg = json.loads(r["config"])
    summary = json.loads(r["summary"])
    data = {
        k: r[k]
        for k in (
            "id",
            "family",
            "parent",
            "revision",
            "actor",
            "created",
            "completed",
            "state",
            "step",
            "processed",
            "sha",
        )
    }
    data.update(
        name=cfg["plan"]["name"],
        kind=cfg["plan"]["kind"],
        file=cfg["name"],
        demo=cfg["demo"],
        issues=summary.get("issues", 0),
        rows=summary.get("rows", 0),
        rules=len(cfg["plan"]["rules"]),
    )
    if cfg["plan"]["kind"] == "cross":
        from . import cross_edition

        data["regime"] = cross_edition.status(db, r["project"], r["id"], cfg)
    if detail:
        if cfg["plan"]["kind"] != "cross":
            ref = db.execute("SELECT ticket FROM scope_rechecks WHERE run=?", (r["id"],)).fetchone()
            if ref:
                data["scopeTicket"] = ref[0]
            data["govern"] = quality_cases.governed(db, r["project"], r["family"])
        data.update(
            config=cfg,
            summary=summary if summary else None,
            tickets=quality_cases.linked(db, r),
            latest=quality_cases.newest(db, r),
            series=[
                dict(row)
                for row in db.execute(
                    """SELECT id,revision,state,created,json_extract(summary,'$.issues') issues
                     FROM quality_runs WHERE project=? AND family=? ORDER BY revision""",
                    (r["project"], r["family"]),
                )
            ],
        )
    return data


def _material(service, project, body):
    spec = body.get("source")
    if not isinstance(spec, dict):
        raise ValueError("请选择项目材料")
    if "single" in spec:
        return quality_direct.read(service, project, spec)
    if "wire" in spec:
        return quality_wire.read(service, project, spec)
    with service.db() as db:
        doc = materials.get(db, project, spec.get("id"))
        synthetic = materials.is_exercise(db, project, doc["sha"])
    selection = materials.select(doc, spec)
    with materials.table(service, project, doc, selection) as (headers, rows):
        next(rows)
    return dict(source=selection, headers=headers, name=doc["name"], sha=doc["sha"], demo=synthetic)


def _review(db, project, body, cfg):
    parent = checked(body.get("parent", ""), 40)
    headers = cfg["headers"]
    if parent:
        if "mirror" in body:
            raise ValueError("复测沿用初测来源，不能另换对侧计划")
        prior = _get(db, project, parent)
        if prior["state"] != "ready" or quality_cases.newest(db, prior) != parent:
            raise ValueError("请从最新一轮已完成的测试发起复测")
        old = json.loads(prior["config"])
        if old["plan"]["kind"] == "cross":
            raise ValueError("请从跨表勾稽发起复测")
        if old["demo"] != cfg["demo"]:
            raise ValueError("合成演练和项目材料不可混用于同一轮次系列")
        if set(old["headers"]) != set(headers):
            raise ValueError("复测须保留同一份列定义，允许调整顺序。若结构变化请另建计划")
        if "plan" in body and quality_core.prepare(body["plan"], headers) != old["plan"]:
            raise ValueError("复测必须沿用初测的完整规则、口径和业务键")
        cfg["plan"] = old["plan"]
        from . import quality_sweep

        if sweep := quality_sweep.plan(db, project, old, cfg):
            cfg["sweep"] = sweep
        if "book" in body:
            raise ValueError("复测按初测锁定的规则来源执行，不可替换发文版本")
        if old.get("book"):
            cfg["book"] = old["book"]
        if old.get("mirror"):
            cfg["mirror"] = old["mirror"]
    elif "mirror" in body:
        from . import quality_mirror

        quality_mirror.bind(db, project, body, cfg)
    elif "book" in body:
        from . import rulebooks

        reference, published = rulebooks.execution(db, project, body.get("book"))
        if reference["demo"] and not cfg["demo"]:
            raise ValueError("合成发文只能用于合成演练材料")
        if not reference["demo"] and cfg["demo"]:
            raise ValueError("项目规则请选择真实项目或自备授权材料，内置练习材料请在演练版本中使用")
        cfg["plan"] = quality_core.prepare(published, headers)
        if "plan" in body and quality_core.prepare(body["plan"], headers) != cfg["plan"]:
            raise ValueError("已发布规则与提交口径不一致，请重新选用规则版本")
        cfg["book"] = reference
    else:
        cfg["plan"] = quality_core.prepare(body.get("plan"), headers)
    day = cfg.get("book", {}).get("day", "")
    if cfg["plan"].get("population"):
        day = population.effective(cfg["plan"]["population"], day) or day
    quality_wire.validate(cfg, old if parent else None, day)
    materials.require_current(
        db, project, cfg["source"], day or cfg.get("wire", cfg.get("single", {})).get("date", "")
    )
    book_reviews.require_material(db, project, cfg["source"]["id"])
    return hashlib.sha256(dump([parent, cfg]).encode()).hexdigest()


def bind(fingerprint, snapshot):
    if (
        not isinstance(snapshot, str)
        or len(snapshot) != 64
        or any(c not in "0123456789abcdef" for c in snapshot)
    ):
        raise ValueError("请先核对送测范围")
    return hashlib.sha256(dump([fingerprint, snapshot]).encode()).hexdigest()


def preflight(service, project, body, cfg):
    with service.db() as db:
        db.execute("BEGIN")
        fingerprint = _review(db, project, body, cfg)
        if "scopeRetry" in body:
            scope_returns.validate(db, project, body, cfg)
            fingerprint = bind(fingerprint, body["scopeRetry"].get("token"))
    result = dict(digest=fingerprint, config=cfg)
    profile = {} if "single" in cfg else None
    stats = population.inspect(service, project, cfg, profile=profile)
    if profile is not None:
        result["singleReport"] = profile
    if stats:
        if stats["blocks"] and not cfg["demo"]:
            result["returnToken"] = scope_returns.token(project, body, cfg, stats)
        snapshot = population.proof(stats)
        result.update(
            population=stats,
            populationProof=snapshot,
            digest="" if stats["blocks"] else bind(fingerprint, snapshot),
        )
    return result


def submit(service, project, body, cfg, person, *, inline=None):
    if body.get("confirmed") is not True:
        raise ValueError("请确认授权范围、材料版本和检查口径")
    key = uuid4().hex
    now = int(time.time())
    actor = required(body.get("actor"), 40, "请填写测试经办人")
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        matrix = "inputs" in cfg
        if matrix:
            from . import cross_plan

            fingerprint = cross_plan.review(db, project, body, cfg)
        else:
            if materials.get(db, project, cfg["source"]["id"])["sha"] != cfg["sha"]:
                raise ValueError("材料已变化，请重新预检")
            fingerprint = _review(db, project, body, cfg)
            if "scopeRetry" in body:
                ref = body["scopeRetry"]
                fingerprint = bind(fingerprint, ref.get("token") if isinstance(ref, dict) else None)
            if cfg["plan"].get("population"):
                fingerprint = bind(fingerprint, body.get("populationProof"))
                cfg["populationProof"] = body["populationProof"]
        if fingerprint != body.get("digest"):
            raise ValueError("口径或材料已变化，请重新预检")
        busy = db.execute(
            """SELECT fingerprint FROM quality_runs WHERE state IN ('queued','running','stopping')
               ORDER BY created, rowid"""
        ).fetchall()
        for place, item in enumerate(busy, 1):
            if item["fingerprint"] == fingerprint:
                raise ValueError(f"同一测试已在执行，当前排队第 {place} 位")
        if len(busy) >= 6:
            raise ValueError("测试队列已满，请稍后重试")
        parent = checked(body.get("parent", ""), 40)
        family = key if not parent else _get(db, project, parent)["family"]
        rev = db.execute(
            "SELECT coalesce(max(revision),0)+1 FROM quality_runs WHERE family=?", (family,)
        ).fetchone()[0]
        plan = cfg["plan"]
        label = "跨表勾稽" if matrix else "合规校验" if plan["kind"] == "compliance" else "数据测试"
        title = (
            f"{'合成演练 · ' if cfg['demo'] else ''}{label} · R{rev} · {plan['name'].removeprefix('合成演练 · ')}"
        )[:100]
        payload = dict(
            qualityId=key,
            材料=cfg["name"],
            输入摘要=cfg["sha"],
            测试口径=plan["scope"],
            业务键=" + ".join(plan["keys"]) or "未配置",
            规则清单="\n".join(f"{r['id']} · {r['field']} · {r['message']}" for r in plan["rules"]),
        )
        if cfg.get("book"):
            book = cfg["book"]
            payload.update(
                报告日=book["day"],
                依据发文=book["reference"],
                规则版本=f"R{book['revision']} · {book['id']}",
                规则摘要=book["digest"],
            )
        if mirror := cfg.get("mirror"):
            payload.update(对侧计划依据=mirror["id"], 报文列对应摘要=mirror["token"])
        if matrix:
            payload["matrixId"] = payload.pop("qualityId")
            payload["报告日"] = plan["date"]
        db.execute(
            """INSERT INTO tasks(id,project,batch,kind,title,created,status,prompt,payload)
                     VALUES(?,?,?,?,?,?,'running',?,?)""",
            (
                key,
                project,
                key,
                plan["kind"],
                title,
                now,
                "跨表勾稽" if matrix else "单表批量测试",
                dump(payload),
            ),
        )
        if person:
            db.execute("INSERT INTO team_submission VALUES(?,?,?)", (key, person.id, project))
        db.execute(
            """INSERT INTO quality_runs(id,project,family,revision,parent,actor,created,state,step,config,fingerprint)
        VALUES(?,?,?,?,?,?,?,'queued','排队中',?,?)""",
            (key, project, family, rev, parent, actor, now, dump(cfg), fingerprint),
        )
        if matrix:
            db.executemany(
                "INSERT INTO material_uses VALUES(?,?,?)",
                [(d["source"]["id"], key, "勾稽-" + a) for a, d in cfg["inputs"].items()],
            )
        else:
            if "scopeRetry" in body:
                scope_returns.attach(db, project, body, cfg, key, person)
            db.execute("INSERT INTO material_uses VALUES(?,?,?)", (cfg["source"]["id"], key, "quality"))
        if inline:
            inline(db, key)
    if inline:
        execute(service, project, key)
    else:
        service.workers.submit(execute, service, project, key)
    return dict(id=key)


def _receipt(row, cfg, result):
    plan = cfg["plan"]
    coverage = result["coverage"]
    issues = result["issues"]
    text = f"检查 {result['rows']:,} 条，{result['bad']:,} 条记录触发 {issues:,} 项异常，阻断 {result['blockers']:,} 项。"
    if single := cfg.get("single"):
        text += f" 单份报文 · 报告日 {single['date']} · 共 {result['singleReport']['rows']:,} 笔，未与历史报送比对。"
    if wire := cfg.get("wire"):
        side = "本次" if wire["side"] == "left" else "基准"
        text += f" 报文核对 V{wire['revision']} · {side}原件 {wire['rows']:,} 笔，按原始单位取值。"
    if conditions := result.get("conditions"):
        text += f" 条件规则触发 {sum(s['triggered'] for s in conditions):,} 项，未触发 {sum(s['inactive'] for s in conditions):,} 项，符合例外 {sum(s.get('exempt', 0) for s in conditions):,} 项，触发值待核 {sum(s['unknown'] for s in conditions):,} 项，历史异常未重验 {coverage['conditional']:,} 项。"
    if sweep := result.get("sweep"):
        if sweep.get("reason"):
            text += " 组成核对未完成，请查看底稿核实范围。"
        else:
            text += f" 另核底层组成 {sweep['checked']:,} 项，发生变化 {sweep['changes']:,} 项，待核 {sweep['counts']['held']:,} 项，均不计入规则异常。"
    if result["unchecked"]:
        text += f" {result['unchecked']} 条规则未完整覆盖。"
    if stats := result.get("population"):
        text = f"原材料 {stats['total']:,} 条，范围外 {stats['outside']:,} 条。" + text
    if row["parent"] and not coverage["covered"]:
        text += " 复测覆盖不完整，需逐项复核。"
    matrix = [
        [r["id"], r["field"], r["level"], r["message"], c["checked"], c["skipped"], c["failed"]]
        for r, c in zip(plan["rules"], result["counts"], strict=True)
    ]
    result_doc = _report(
        "quality",
        _md(plan["name"]),
        text,
        [("测试记录", result["rows"]), ("异常记录", result["bad"]), ("触发项数", issues)],
        ["规则", "字段", "级别", "口径", "已检查", "跳过", "异常"],
        matrix,
        ["验证材料 SHA-256 和规则参数", "逐行执行与唯一性检查", "核对业务键并归集异常", text],
        issues,
        f"材料 {_md(cfg['name'])} · SHA-256 {cfg['sha']}\n\n规则依据 {_md(plan['scope']) or '人工确认'}\n\n结果仅覆盖指定规则，不构成监管机构的合规认定。",
    )
    result_doc.update(qualityId=row["id"], filename=f"quality-{row['id'][:8]}.md")
    return result_doc


def execute(service, project, key):
    folder = service.root / project / "quality"
    temp = folder / (key + ".partial")
    dest = folder / (key + ".sqlite3")
    last = 0
    stage = ""

    def progress(step, n):
        nonlocal last, stage
        now = time.monotonic()
        if stage == step and now - last < 0.30:
            return
        with service.db() as db:
            if not db.execute(
                """UPDATE quality_runs SET state='running',step=?,processed=? WHERE id=? AND project=?
                AND state IN ('running','queued')""",
                (step, n, key, project),
            ).rowcount:
                raise batches.Cancelled
        last = now
        stage = step

    try:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with service.db() as db:
            row = _get(db, project, key)
            cfg = json.loads(row["config"])
            matrix = "inputs" in cfg
            if not matrix:
                doc = materials.get(db, project, cfg["source"]["id"])
            previous = _get(db, project, row["parent"]) if row["parent"] else None
        resume = temp.is_file() and temp.stat().st_size > 0
        progress("服务重启，正在从断点继续" if resume else "复核材料与上轮底稿", row["processed"] if resume else 0)
        prior = quality_evidence.path_for(service, previous) if previous else None
        if matrix:
            from . import cross_core, cross_exchange

            result = cross_core.execute(temp, service, project, cfg, progress, prior)
        else:
            profile = {} if "single" in cfg else None
            locations = quality_direct.Locations() if cfg.get("single", {}).get("method") == "xml" else None
            with quality_wire.table(service, project, doc, cfg, profile=profile, index=locations) as (
                headers,
                records,
            ):
                if doc["sha"] != cfg["sha"] or headers != cfg["headers"]:
                    raise ValueError("材料版本或表头已变化，请重新预检")
                result = quality_core.execute(
                    temp,
                    headers,
                    records,
                    cfg["plan"],
                    progress,
                    prior,
                    json.loads(previous["summary"]) if previous else None,
                    cfg.get("book", {}).get("day", ""),
                    cfg.get("populationProof", ""),
                    locations,
                )
                for _ in records:
                    pass
            if profile is not None:
                result["singleReport"] = profile
        if cfg.get("sweep") and not matrix:
            from . import quality_sweep

            result["sweep"] = quality_sweep.evaluate(service, project, temp, prior, previous, cfg, progress)
        progress("建立台账索引", result["rows"])
        sha = batches.digest(temp)
        receipt = cross_exchange.receipt(row, cfg, result) if matrix else _receipt(row, cfg, result)
        now = int(time.time())
        with service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if _get(db, project, key)["state"] != "running":
                raise batches.Cancelled
            quality_cases.capture(db, row, cfg, result, now)
            if not matrix:
                scope_returns.capture(db, row, cfg, result, now)
            pending = (
                result["issues"]
                or result["unchecked"]
                or (row["parent"] and not result["coverage"]["covered"])
            )
            db.execute(
                "UPDATE tasks SET status=?,issues=?,summary=?,filename=?,result=? WHERE id=?",
                (
                    "waiting" if pending else "done",
                    result["issues"],
                    receipt["summary"],
                    receipt["filename"],
                    dump(receipt),
                    key,
                ),
            )
            db.execute(
                "UPDATE quality_runs SET state='ready',completed=?,step=?,summary=?,sha=? WHERE id=?",
                (now, "需复核" if pending else "已完成", dump(result), sha, key),
            )
            os.replace(temp, dest)
    except Exception as exc:
        with service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            stopped = isinstance(exc, batches.Cancelled) or _get(db, project, key)["state"] == "stopping"
            msg = (
                "已停止测试"
                if stopped
                else (
                    str(exc)
                    if isinstance(exc, ValueError)
                    else logbook.explain(exc, "测试执行失败，请核对材料、规则和沙箱空间", "质量测试", key)
                )
            )
            db.execute(
                "UPDATE quality_runs SET state=?,completed=?,step=? WHERE id=?",
                ("cancelled" if stopped else "failed", int(time.time()), msg, key),
            )
            db.execute("UPDATE tasks SET status='failed',summary=? WHERE id=?", (msg, key))
            dest.unlink(missing_ok=True)
            temp.unlink(missing_ok=True)
    finally:
        if dest.is_file():
            temp.unlink(missing_ok=True)


def report_rows(service, project):
    """No filenames, field names, criteria, or source values enter this summary."""
    with service.db() as db:
        return [
            dict(r)
            for r in db.execute(
                """SELECT family,revision,completed,
         json_extract(config,'$.plan.name') title,json_extract(config,'$.demo') demo,
         json_extract(config,'$.plan.kind') kind,json_extract(summary,'$.groups') groupsCount, json_extract(summary,'$.checks') checks,
         json_extract(summary,'$.rows') records,json_array_length(summary,'$.counts') rules,
         json_extract(summary,'$.population.total') fileRows, json_extract(summary,'$.population.mode') perimeter,
         json_extract(summary,'$.population.outside') excluded,json_extract(summary,'$.population.day') checkedDay,
         json_extract(summary,'$.bad') affected,json_extract(summary,'$.issues') hits,
         json_extract(summary,'$.blockers') blockers,json_extract(summary,'$.unchecked') unchecked,
         json_extract(summary,'$.coverage.covered') covered,json_extract(summary,'$.coverage.priorRows') priorRows
         FROM quality_runs WHERE project=? AND state='ready' ORDER BY completed DESC,rowid DESC""",
                (project,),
            )
        ]


def handle(service, body, person=None, *, matrix=False):
    op = checked(body.get("op"), 20)
    project = checked(body.get("project"), 50)
    if not matrix and op == "twinDraft":
        from . import quality_mirror

        return quality_mirror.draft(service, project, body)
    if not matrix and op in ("twinChoices", "twinReview", "twinFile", "twinSample", "twinSampleFile"):
        from . import quality_twins

        return quality_twins.handle(service, project, body)
    if not matrix and op == "scopePack":
        from . import return_pack

        return return_pack.download(service, project, body, person)
    if not matrix and op == "scopeFile":
        return scope_returns.register(service, project, body, person)
    if not matrix and op == "scopeResolve":
        return scope_returns.resolve(service, project, body, person)
    if not matrix and op.startswith("gov"):
        from . import govern

        return govern.handle(service, project, body, person)
    with service.db() as db:
        operations._require_project(db, project)
        if not matrix and op == "wireChoices":
            return quality_wire.catalog(db, project)
        if not matrix and op == "scopeDetail":
            db.execute("BEGIN")
            return scope_returns.detail(db, project, body.get("id"), person, body.get("revision"))
        if op == "choices":
            return quality_plan.choices(db, project, body)
        if not matrix and op == "scopeHeads":
            return quality_scope.headers(service, project, body)
        if not matrix and op == "scopeCodes":
            return quality_scope.codes(service, project, body)
        if op == "rosterSample" and not matrix:
            from . import quality_roster, standards

            return standards.download(quality_roster.example(), "Quality-Roster")
        if op == "template":
            return quality_plan.xlsx()
        if op == "runs":
            kind = body.get("kind")
            if kind not in ("test", "compliance"):
                raise ValueError("请选择测试类型")
            return [
                _view(db, r)
                for r in db.execute(
                    """SELECT * FROM quality_runs WHERE project=?
              AND json_extract(config,'$.plan.kind')=? ORDER BY created DESC,rowid DESC LIMIT 150""",
                    (project, kind),
                )
            ]
        if op in ("detail", "rows", "inspect", "stop", "close", "download", "rules") or (
            not matrix
            and op in ("traceRow", "traceFile", "traceMoves", "traceMovesFile", "traceOrder", "sweepRows")
        ):
            if op in ("stop", "close"):
                db.execute("BEGIN IMMEDIATE")
            run = _get(db, project, body.get("id"))
            if (json.loads(run["config"])["plan"]["kind"] == "cross") != matrix:
                raise ValueError("请从单表测试查看底稿" if matrix else "请从跨表勾稽查看底稿")
            if op == "detail":
                return _view(db, run, True)
            if op == "rules":
                return quality_plan.xlsx(json.loads(run["config"])["plan"]["rules"])
            if op == "stop":
                if not db.execute(
                    """UPDATE quality_runs SET state='stopping',step='正在停止' WHERE id=? AND state IN ('queued','running')""",
                    (run["id"],),
                ).rowcount:
                    raise ValueError("状态已变化，请刷新后重试")
                return dict(ok=True)
            if op == "close":
                quality_evidence.path_for(service, run)
                return quality_cases.close(db, run, body, person)
            parent = _get(db, project, run["parent"]) if run["parent"] else None
    if not matrix and op == "sweepRows":
        from . import quality_sweep

        return quality_sweep.listing(service, run, parent, body)
    if not matrix and op in ("traceRow", "traceFile", "traceMoves", "traceMovesFile", "traceOrder"):
        from . import quality_trace

        return quality_trace.handle(service, run, parent, body, op)
    if op == "rows":
        return quality_evidence.records(service, run, parent, body)
    if op == "inspect":
        return quality_evidence.detail(
            service, run, parent, body, show_original=not person or "batch" in person.rights(project)
        )
    if op == "download":
        return quality_evidence.download(service, run, parent, body)
    if op == "demo":
        return quality_plan.demo(service, project, body)
    if op == "singlePreview" and not matrix:
        return quality_direct.read(service, project, body.get("source"), preview=True)
    if op == "wirePreview" and not matrix:
        return quality_wire.read(service, project, body.get("source"), preview=True)
    if op in ("check", "submit", "suggest", "import"):
        cfg = _material(service, project, body)
        if op == "submit":
            return submit(service, project, body, cfg, person)
        if op == "import":
            return dict(rules=quality_plan.parse_excel(body.get("encoded"), cfg["headers"]))
        if op == "suggest":
            with service.db() as db:
                return quality_plan.suggest(db, project, body, cfg["headers"])
        return preflight(service, project, body, cfg)
    raise ValueError("未知单表测试操作")


def resume(service):
    """重启后把未完成测试重新排队，已完成分片留在底稿里。"""
    with service.db() as db:
        pending = [
            (row["project"], row["id"])
            for row in db.execute("SELECT project,id FROM quality_runs WHERE state IN ('queued','running')")
        ]
        stopped = [
            (row["project"], row["id"])
            for row in db.execute("SELECT project,id FROM quality_runs WHERE state='cancelled'")
        ]
    for project, key in stopped:
        (service.root / project / "quality" / (key + ".partial")).unlink(missing_ok=True)
    for project, key in pending:
        service.workers.submit(execute, service, project, key)
