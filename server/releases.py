"""Project release records. SSH preflight and dispatch receipts never overwrite each other."""

from __future__ import annotations

import io
import json
import os
import re
import time
from uuid import uuid4
from .bootstrap import install
from . import (
    deploy,
    handover,
    mapping_excel,
    operations,
    package_release,
    regime_pack,
    release_drill,
    release_lock,
    release_proof,
    review_gate,
)
from .etl_runtime import dump
from .workbench import checked

VALID_FOR = 30 * 60
SCHEMA = """
CREATE TABLE IF NOT EXISTS release_jobs (
 id TEXT PRIMARY KEY REFERENCES tasks(id),project TEXT NOT NULL REFERENCES projects(id),
 mode TEXT NOT NULL,target TEXT NOT NULL,version TEXT NOT NULL,action TEXT NOT NULL,
 created INTEGER NOT NULL,updated INTEGER NOT NULL,actor TEXT NOT NULL,requester TEXT NOT NULL,
 state TEXT NOT NULL,summary TEXT NOT NULL,plan TEXT NOT NULL,preflight TEXT DEFAULT '{}',
 expires INTEGER DEFAULT 0,reviewer TEXT DEFAULT '',approved INTEGER DEFAULT 0,receipt TEXT DEFAULT '{}',
 note TEXT DEFAULT '',ticket TEXT DEFAULT '',resolution TEXT DEFAULT '',generation INTEGER DEFAULT 0,
 verify TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS releases_by_project ON release_jobs(project,updated);
CREATE INDEX IF NOT EXISTS releases_by_target ON release_jobs(project,target,mode,state);
CREATE TABLE IF NOT EXISTS release_events (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, job TEXT NOT NULL REFERENCES release_jobs(id),
 created INTEGER NOT NULL, actor TEXT NOT NULL, state TEXT NOT NULL,summary TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS release_events_by_job ON release_events(job,seq);
"""
ROLLBACK = (
    dict(area="应用制品", step="按本记录恢复预案回退应用制品。工作台自动恢复只涉及应用制品。"),
    dict(area="数据库", step="数据库脚本回退为人工步骤。工作台不执行数据库变更，须由数据库管理员按现场预案单独完成。"),
    dict(area="作业调度", step="作业调度回退为人工步骤。工作台不启停调度作业，须由调度管理员按现场预案单独完成。"),
    dict(area="配置与其他依赖", step="配置与其他依赖由管理员单独管理，回退为人工步骤。"),
)
LABELS = {
    "checking": "预检中",
    "waiting": "待审批",
    "deploying": "变更中",
    "verified": "沙箱已验证",
    "released": "已收到健康回执",
    "blocked": "已阻止",
    "withdrawn": "已撤回",
    "rejected": "已退回",
    "expired": "预检失效",
    "recovered": "已自动恢复",
    "uncertain": "状态待核实",
    "drilled": "演练完成",
    "interrupted": "执行中断",
}


def _event_label(state):
    if state in LABELS:
        return LABELS[state]
    if state == "inspected":
        return "核实回执"
    if state == "reconciled":
        return "人工核实"
    return "演练步骤"


def _get(db, project, key):
    r = db.execute(
        "SELECT * FROM release_jobs WHERE project=? AND id=?", (project, checked(key, 40))
    ).fetchone()
    if not r:
        raise ValueError("当前项目没有对应的发布记录")
    return r


def _event(db, key, actor, state, summary, now):
    db.execute(
        "INSERT INTO release_events(job,created,actor,state,summary) VALUES(?,?,?,?,?)",
        (key, now, actor, state, summary),
    )
    db.execute("UPDATE release_jobs SET state=?,summary=?,updated=? WHERE id=?", (state, summary, now, key))


def _retire(db, row, state, actor, note, now):
    if not db.execute(
        "UPDATE release_jobs SET state=? WHERE id=? AND state='waiting'", (state, row["id"])
    ).rowcount:
        return
    summary = LABELS[state] + "，未发起远程变更。" + note
    _event(db, row["id"], actor, state, summary, now)
    db.execute(
        """UPDATE tasks SET status='failed',summary=?,result=json_set(result,'$.canConfirm',json('false'),'$.summary',?,
           '$.content',?||char(10)||char(10)||'## 原预检记录'||char(10)||coalesce(json_extract(result,'$.content'),''))
         WHERE id=? AND status='waiting'""",
        (summary, summary, LABELS[state] + "，未执行本次远程变更。", row["id"]),
    )


