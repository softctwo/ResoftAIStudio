"""Durable, operator-confirmed retest sets. One worker drives a set; no nested worker waits."""

from __future__ import annotations

from uuid import uuid4
import io
import json
import time

from .bootstrap import install
from . import (
    batches,
    extracts,
    logbook,
    quality,
    cross_plan,
    team,
    rerun_plan,
    materials,
    handover,
    mapping_excel,
)
from .etl_runtime import dump
from .reconciliation import required
from .workbench import checked


SCHEMA = """
CREATE TABLE IF NOT EXISTS rerun_groups(
 id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),name TEXT NOT NULL,
 actor TEXT NOT NULL,member TEXT NOT NULL,created INTEGER NOT NULL,completed INTEGER DEFAULT 0,
 state TEXT NOT NULL,manifest TEXT NOT NULL,stopped_by TEXT DEFAULT '',stopped_at INTEGER DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS rerun_active ON rerun_groups(project) WHERE state IN ('running','stopping');
CREATE INDEX IF NOT EXISTS rerun_project ON rerun_groups(project,created);
CREATE TABLE IF NOT EXISTS rerun_steps(
 grp TEXT NOT NULL REFERENCES rerun_groups(id),parent TEXT NOT NULL,position INTEGER NOT NULL,
 state TEXT NOT NULL,detail TEXT DEFAULT '',child TEXT DEFAULT '',started INTEGER DEFAULT 0,completed INTEGER DEFAULT 0,
 outcome TEXT DEFAULT '{}', PRIMARY KEY(grp,parent), UNIQUE(grp,position)
);
"""
ACTIVE = ("running", "stopping")
NAMES = {
    "running": "执行中",
    "stopping": "正在停止",
    "completed": "已执行",
    "attention": "需复核",
    "stopped": "已停止",
    "pending": "待执行",
    "ready": "已完成",
    "blocked": "联调拦截",
    "failed": "未完成",
    "skipped": "已跳过",
    "interrupted": "已中断",
}


def init(db):
    install(db, SCHEMA)
    now = int(time.time())
    db.execute(
        """UPDATE rerun_steps SET state='interrupted',completed=?,detail='服务重启，请核对子任务记录后重新选择范围'
       WHERE state IN ('pending','running')""",
        (now,),
    )
    db.execute(
        "UPDATE rerun_groups SET state='interrupted',completed=? WHERE state IN ('running','stopping')",
        (now,),
    )


def _head(db, project, key):
    row = db.execute(
        "SELECT * FROM rerun_groups WHERE project=? AND id=?", (project, checked(key, 40))
    ).fetchone()
    if not row:
        raise ValueError("此复测记录不在当前项目")
    return row


def _task(db, project, kind, ident):
    find = {"batch": batches._run, "extract": extracts._get}.get(kind, quality._get)
    return find(db, project, ident)


def detail(db, project, key):
    row = _head(db, project, key)
    result = {
        k: row[k]
        for k in ("id", "name", "actor", "created", "completed", "state", "stopped_by", "stopped_at")
    }
    view = json.loads(row["manifest"])
    for r in db.execute("SELECT * FROM rerun_steps WHERE grp=? ORDER BY position", (key,)):
        item = view["steps"][r["position"]]
        item.update({k: r[k] for k in ("state", "detail", "started", "completed", "child")})
        item["outcome"] = json.loads(r["outcome"])
        if r["child"] and r["state"] == "running":
            t = _task(db, project, item["kind"], r["child"])
            item["detail"] = t["step"] + (f" · 已处理 {t['processed']:,}" if t["processed"] else "")
    return view | result


def _authorized(db, project, person):
    if not team.enabled(db):
        return
    if person:
        row = db.execute(
            "SELECT u.enabled,u.admin,r.role FROM team_users u LEFT JOIN team_roles r ON r.member=u.id AND r.project=? WHERE u.id=?",
            (project, person.id),
        ).fetchone()
        if row and row["enabled"] and (row["admin"] or "batch" in team.CAPS.get(row["role"], set())):
            return
    raise team.Denied("复测权限已变化，后续任务已停止")