def expire(db, now, project=None):
    for row in db.execute(
        """SELECT * FROM release_jobs WHERE state='waiting' AND expires<=?
        AND (project=? OR ? IS NULL)""",
        (now, project, project),
    ).fetchall():
        _retire(db, row, "expired", "发布智能体", "预检超过 30 分钟，请重新核验。", now)


VERIFY_STEPS = (
    "只读核对当前链接指向的在用版本，不要切换或重启。",
    "只读访问本机健康端点，记录 UP、DOWN 或无法确认。",
    "只读核对当前制品摘要，不要重新传输 JAR。",
    "只读记录观察到的版本、健康状态和摘要，写入核实回执后再登记结论。",
)
HEALTHS = ("UP", "DOWN", "无法确认")


def init(db):
    install(db, SCHEMA)
    cols = {row[1] for row in db.execute("PRAGMA table_info(release_jobs)")}
    if "verify" not in cols:
        db.execute("ALTER TABLE release_jobs ADD COLUMN verify TEXT DEFAULT '{}'")
    if "lockfp" not in cols:
        db.execute("ALTER TABLE release_jobs ADD COLUMN lockfp TEXT DEFAULT ''")
    package_release.init(db)
    now = int(time.time())
    for r in db.execute("SELECT * FROM release_jobs WHERE state IN ('deploying','checking')").fetchall():
        unknown = r["mode"] == "ssh" and r["state"] == "deploying"
        msg = "服务已中断，远程结果未知，请人工核实，未自动重发" if unknown else "服务已中断，请核实执行结果"
        state = "uncertain" if unknown else "interrupted"
        _event(db, r["id"], "发布智能体", state, msg, now)
        db.execute("UPDATE tasks SET status='failed',summary=? WHERE id=?", (msg, r["id"]))
        if unknown:
            _incident(db, r, msg, now)
    # A pre-upgrade request lacks the saved target generation and cannot safely be replayed.
    db.execute("""UPDATE tasks SET status='failed',summary='旧版预检已失效，请重新预检',result=json_set(result,'$.canConfirm',json('false'))
              WHERE kind='ssh' AND status='waiting' AND NOT EXISTS(SELECT 1 FROM release_jobs j WHERE j.id=tasks.id)""")
    expire(db, now)


def _drop_lock(row):
    mark = row["lockfp"] if "lockfp" in row.keys() else ""
    release_lock.release(row["target"], row["id"], mark)


def _generation(db, project, target, mode):
    # Row ids are a strictly increasing target-local guard within this append-only event table.
    row = db.execute(
        """SELECT coalesce(max(e.seq),0) FROM release_events e JOIN release_jobs j ON j.id=e.job
        WHERE j.project=? AND j.target=? AND j.mode=? AND e.state='deploying'""",
        (project, target, mode),
    ).fetchone()
    return row[0]


def _identity(db, person, raw):
    if person:
        row = db.execute("SELECT name FROM team_users WHERE id=? AND enabled=1", (person,)).fetchone()
        if not row:
            raise ValueError("当前发布经办人不可用")
        return row["name"]
    return checked(raw.get("actor", ""), 40) or "本机用户"


def register(db, project, key, kind, fields, raw, member, created):
    if kind not in ("deploy", "ssh", "package"):
        return
    if not isinstance(raw, dict):
        raise ValueError("请检查变更计划格式")
    actor = _identity(db, member, raw)
    mode = "local" if kind == "deploy" else kind
    target = (
        "sandbox"
        if mode == "local"
        else "package"
        if mode == "package"
        else deploy._checked(fields.get("target", ""), deploy.ALIAS, "目标别名")
    )
    version = deploy._checked(fields.get("version", ""), deploy.VERSION, "版本号")
    action = checked(fields.get("action", "发布"), 12)
    if action not in ("发布", "回滚"):
        raise ValueError("请选择发布或回滚")
    plan = {
        k: checked(raw.get(k, ""), limit) for k, limit in (("change", 80), ("scope", 800), ("fallback", 800))
    }
    plan["proof"] = release_proof.snapshot(db, project, raw.get("proof"))
    if mode in ("ssh", "package"):
        regime_pack.require_replaced(db, project)
    state = "checking" if mode in ("ssh", "package") else "deploying"
    generation = _generation(db, project, target, mode) if mode in ("ssh", "package") else 0
    db.execute(
        """INSERT INTO release_jobs(id,project,mode,target,version,action,created,updated,actor,requester,state,summary,plan,generation)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,'',?,?)""",
        (
            key,
            project,
            mode,
            target,
            version,
            action,
            created,
            created,
            actor,
            member or "",
            state,
            dump(plan),
            generation,
        ),
    )
    _event(
        db,
        key,
        actor,
        state,
        "提交 SSH 离线预检"
        if mode == "ssh"
        else "提交工程包预检"
        if mode == "package"
        else "提交本地沙箱" + action,
        created,
    )


def dispatch(service, project, key, confirmed):
    with service.db() as db:
        r = _get(db, project, key)
        if confirmed and (r["mode"] not in ("ssh", "package") or r["state"] != "deploying" or not r["approved"]):
            raise ValueError("远程变更尚未获得有效确认")
        if r["mode"] in ("ssh", "package") and not confirmed and r["state"] != "checking":
            raise ValueError("预检任务状态已变化")
        if r["mode"] in ("ssh", "package"):
            regime_pack.require_replaced(db, project)
        if confirmed and r["mode"] == "ssh":
            release_lock.require_holder(r["target"], key, r["lockfp"] if "lockfp" in r.keys() else "")
        return release_proof.verify(db, r, service)


def _incident(db, job, reason, now):
    if job["ticket"]:
        return
    ticket = uuid4().hex
    content = dict(
        actor="发布智能体",
        owner=job["actor"],
        task=job["id"],
        status="待处理",
        due="",
        note="",
        retest="",
        history=[],
        title=f"核验远程发布 · {job['target']} / {job['version']}",
        category="实施问题",
        priority="高",
        evidence=f"目标 {job['target']} · {job['version']}\n{reason}\n请核对服务状态、实际版本与健康检查记录，避免重复发布。",
    )
    operations.write_ticket(db, ticket, content, now, True, job["project"])
    db.execute("UPDATE release_jobs SET ticket=? WHERE id=?", (ticket, job["id"]))


def failed(db, project, key, exc, reason):
    row = _get(db, project, key)
    now = int(time.time())
    state = exc.outcome if isinstance(exc, deploy.ReleaseError) else "blocked"
    if row["mode"] == "ssh" and row["state"] == "deploying" and not isinstance(exc, ValueError):
        state = "uncertain"
        reason = "执行异常，远程状态待人工核对。"
    _event(db, key, "发布智能体", state, reason, now)
    if state in ("uncertain", "recovered"):
        _incident(db, row, reason, now)
    if row["mode"] == "ssh" and state != "uncertain":
        _drop_lock(row)


def finish(db, project, key, result, now):
    r = _get(db, project, key)
    state = r["state"]
    if state == "checking":
        if r["generation"] != _generation(db, project, r["target"], r["mode"]):
            raise ValueError("目标已有新的变更，请重新预检")
        ready = result.get("canConfirm") is True
        expires = now + VALID_FOR if ready else 0
        preview = {k: result[k] for k in ("summary", "rows", "previewId", "artifact") if k in result}
        version = (result.get("artifact") or {}).get("version") or r["version"]
        db.execute(
            "UPDATE release_jobs SET preflight=?,expires=?,version=? WHERE id=?",
            (dump(preview), expires, version, key),
        )
        if ready:
            result["expires"] = expires
        state = "waiting" if ready else "blocked"
    else:
        receipt = result["receipt"]
        state = "released" if r["mode"] in ("ssh", "package") else "verified"
        db.execute(
            "UPDATE release_jobs SET receipt=?,version=? WHERE id=?", (dump(receipt), receipt["version"], key)
        )
        if r["mode"] == "package":
            package_release.apply(db, project, receipt)
        if r["mode"] == "ssh" and state == "released":
            _drop_lock(r)
    _event(db, key, "发布智能体", state, result["summary"], now)