def submit(service, project, body, person):
    if body.get("confirmed") is not True:
        raise ValueError("请先检查批量复测范围并确认授权")
    name = required(body.get("name", ""), 80, "请填写本组复测名称")
    actor = person.name if person else required(body.get("actor", ""), 40, "请填写复测经办人")
    view = rerun_plan.check(service, project, body)
    if view["digest"] != body.get("digest"):
        raise ValueError("复测清单已变化，请重新预检")
    key = uuid4().hex
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        _authorized(db, project, person)
        if rerun_plan.plan(db, project, body) != view:
            raise ValueError("复测期间材料或范围已变化，请重新预检")
        if db.execute(
            "SELECT 1 FROM rerun_groups WHERE project=? AND state IN ('running','stopping')", (project,)
        ).fetchone():
            raise ValueError("当前项目已有批量复测正在执行")
        if (
            db.execute("SELECT COUNT(*) FROM rerun_groups WHERE state IN ('running','stopping')").fetchone()[
                0
            ]
            >= 2
        ):
            raise ValueError("批量复测队列已满，请稍后重试")
        db.execute(
            """INSERT INTO rerun_groups(id,project,name,actor,member,created,state,manifest)
            VALUES(?,?,?,?,?,?,'running',?)""",
            (key, project, name, actor, person.id if person else "", int(time.time()), dump(view)),
        )
        db.executemany(
            "INSERT INTO rerun_steps(grp,parent,position,state) VALUES(?,?,?,'pending')",
            [(key, s["id"], i) for i, s in enumerate(view["steps"])],
        )
        db.executemany(
            "INSERT INTO material_uses VALUES(?,?,?)",
            [(ref, key, "rerun:" + ref) for ref in view["materials"]],
        )
    service.workers.submit(execute, service, project, key, person)
    return dict(id=key)


class Skipped(Exception):
    pass


def _run(service, project, key, actor, person, item, outputs):
    parent = item["id"]

    def register(db, child):
        _authorized(db, project, person)
        if _head(db, project, key)["state"] != "running":
            raise Skipped("经办人已停止后续任务")
        if not db.execute(
            """UPDATE rerun_steps SET child=? WHERE grp=? AND parent=?
            AND state='running' AND child=''""",
            (child, key, parent),
        ).rowcount:
            raise Skipped("复测步骤已被处理")

    def resolve(a):
        if a["producer"]:
            if a["producer"] not in outputs:
                raise Skipped("上游联调未生成可用结果，不沿用旧数据")
            return a["source"] | dict(id=outputs[a["producer"]])
        return a["source"] | dict(id=a["replacement"] or a["source"]["id"])

    kind = item["kind"]
    with service.db() as db:
        _authorized(db, project, person)
        old = _task(db, project, kind, parent)
        cfg = json.loads(old["config"])
        if rerun_plan.digest([cfg, old["sha"]]) != item["fingerprint"]:
            raise ValueError("原口径或上轮结果有变化，请刷新后重新选择")
        sources = [resolve(a) for a in item["inputs"]]
        for source in sources:
            doc = materials.get(db, project, source["id"])
            if materials.is_exercise(db, project, doc["sha"]) != item["demo"]:
                raise ValueError("材料性质发生变化，请分别处理项目和演练数据")
        if kind == "batch":
            new, baseline, prior = (
                materials.get(db, project, s["id"]) for s in (sources[0], sources[1], cfg["left"])
            )
            if new["sha"] == prior["sha"]:
                raise Skipped("本次输入与上轮完全一致，未生成新比对")
            if new["sha"] == baseline["sha"] and sources[0]["sheet"] == sources[1]["sheet"]:
                raise Skipped("与基准内容一致，请先确认独立来源")
    body = dict(actor=actor, project=project, parent=parent)
    if kind == "batch":
        return batches.submit(service, project, body | dict(left=sources[0]), inline=register)
    body["confirmed"] = True
    if kind == "extract":
        book = etl_design_for_run(service, project, cfg)
        bindings = [
            dict(key=b["key"], source=s, columns=b["columns"]) for b, s in zip(cfg["bindings"], sources)
        ]
        body.update(
            bindings=bindings,
            metaTag=book.meta_tag,
            **{k: cfg[k] for k in ("version", "date", "scene", "digest")},
        )
        return extracts.submit(service, project, body, person, inline=register)
    if kind == "cross":
        body.update(plan=cfg["plan"], bindings={a["role"]: s for a, s in zip(item["inputs"], sources)})
        data = cross_plan.prepare(service, project, body)
        with service.db() as db:
            body["digest"] = cross_plan.review(db, project, body, data)
    else:
        body.update(source=sources[0])
        data = quality._material(service, project, body)
        preview = quality.preflight(service, project, body, data)
        if not preview["digest"]:
            raise ValueError("送测范围不符 · " + "；".join(preview["population"]["blocks"]))
        body.update(digest=preview["digest"], populationProof=preview.get("populationProof", ""))
    return quality.submit(service, project, body, data, person, inline=register)