def approve(db, project, key, digest, person=None, details=None):
    row = _get(db, project, key)
    now = int(time.time())
    raw = details or {}
    preview = json.loads(row["preflight"])
    if row["mode"] not in ("ssh", "package") or row["state"] != "waiting" or not digest or preview.get("previewId") != digest:
        raise ValueError("预检已失效或摘要不匹配，请重新核验")
    if row["expires"] <= now:
        raise ValueError("预检已过期，请重新核验")
    if person:
        person.require(project, "confirm")
        if person.id == row["requester"]:
            raise ValueError("需要另一位拥有确认权限的成员审批")
    else:
        raise ValueError("发布确认须启用团队模式，并由另一位有确认权限的成员审批。单机模式可做预检、撤回、本地沙箱和离线演练，但不能确认远程发布或切换工程包。")
    if row["mode"] in ("ssh", "package"):
        regime_pack.require_replaced(db, project)
    actor = person.name
    note = review_gate.require_note(raw.get("note", ""), "发布必须附带复核意见")
    verified = release_proof.verify(db, row)
    if not verified:
        require_proof = True
        if row["mode"] == "ssh":
            config = os.environ.get("RESOFT_DEPLOY_CONFIG")
            if config:
                target_cfg = json.loads(deploy._trusted_file(config).read_text("utf-8"))["targets"].get(row["target"], {})
                require_proof = target_cfg.get("requireProof", True) is not False
        if require_proof:
            raise ValueError("发布必须附带已通过的测试结果")
    if row["generation"] != _generation(db, project, row["target"], row["mode"]):
        raise ValueError("目标已有其他变更，请重新预检")
    for other in db.execute(
        """SELECT * FROM release_jobs WHERE project=? AND mode=? AND target=? AND id!=?""",
        (project, row["mode"], row["target"], key),
    ).fetchall():
        if other["state"] == "deploying":
            raise ValueError("目标正进行其他变更，稍后请重新预检")
        if other["state"] == "uncertain" and not other["resolution"]:
            raise ValueError("该环境有待核实的发布记录，请先登记核实结论")
        if other["state"] == "waiting":
            _retire(db, other, "expired", "发布智能体", "其他变更已获确认。", now)
    mark = ""
    if row["mode"] == "ssh":
        held = release_lock.holder(row["target"])
        occupant = held.get("job")
        held_mark = held.get("fingerprint") or ""
        if occupant and occupant != key:
            local = db.execute(
                "SELECT state,resolution FROM release_jobs WHERE id=?", (occupant,)
            ).fetchone()
            stale = local and not (
                local["state"] == "deploying" or (local["state"] == "uncertain" and not local["resolution"])
            )
            if stale:
                release_lock.release(row["target"], occupant, held_mark)
            else:
                raise ValueError(release_lock.BUSY)
        mark = release_lock.acquire(row["target"], key, project, json.loads(row["plan"]).get("change", ""))
        db.execute("UPDATE release_jobs SET lockfp=? WHERE id=?", (mark, key))
    try:
        db.execute("UPDATE release_jobs SET reviewer=?,approved=?,note=? WHERE id=?", (actor, now, note, key))
        _event(db, key, actor, "deploying", "确认制品、目标和变更范围。" + note, now)
    except Exception:
        if row["mode"] == "ssh":
            release_lock.release(row["target"], key, mark)
        raise


def decision(db, row, body, person, op):
    actor = person.name if person else checked(body.get("actor", ""), 40) or "本机用户"
    note = checked(body.get("note", ""), 800)
    if not note:
        raise ValueError("请填写处理依据")
    now = int(time.time())
    if op == "resolve":
        if row["state"] not in ("recovered", "uncertain") or row["resolution"]:
            raise ValueError("该记录无需再次核实")
        result = body.get("result")
        if result not in ("已核实原版本运行", "已核实新版本运行", "已隔离服务并转人工处理"):
            raise ValueError("请选择实际核实结果")
        collected = _require_receipt(row)
        _match_receipt(db, row, result, collected)
        msg = (
            f"{result}。观察版本 {_shown_version(collected.get('observedVersion') or '')}，健康 {collected['health']}。"
            f"{note}"
        )
        db.execute("UPDATE release_jobs SET resolution=? WHERE id=?", (msg, row["id"]))
        db.execute(
            "INSERT INTO release_events(job,created,actor,state,summary)VALUES(?,?,?,'reconciled',?)",
            (row["id"], now, actor, msg),
        )
        db.execute("UPDATE release_jobs SET updated=? WHERE id=?", (now, row["id"]))
        if row["mode"] == "ssh":
            _drop_lock(row)
        if row["ticket"]:
            item = db.execute(
                "SELECT content FROM cases WHERE id=? AND project=?", (row["ticket"], row["project"])
            ).fetchone()
            issue = json.loads(item["content"])
            issue.update(actor=actor, note=f"发布核实 · {msg}")
            operations.write_ticket(db, row["ticket"], issue, now)
    else:
        if row["state"] != "waiting":
            raise ValueError("仅待审批的预检可以撤回或退回")
        if person:
            if op == "withdraw" and person.id != row["requester"]:
                raise ValueError("仅提交人可以撤回")
            if op == "reject" and person.id == row["requester"]:
                raise ValueError("请由其他审批人退回")
        _retire(db, row, "withdrawn" if op == "withdraw" else "rejected", actor, note, now)
    return dict(id=row["id"])


def rehearse(db, project, body, person):
    case = checked(body.get("scenario"), 24)
    result = release_drill.run(case)
    key = uuid4().hex
    now = int(time.time())
    actor = person.name if person else checked(body.get("actor", ""), 40) or "本机用户"
    db.execute(
        """INSERT INTO tasks(id,project,batch,kind,title,created,status,summary,filename,prompt,payload,result,model)
      VALUES(?,?,?,'deploy',?,?,'done',?,?,'离线演练',?,?,'接收端演练')""",
        (
            key,
            project,
            key,
            "离线演练 · " + result["metrics"][0]["value"],
            now,
            result["summary"],
            result["filename"],
            dump(dict(drill=case)),
            dump(result),
        ),
    )
    db.execute("INSERT INTO indexed_tasks VALUES(?)", (key,))
    db.execute(
        """INSERT INTO release_jobs(id,project,mode,target,version,action,created,updated,actor,requester,state,summary,plan,receipt)
      VALUES(?,?,'drill','offline','1.1.0','演练',?,?,?,?,'drilled',?,?,?)""",
        (
            key,
            project,
            now,
            now,
            actor,
            person.id if person else "",
            result["summary"],
            dump(dict(scenario=case)),
            dump(result["receipt"]),
        ),
    )
    if person:
        db.execute("INSERT INTO team_submission VALUES(?,?,?)", (key, person.id, project))
    for label, status, note in result["rows"]:
        db.execute(
            "INSERT INTO release_events(job,created,actor,state,summary)VALUES(?,?,?,'drill',?)",
            (key, now, actor, f"{label} · {status} · {note}"),
        )
    _event(db, key, "发布智能体", "drilled", result["summary"], now)
    return dict(id=key)


def _summary(row):
    result = {
        k: row[k]
        for k in (
            "id",
            "mode",
            "target",
            "version",
            "action",
            "created",
            "updated",
            "actor",
            "state",
            "summary",
            "expires",
            "reviewer",
            "approved",
            "ticket",
            "resolution",
        )
    }
    return result | dict(label=LABELS[row["state"]], change=json.loads(row["plan"]).get("change", ""))


def _shown_version(version):
    return version or "无在用版本"


def _running_after(current, job):
    resolution = job["resolution"] or ""
    if job["state"] == "released" or resolution.startswith("已核实新版本运行"):
        return job["version"]
    if resolution.startswith("已隔离服务并转人工处理"):
        return ""
    return current


def _previous_version(db, row):
    current = db.execute("SELECT rowid FROM release_jobs WHERE id=?", (row["id"],)).fetchone()
    bound = current["rowid"] if current else 0
    history = db.execute(
        """SELECT version,state,resolution FROM release_jobs
           WHERE project=? AND mode=? AND target=? AND id!=?
             AND (created<? OR (created=? AND rowid<?))
           ORDER BY created ASC, rowid ASC""",
        (row["project"], row["mode"], row["target"], row["id"], row["created"], row["created"], bound),
    ).fetchall()
    running = ""
    for job in history:
        running = _running_after(running, job)
    return running


def _verify_state(row):
    try:
        collected = json.loads(row["verify"] or "{}")
    except (TypeError, ValueError, KeyError):
        collected = {}
    if not isinstance(collected, dict):
        collected = {}
    return collected