def etl_design_for_run(service, project, cfg):
    from . import etl_design

    book = etl_design.Workbook.load(service, project, cfg)
    if book.metadata != cfg.get("metadata", []):
        raise ValueError("所引用的字典有更新，请先单独核实")
    return book


def _finish(db, key, state):
    stamp = int(time.time())
    db.execute("UPDATE rerun_groups SET state=?,completed=? WHERE id=?", (state, stamp, key))
    db.execute(
        """UPDATE rerun_steps SET state='skipped',completed=?,detail='复测已停止，未启动此项'
            WHERE grp=? AND state='pending'""",
        (stamp, key),
    )
    db.execute(
        """UPDATE rerun_steps SET state='interrupted',completed=?,detail='执行流程中断，请核对子任务记录'
             WHERE grp=? AND state='running'""",
        (stamp, key),
    )


def _process(service, project, key, person):
    with service.db() as db:
        group = detail(db, project, key)
    outputs = {}
    caution = False
    for item in group["steps"]:
        with service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if _head(db, project, key)["state"] != "running":
                break
            db.execute(
                """UPDATE rerun_steps SET state='running',started=?,detail='正在核对输入和上轮口径'
               WHERE grp=? AND parent=?""",
                (int(time.time()), key, item["id"]),
            )
        result = {}
        try:
            child = _run(service, project, key, group["actor"], person, item, outputs)["id"]
            with service.db() as db:
                task = _task(db, project, item["kind"], child)
                state = task["state"] if task["state"] in ("ready", "blocked") else "failed"
                note = task["step"]
                if state != "failed":
                    result = rerun_plan.results(item["kind"], task)
                    result["sha"] = task["sha"]
                    if item["kind"] == "extract" and state == "ready":
                        outputs[item["id"]] = task["output"]
                        doc = materials.get(db, project, task["output"])
                        result["output"] = {k: doc[k] for k in ("id", "name", "sha")}
        except Skipped as e:
            state, note = "skipped", str(e)
        except ValueError as e:
            state, note = "failed", str(e)
        except team.Denied:
            raise
        except Exception as exc:
            state = "failed"
            note = logbook.explain(exc, "此项执行异常，请查看子任务与材料", "批量复测", key)
        caution = caution or state != "ready" or any(result[k] for k in ("risks", "gap", "caution"))
        with service.db() as db:
            db.execute(
                """UPDATE rerun_steps SET state=?,completed=?,detail=?,outcome=?
                WHERE grp=? AND parent=?""",
                (state, int(time.time()), note, dump(result), key, item["id"]),
            )
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        halted = _head(db, project, key)["state"] != "running"
        _finish(db, key, "stopped" if halted else "attention" if caution else "completed")


def execute(service, project, key, person):
    try:
        _process(service, project, key, person)
    except Exception as e:
        if not isinstance(e, (ValueError, team.Denied)):
            logbook.failure(e, "批量复测", key)
        with service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if isinstance(e, team.Denied):
                db.execute(
                    "UPDATE rerun_steps SET state='skipped',detail=?,completed=? WHERE grp=? AND state IN ('pending','running')",
                    (str(e), int(time.time()), key),
                )
                _finish(db, key, "stopped")
            else:
                _finish(db, key, "interrupted")