def _verify_view(db, row):
    if row["state"] not in ("uncertain", "recovered"):
        return dict(steps=[], candidate=row["version"], previous="", collected={})
    return dict(
        steps=list(VERIFY_STEPS),
        candidate=row["version"],
        previous=_previous_version(db, row),
        collected=_verify_state(row),
    )


def _require_receipt(row):
    collected = _verify_state(row)
    health = collected.get("health")
    version = collected.get("observedVersion") or ""
    if health not in HEALTHS:
        raise ValueError("请先按只读步骤采集核实回执")
    if health == "UP" and not re.fullmatch(deploy.VERSION, version):
        raise ValueError("请先按只读步骤采集核实回执")
    if version and not re.fullmatch(deploy.VERSION, version):
        raise ValueError("请先按只读步骤采集核实回执")
    return collected


def _match_receipt(db, row, result, collected):
    version = collected.get("observedVersion") or ""
    health = collected["health"]
    previous = _previous_version(db, row)
    artifact = json.loads(row["preflight"] or "{}").get("artifact") or {}
    digest = collected.get("sha256") or ""
    if result == "已核实新版本运行":
        if health != "UP" or version != row["version"]:
            raise ValueError("核实结论与回执不符：新版本须为本次目标版本且健康为 UP")
        if digest and artifact.get("sha256") and digest != artifact["sha256"]:
            raise ValueError("核实结论与回执不符：新版本摘要须与预检制品一致")
        return
    if result == "已核实原版本运行":
        if health != "UP":
            raise ValueError("核实结论与回执不符：原版本运行须健康为 UP")
        if not re.fullmatch(deploy.VERSION, version):
            raise ValueError("核实结论与回执不符：原版本须填写观察到的版本号")
        if previous and version != previous:
            raise ValueError("核实结论与回执不符：原版本须与上次成功发布版本一致")
        if not previous and version == row["version"]:
            raise ValueError("核实结论与回执不符：原版本不能写成此次目标版本")
        return
    if result == "已隔离服务并转人工处理":
        if health == "UP":
            raise ValueError("核实结论与回执不符：隔离处理时健康不能为 UP")
        return
    raise ValueError("请选择实际核实结果")


def collect(db, row, body, person):
    if row["state"] not in ("uncertain", "recovered") or row["resolution"]:
        raise ValueError("该记录无需采集核实回执")
    actor = person.name if person else checked(body.get("actor", ""), 40) or "本机用户"
    version = checked(body.get("observedVersion", ""), 40)
    health = checked(body.get("health", ""), 12)
    digest = checked(body.get("sha256", ""), 64)
    note = checked(body.get("note", ""), 800)
    if health not in HEALTHS:
        raise ValueError("请选择健康检查结果")
    if version in ("", "无在用版本"):
        if health == "UP":
            raise ValueError("请填写只读观察到的版本号")
        version = ""
    elif not re.fullmatch(deploy.VERSION, version):
        raise ValueError("请填写只读观察到的版本号")
    if digest and not re.fullmatch(deploy.SHA, digest):
        raise ValueError("制品摘要须为 64 位小写十六进制")
    if not note:
        raise ValueError("请填写只读核实说明")
    now = int(time.time())
    payload = dict(observedVersion=version, health=health, sha256=digest, note=note, actor=actor, created=now)
    db.execute("UPDATE release_jobs SET verify=?,updated=? WHERE id=?", (dump(payload), now, row["id"]))
    db.execute(
        "INSERT INTO release_events(job,created,actor,state,summary)VALUES(?,?,?,'inspected',?)",
        (row["id"], now, actor, f"只读核实回执 · {_shown_version(version)} · {health}。{note}"),
    )
    return dict(id=row["id"])


def _details(db, row, person):
    preview = json.loads(row["preflight"])
    own = not person or person.id == row["requester"]
    if person and not (person.rights(row["project"]) & {"deploy", "confirm"}):
        preview.pop("rows", None)
        preview.pop("previewId", None)
    events = []
    for item in db.execute("SELECT * FROM release_events WHERE job=? ORDER BY seq", (row["id"],)):
        events.append(dict(item) | dict(label=_event_label(item["state"])))
    changes = []
    if row["state"] == "waiting":
        try:
            release_proof.verify(db, row)
        except ValueError as exc:
            changes.append(str(exc))
        for other in db.execute(
            """SELECT state FROM release_jobs WHERE project=? AND mode=? AND target=? AND id!=? AND
              (state='deploying' OR (state='uncertain' AND resolution=''))""",
            (row["project"], row["mode"], row["target"], row["id"]),
        ):
            changes.append(
                "目标正进行其他变更" if other["state"] == "deploying" else "同环境存在待核实的远程变更"
            )
        if row["mode"] == "ssh":
            try:
                held = release_lock.holder(row["target"])
            except (KeyError, ValueError, OSError):
                held = {}
            if held.get("job") and held.get("job") != row["id"]:
                changes.append(release_lock.BUSY)
    extra = {}
    if row["mode"] == "ssh":
        extra["rollback"] = [dict(item) for item in ROLLBACK]
        saved = row["lockfp"] if "lockfp" in row.keys() else ""
        if saved:
            extra["fingerprint"] = saved
        else:
            try:
                extra["fingerprint"] = release_lock.fingerprint(row["target"])
            except (KeyError, ValueError, OSError):
                extra["fingerprint"] = ""
    elif row["mode"] == "package":
        extra["rollback"] = [dict(item) for item in ROLLBACK]
    return _summary(row) | dict(
        own=own,
        preflight=preview,
        events=events,
        reviewNote=row["note"],
        plan=json.loads(row["plan"]),
        receipt=json.loads(row["receipt"]),
        holds=list(dict.fromkeys(changes)),
        verify=_verify_view(db, row),
        **extra,
    )


def _index(db, project, body):
    offset = body.get("offset", 0)
    if type(offset) is not int or not 0 <= offset <= 1000000:
        raise ValueError("列表偏移无效")
    q = checked(body.get("q", ""), 100)
    mode = checked(body.get("mode", ""), 12)
    state = checked(body.get("state", ""), 30)
    params = (project, mode, mode, state, state, q)
    where = """ FROM release_jobs WHERE project=? AND (?='' OR mode=?) AND (?='' OR state=?) AND
          instr(lower(target||' '||version||' '||actor||' '||id||' '||coalesce(json_extract(plan,'$.change'),'')),lower(?))>0"""
    rows = db.execute(
        "SELECT *" + where + " ORDER BY updated DESC,rowid DESC LIMIT 30 OFFSET ?", (*params, offset)
    )
    stats = db.execute(
        """SELECT count(*) total, count(*) FILTER(WHERE state='waiting') waiting,
       count(*) FILTER(WHERE state IN ('checking','deploying')) busy,
       count(*) FILTER(WHERE state='uncertain' AND resolution='') uncertain,
       count(*) FILTER(WHERE state='released') healthy FROM release_jobs WHERE project=?""",
        (project,),
    ).fetchone()
    last = [
        dict(r)
        for r in db.execute(
            """WITH ranked AS (SELECT id,target,version,state,updated,resolution,
        row_number() OVER (PARTITION BY target ORDER BY updated DESC,rowid DESC) n FROM release_jobs
        WHERE project=? AND mode='ssh' AND state IN ('released','recovered','uncertain','deploying'))
        SELECT * FROM ranked WHERE n=1""",
            (project,),
        )
    ]
    return dict(
        items=[_summary(r) for r in rows],
        total=db.execute("SELECT count(*)" + where, params).fetchone()[0],
        stats=dict(stats),
        offset=offset,
        labels=LABELS,
        last=last,
    )