def export(group):
    state = group["state"]
    if state in ACTIVE:
        raise ValueError("请等待本组复测结束后再导出")
    overview = [
        ["复测组", group["name"]],
        ["记录编号", group["id"]],
        ["复测经办人", group["actor"]],
        ["提交时间", handover._when(group["created"])],
        ["结束时间", handover._when(group["completed"])],
        ["执行状态", NAMES[state]],
        ["数据性质", "演练" if group["demo"] else "项目"],
        ["停止人", group["stopped_by"]],
        ["计划 SHA-256", group["digest"]],
        ["使用范围", "项目内部。异常项可能重叠，需单独核实覆盖、问题处理和验收结论。"],
    ]
    results = []
    links = []
    producers = {s["id"]: s for s in group["steps"]}
    for i, s in enumerate(group["steps"], 1):
        r = s["outcome"]
        results.append(
            [
                i,
                rerun_plan.LABELS[s["kind"]],
                s["name"],
                s["date"],
                s["scope"],
                s["revision"],
                s["previous"]["measure"],
                NAMES[s["state"]],
                r.get("measure"),
                "需核实" if r.get("gap") else "",
                s["detail"],
                s["id"],
                s["child"],
                r.get("sha"),
                s["fingerprint"],
            ]
        )
        for a in s["inputs"]:
            spec = a["source"]
            old = group["materials"][spec["id"]]
            if a["producer"]:
                new = producers[a["producer"]]["outcome"].get("output", {})
                label = "联调传递"
            else:
                new = group["materials"].get(a["replacement"], old)
                label = "基准锁定" if a["locked"] else "更换" if a["replacement"] else "沿用"
            links.append(
                [
                    i,
                    a["role"],
                    label,
                    spec["sheet"],
                    spec["header"],
                    old["name"],
                    old["sha"],
                    new.get("name"),
                    new.get("sha"),
                ]
            )
    out = mapping_excel.write_workbook(
        [
            handover._sheet("复测说明", ["项目", "记录"], overview, [20, 85]),
            handover._sheet(
                "执行结果",
                [
                    "序号",
                    "检查类型",
                    "名称",
                    "报告日",
                    "原口径",
                    "原轮次",
                    "上轮",
                    "执行状态",
                    "本轮",
                    "覆盖",
                    "说明",
                    "上轮编号",
                    "本轮编号",
                    "本轮证据 SHA-256",
                    "上轮口径和证据摘要",
                ],
                results,
                [8, 15, 31, 14, 42, 9, 36, 13, 36, 13, 40, 36, 36, 70, 70],
            ),
            handover._sheet(
                "材料追溯",
                [
                    "序号",
                    "输入",
                    "处理方式",
                    "工作表",
                    "表头行",
                    "上轮材料",
                    "原 SHA-256",
                    "本轮材料",
                    "新 SHA-256",
                ],
                links,
                [8, 24, 14, 20, 9, 38, 70, 38, 70],
            ),
        ]
    )
    return handover.Download(
        io.BytesIO(out),
        len(out),
        f"RegPilot-Rerun-{group['id'][:10]}.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def handle(service, body, person=None):
    project = checked(body.get("project"), 50)
    op = body.get("op")
    if op == "check":
        return rerun_plan.check(service, project, body)
    if op == "submit":
        return submit(service, project, body, person)
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE" if op == "stop" else "BEGIN")
        if op == "index":
            listing = rerun_plan.catalog(db, project)
            listing["history"] = [
                dict(r)
                for r in db.execute(
                    """SELECT id,name,created,actor,state,completed,
             json_array_length(manifest,'$.steps') total, json_extract(manifest,'$.demo') demo
             FROM rerun_groups WHERE project=? ORDER BY rowid DESC""",
                    (project,),
                )
            ]
            return listing
        key = checked(body.get("id"), 40)
        if op == "stop":
            actor = person.name if person else required(body.get("actor", ""), 40, "请填写经办人")
            if not db.execute(
                """UPDATE rerun_groups SET state='stopping',stopped_by=?,stopped_at=?
            WHERE id=? AND project=? AND state='running'""",
                (actor, int(time.time()), key, project),
            ).rowcount:
                raise ValueError("此复测已结束或正在停止")
        value = detail(db, project, key)
        if op == "export":
            return export(value)
        if op in ("stop", "detail"):
            return value
        raise ValueError("不支持的复测操作")