def export(detail):
    plan = detail["plan"]
    fields = [
        ("记录编号", detail["id"]),
        ("环境", detail["target"]),
        ("类型", dict(local="本地沙箱", ssh="受控 SSH", drill="离线演练", package="取数工程包")[detail["mode"]]),
        ("版本", detail["version"]),
        ("结果", detail["label"]),
        ("摘要", detail["summary"]),
        ("经办人", detail["actor"]),
        ("审批人", detail["reviewer"]),
        ("变更编号", detail["change"]),
        ("范围", plan.get("scope")),
        ("恢复预案", plan.get("fallback")),
        ("复核意见", detail["reviewNote"]),
        ("人工核实", detail["resolution"]),
        ("问题编号", detail["ticket"]),
    ]
    observed = (detail.get("verify") or {}).get("collected") or {}
    ref = plan.get("proof") or {}
    before = detail["preflight"]
    rows = [
        ("预检制品", before.get("artifact", {}).get("sha256")),
        ("预检有效期", handover._when(detail["expires"]) if detail["expires"] else None),
        ("验证依据", ref.get("title")),
        ("依据编号", ref.get("id")),
        ("依据摘要", ref.get("sha")),
        ("回执状态", detail["receipt"].get("status")),
        ("回执摘要", detail["receipt"].get("sha256")),
        ("回执版本", detail["receipt"].get("version")),
        ("核实回执版本", _shown_version(observed.get("observedVersion") or "") if observed.get("health") else observed.get("observedVersion")),
        ("核实回执健康", observed.get("health")),
        ("核实回执摘要", observed.get("sha256")),
        ("核实回执说明", observed.get("note")),
    ]
    sheets = [
        handover._sheet("发布记录", ["项目", "取值"], fields + rows, [22, 88]),
        handover._sheet(
            "事件历史",
            ["北京时间", "处理人", "阶段", "摘要"],
            [[handover._when(v["created"]), v["actor"], v["label"], v["summary"]] for v in detail["events"]],
            [25, 18, 22, 80],
        ),
        handover._sheet(
            "回退清单",
            ["范围", "步骤"],
            [[item["area"], item["step"]] for item in detail.get("rollback") or ROLLBACK],
            [18, 88],
        ),
    ]
    raw = mapping_excel.write_workbook(sheets)
    return handover.Download(
        io.BytesIO(raw),
        len(raw),
        "release-" + detail["id"][:8] + ".xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def ticket(detail):
    plan = detail["plan"]
    payload = dict(
        change=detail["change"],
        id=detail["id"],
        target=detail["target"],
        version=detail["version"],
        action=detail["action"],
        state=detail["label"],
        fingerprint=detail.get("fingerprint", ""),
        scope=plan.get("scope", ""),
        fallback=plan.get("fallback", ""),
        rollback=detail.get("rollback") or [dict(item) for item in ROLLBACK],
    )
    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode()
    return handover.Download(
        io.BytesIO(raw),
        len(raw),
        "release-ticket-" + detail["id"][:8] + ".json",
        "application/json",
    )


def safe_task(task, person):
    if person and task["kind"] == "ssh" and not person.rights(task["project"]) & {"deploy", "confirm"}:
        # Preserve lifecycle and artifact verdict for project readers, not the target address.
        r = task["result"]
        r.pop("previewId", None)
        if r.get("rows") and r["rows"][0][0] == "目标环境":
            r["rows"][0][2] = "仅部署与审批人员可见"
            r["content"] = r["summary"]
    return task


def report_rows(service, project):
    with service.db() as db:
        return [
            dict(row) | dict(label="已人工核实" if row["state"] == "reconciled" else _event_label(row["state"]))
            for row in db.execute(
                """
         SELECT j.id,j.mode,j.version,e.seq,e.created,e.state FROM release_events e JOIN release_jobs j ON j.id=e.job
         WHERE j.project=? AND e.state!='drill' ORDER BY e.seq""",
                (project,),
            )
        ]


def handle(service, body, person=None):
    from . import release_tools

    project = checked(body.get("project"), 50)
    op = checked(body.get("op"), 20)
    with service.db() as db:
        operations._require_project(db, project)
        if op in ("withdraw", "reject", "resolve", "collect", "exercise"):
            db.execute("BEGIN IMMEDIATE")
        if op == "kit":
            return release_tools.kit(project)
        if op == "exercise":
            return rehearse(db, project, body, person)
        if op == "proofs":
            return release_proof.choices(db, project, body.get("q", ""))
        if op == "pkgList":
            return package_release.inventory(service, project)
        if op == "pkgReg":
            return package_release.register(service, project, body, person)
        if op in ("index", "detail", "export", "ticket", "withdraw", "reject"):
            expire(db, int(time.time()), project)
        if op == "index":
            return _index(db, project, body)
        row = _get(db, project, body.get("id"))
        if op == "detail":
            return _details(db, row, person)
        if op == "export":
            return export(_details(db, row, person))
        if op == "ticket":
            return ticket(_details(db, row, person))
        if op == "collect":
            return collect(db, row, body, person)
        if op in ("withdraw", "reject", "resolve"):
            return decision(db, row, body, person, op)
        if op == "advise":
            detail = _details(db, row, person)
    if op == "advise":
        return release_tools.advise(detail, body.get("model") is True)
    raise ValueError("未识别发布管理操作")
