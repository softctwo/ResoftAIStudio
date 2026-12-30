"""Durable project runs with a locked comparison basis, retests and an acceptance trail."""

from __future__ import annotations
import csv
import hashlib
import io
import json
import os
import sqlite3
import time
from uuid import uuid4

from .bootstrap import install
from . import batch_conditions, batch_cases, batch_filing, batch_queries, book_reviews, issue_closure, logbook
from . import materials, operations, reconciliation
from .reconciliation import dump, required
from .workbench import checked

SCHEMA = (
    materials.SCHEMA
    + batch_cases.SCHEMA
    + """
CREATE TABLE IF NOT EXISTS batch_runs (
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id),family TEXT NOT NULL,
 parent TEXT NOT NULL, revision INTEGER NOT NULL, actor TEXT NOT NULL, created INTEGER NOT NULL,
 state TEXT NOT NULL, step TEXT DEFAULT '', completed INTEGER DEFAULT 0, processed INTEGER DEFAULT 0,
 config TEXT NOT NULL, summary TEXT DEFAULT '{}', sha TEXT DEFAULT '', review TEXT DEFAULT '{}',
 demo INTEGER NOT NULL DEFAULT 0, UNIQUE(family,revision)
);
CREATE INDEX IF NOT EXISTS batch_project ON batch_runs(project,created);
CREATE TABLE IF NOT EXISTS batch_log (
 run TEXT NOT NULL REFERENCES batch_runs(id), created INTEGER NOT NULL, actor TEXT NOT NULL,
 action TEXT NOT NULL, note TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS batch_log_run ON batch_log(run);
"""
)
RUNNING = ("queued", "running", "stopping")


def log(db, key, actor, action, note=""):
    db.execute("INSERT INTO batch_log VALUES(?,?,?,?,?)", (key, int(time.time()), actor, action, note))


def init(db):
    from . import grid_history

    install(db, SCHEMA + grid_history.SCHEMA)
    db.execute(
        "UPDATE batch_runs SET state='failed',step='服务中断，请核对材料后重新运行', completed=? WHERE state IN ('queued','running','stopping')",
        (int(time.time()),),
    )


def _run(db, project, key, ready=False):
    row = db.execute(
        "SELECT * FROM batch_runs WHERE id=? AND project=?", (checked(key, 40), project)
    ).fetchone()
    if not row:
        raise ValueError("当前项目找不到此批次")
    if ready and row["state"] != "ready":
        raise ValueError("批次尚未完成")
    return row


def _latest(db, run):
    if db.execute(
        """SELECT 1 FROM batch_runs WHERE family=? AND revision>? AND state NOT IN ('failed','cancelled')""",
        (run["family"], run["revision"]),
    ).fetchone():
        raise ValueError("已有新的复测版本，请转到最新批次操作")


def _info(row, full=False):
    data = {
        k: row[k]
        for k in (
            "id",
            "family",
            "parent",
            "revision",
            "created",
            "completed",
            "state",
            "step",
            "processed",
            "actor",
            "demo",
        )
    }
    cfg = json.loads(row["config"])
    summary = json.loads(row["summary"])
    review = json.loads(row["review"])
    data.update(
        name=cfg["name"],
        scheme=cfg["scheme"],
        mode=cfg["mode"],
        date=cfg["date"],
        matrix=bool(cfg.get("grid")),
        wire=bool(cfg.get("wire")),
        reviewed=review.get("decision", ""),
        diff=summary.get("diff"),
        total=summary.get("total"),
        filing=batch_filing.shown(cfg),
        filingSeq=int(cfg.get("filingSeq") or 0),
        origin=cfg.get("origin", ""),
        replaces=cfg.get("replaces", ""),
        filingLabel=batch_filing.caption(cfg),
    )
    if full:
        data.update(
            config=cfg,
            summary=summary,
            review={k: v for k, v in review.items() if k != "links"},
            sha=row["sha"],
        )
    return data


def index(service, project):
    with service.db() as db:
        operations._require_project(db, project)
        return [
            _info(r)
            for r in db.execute(
                "SELECT * FROM batch_runs WHERE project=? ORDER BY created DESC,rowid DESC", (project,)
            )
        ]


def report_rows(service, project):
    """Metadata only. Exclude file names, raw cells, signatures and issue notes."""
    with service.db() as db:
        return [
            dict(r)
            for r in db.execute(
                """SELECT family, revision, completed, demo,
                    json_extract(config,'$.name') name, json_extract(config,'$.date') date,
                    json_extract(summary,'$.total') total, json_extract(summary,'$.diff') diff,
                    json_extract(summary,'$.groupDiff') groups,
                    json_extract(summary,'$.changes.未再检出') cleared,
                    json_extract(summary,'$.changes.新增') added,
                    json_extract(summary,'$.changes.复发') recurring,
                    (SELECT count(*) FROM json_each(batch_runs.summary,'$.conditions') c
                      WHERE json_extract(c.value,'$.triggered')=0 OR json_extract(c.value,'$.holds')>0
                         OR json_extract(c.value,'$.unknown')>0) conditionGaps,
                    json_extract(review,'$.decision') decision, json_extract(review,'$.created') signed,
                    coalesce(json_extract(config,'$.filing'), '原报') filing,
                    coalesce(json_extract(config,'$.filingSeq'), 0) filingSeq,
                    coalesce(json_extract(config,'$.origin'), '') origin,
                    coalesce(json_extract(config,'$.replaces'), '') replaces
                   FROM batch_runs WHERE project=? AND state='ready' ORDER BY revision DESC""",
                (project,),
            )
        ]


def _docs(db, project, config):
    return {side: materials.get(db, project, config[side]["id"]) for side in reconciliation.SIDES}


def _checks(run, cfg, summary, links):
    if not summary:
        return []
    from .wire_plan import dated

    inputs = (
        "两份文件内容完全一致，须说明两侧独立取数依据" if cfg["sameSource"] else "已锁定两侧材料与核对配置"
    )
    invalid = sum(p["invalid"] + p["missing"] for p in summary["profiles"].values())
    critical = sum(summary["reasons"].get(r, 0) for r in ("主键重复", "分组缺失", "主键缺失", "金额无效"))
    remaining = sum(t["ticket"]["status"] != "已关闭" for t in links)
    removed = summary["changes"].get("已移除", 0)
    return [
        *(
            [
                dict(
                    label="字段范围",
                    status="explain"
                    if any(c["kind"] == "omit" for c in cfg["wire"]["columns"]) or not dated(cfg)
                    else "ok",
                    note="核对未比较字段与原始时点依据。"
                    + (
                        "至少一侧未指定报告日，请确认文件所属日期。"
                        if not dated(cfg)
                        else (
                            "已按文件级或逐笔约定核实两侧报告日。"
                            if summary["wire"].get("xml")
                            else "已逐笔核实报告日。"
                        )
                    ),
                )
            ]
            if cfg.get("wire")
            else []
        ),
        dict(label="材料独立性", status="explain" if cfg["sameSource"] else "ok", note=inputs),
        *(
            [
                dict(
                    label="表样取值",
                    status="explain",
                    note="存在需核实的表样口径，经办说明为 " + cfg["grid"]["note"],
                )
            ]
            if cfg.get("grid") and cfg["grid"]["summary"]["needsNote"]
            else []
        ),
        dict(
            label="核对基础",
            status="block" if invalid or critical else "ok",
            note=f"缺失主键或无效字段 {invalid:,} 项，主键及分组等异常 {critical:,} 组"
            if cfg.get("wire")
            else f"空键或无效金额 {invalid:,} 项，主键及分组等异常 {critical:,} 组",
        ),
        dict(
            label="报文字段" if cfg.get("wire") else "金额与属性",
            status="explain" if summary["diff"] or summary["groupDiff"] else "ok",
            note=(
                f"异常业务键 {summary['diff']:,} 个，已配对字段差异 {summary['wire']['diff']:,} 处，"
                f"无效 {summary['wire']['invalid']:,} 处，暂不换算 {summary['wire']['hold']:,} 处"
            )
            if cfg.get("wire")
            else f"核对差异 {summary['diff']:,} 项，汇总差异 {summary['groupDiff']:,} 组",
        ),
        dict(
            label="质量规则",
            status="block" if summary["failures"] else "ok",
            note=f"附加规则 {len(cfg['rules'])} 条，违规 {summary['failures']:,} 次"
            if cfg["rules"]
            else "仅执行内置核对检查，未配置附加规则",
        ),
        *(
            [dict(label="条件覆盖", status=grade, note=batch_conditions.note(summary))]
            if (grade := batch_conditions.status(cfg, summary))
            else []
        ),
        dict(
            label="复测范围",
            status="explain" if removed else "ok",
            note=f"双方均已移除 {removed:,} 项" if run["parent"] else "本版为首次核对",
        ),
        dict(
            label="问题闭环",
            status="block" if remaining else "ok",
            note=f"共关联 {len(links)} 个问题，{remaining} 个尚未关闭"
            + (f"，{exempt} 个为例外关闭" if (exempt := issue_closure.exceptions(links)) else ""),
        ),
    ]


def detail(service, project, key):
    with service.db() as db:
        db.execute("BEGIN")
        row = _run(db, project, key)
        info = _info(row, True)
        docs = _docs(db, project, info["config"])
        snapshot = json.loads(row["review"])
        links = snapshot["links"] if "links" in snapshot else batch_cases.linked(db, row)
        from . import delta_store

        checks = delta_store.gate(db, row, _checks(row, info["config"], info["summary"], links))
        events = [
            dict(r)
            for r in db.execute(
                "SELECT created,actor,action,note FROM batch_log WHERE run=? ORDER BY rowid DESC", (key,)
            )
        ]
        return info | dict(docs=docs, links=links, checks=checks, events=events)


def _folder(service, project):
    return service.root / project / "reconciliation"


def result(service, project, key):
    return _folder(service, project) / (key + ".sqlite3")


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def verify_result(service, project, run):
    path = result(service, project, run["id"])
    if not path.is_file() or digest(path) != run["sha"]:
        raise ValueError("批次结果缺失或校验值不一致，请恢复备份后重新执行")
    return path


def submit(service, project, body, demo=0, *, inline=None, grid=None, wire=None):
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        key = enqueue(db, project, body, demo, grid=grid, wire=wire)
        if inline:
            inline(db, key)
    if inline:
        execute(service, project, key)
    else:
        service.workers.submit(execute, service, project, key)
    return dict(id=key)


def enqueue(db, project, body, demo=0, *, grid=None, wire=None, reuse_filing=False):
    """Queue in a caller-owned write transaction, including any project-specific receipts."""
    operations._require_project(db, project)
    actor = required(body.get("actor"), 40, "请填写经办人")
    key = uuid4().hex
    parent = checked(body.get("parent", ""), 40)
    if (
        db.execute(
            "SELECT count(*) FROM batch_runs WHERE state IN ('queued','running','stopping')"
        ).fetchone()[0]
        >= 6
    ):
        raise ValueError("批次队列已满，请稍后重试")
    family = key
    revision = 1
    if parent:
        prior = _run(db, project, parent, True)
        _latest(db, prior)
        family = prior["family"]
        revision = db.execute("SELECT max(revision)+1 FROM batch_runs WHERE family=?", (family,)).fetchone()[
            0
        ]
        if body.get("filing") == "重报" or body.get("replaces"):
            raise ValueError("重报须另开批次并引用被替换批次，不能作为原批复测覆盖验收结论")
        if set(body) - {"parent", "left", "project", "actor", "op"}:
            raise ValueError("复测只允许更换本次材料，基准和口径已锁定")
        batch_filing.guard_retest(db, project, prior)
        base = json.loads(prior["config"])
        if bool(base.get("grid")) != bool(grid):
            raise ValueError("表样批次需通过报表表样入口预检后复测")
        if bool(base.get("wire")) != bool(wire):
            raise ValueError("报文批次须按原报文结构复测")
        if not wire and not isinstance(body.get("left"), dict):
            raise ValueError("请上传新的本次材料")
        cfg = wire or reconciliation.configure(db, project, base | {"left": body["left"]})
        batch_filing.inherit(cfg, base)
        old, new = (materials.get(db, project, item["left"]["id"]) for item in (base, cfg))
        if new["sha"] == old["sha"] and base["left"]["sheet"] == cfg["left"]["sheet"]:
            raise ValueError("复测文件内容与上一版相同，请选择修复后的数据")
    else:
        cfg = wire or reconciliation.configure(db, project, body.get("config"))
        if not wire:
            batch_filing.copy_fields(cfg, body.get("config"))
        if reuse_filing:
            batch_filing.reuse(db, project, cfg)
        else:
            batch_filing.attach(db, project, cfg)
    if grid:
        cfg["grid"] = grid
        for side in reconciliation.SIDES:
            if materials.get(db, project, cfg[side]["id"])["sha"] != grid["sources"][side]["sha"]:
                raise ValueError("表样材料已变化，请重新预检")
    for side in reconciliation.SIDES:
        materials.require_current(db, project, cfg[side], cfg["date"])
        book_reviews.require_material(db, project, cfg[side]["id"])
    # Values 1..3 drive built-in guided retries. 4 is a manually assembled exercise.
    if not demo and (
        (parent and prior["demo"])
        or any(
            materials.is_exercise(db, project, materials.get(db, project, cfg[k]["id"])["sha"])
            for k in reconciliation.SIDES
        )
    ):
        demo = 4
    if cfg["sameSource"] and cfg["left"]["id"] == cfg["right"]["id"]:
        raise ValueError("两侧不能是同一份数据，请选择独立基准或不同工作表")
    db.execute(
        """INSERT INTO batch_runs(id,project,family,parent,revision,actor,created,state,step,config,demo)
           VALUES(?,?,?,?,?,?,?,'queued','等待沙箱执行',?,?)""",
        (key, project, family, parent, revision, actor, int(time.time()), dump(cfg), demo),
    )
    db.executemany(
        "INSERT INTO material_uses VALUES(?,?,?)",
        [(cfg[side]["id"], key, side) for side in reconciliation.SIDES],
    )
    log(
        db,
        key,
        actor,
        "提交复测" if parent else "新建批次",
        "沿用基准与核对口径" if parent else cfg["name"],
    )
    return key


class Cancelled(Exception):
    pass


def execute(service, project, key):
    dest = result(service, project, key)
    tmp = dest.with_suffix(".partial")
    last = 0.0
    current = ""

    def progress(label, n):
        nonlocal last, current
        now = time.monotonic()
        if current == label and now - last < 0.25:
            return
        with service.db() as db:
            if not db.execute(
                """UPDATE batch_runs SET step=?,processed=?,state='running'
                    WHERE id=? AND state IN ('queued','running')""",
                (label, n, key),
            ).rowcount:
                raise Cancelled
        last, current = now, label

    try:
        progress("检查材料", 0)
        dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with service.db() as db:
            run = _run(db, project, key)
            cfg = json.loads(run["config"])
            docs = _docs(db, project, cfg)
            parent = _run(db, project, run["parent"], True) if run["parent"] else None
        previous = verify_result(service, project, parent) if parent else None
        summary = reconciliation.calculate(tmp, service, project, cfg, docs, progress, previous, run=run)
        progress("保存证据与派单", 0)
        sha = digest(tmp)
        with service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if _run(db, project, key)["state"] != "running":
                raise Cancelled
            batch_cases.capture(db, run, summary, cfg)
            os.replace(tmp, dest)
            db.execute(
                "UPDATE batch_runs SET state='ready',step='核对完成',completed=?,processed=?,summary=?,sha=? WHERE id=?",
                (int(time.time()), summary["total"], dump(summary), sha, key),
            )
            log(
                db,
                key,
                "核对智能体",
                "核对完成",
                f"核对 {summary['total']:,} 项，差异 {summary['diff']:,} 项",
            )
    except Exception as exc:
        state, message = "failed", "处理异常，请核对数据格式后重试"
        if isinstance(exc, Cancelled):
            state, message = "cancelled", "已停止核对"
        elif isinstance(exc, UnicodeError):
            message = "编码无法识别，请另存为 UTF-8"
        elif isinstance(exc, ValueError):
            message = str(exc)[:400]
        else:
            if isinstance(exc, (OSError, sqlite3.Error)):
                message = "沙箱存储或数据库异常，请检查磁盘空间与目录权限"
            message = logbook.explain(exc, message, "交付批次", key)
        with service.db() as db:
            db.execute(
                "UPDATE batch_runs SET state=?,step=?,completed=? WHERE id=?",
                (state, message, int(time.time()), key),
            )
            log(db, key, "核对智能体", "执行停止" if state == "cancelled" else "执行失败", message)
        dest.unlink(missing_ok=True)
    finally:
        tmp.unlink(missing_ok=True)


def transition(service, project, body, op):
    key = checked(body.get("id"), 40)
    actor = required(body.get("actor"), 40, "请填写经办人")
    if op == "review":
        with service.db() as db:
            row = _run(db, project, key, True)
            docs = _docs(db, project, json.loads(row["config"]))
        for doc in docs.values():
            materials.verify(service, project, doc)
        verify_result(service, project, row)
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        run = _run(db, project, key, op != "stop")
        if op == "stop":
            if run["state"] not in ("queued", "running"):
                raise ValueError("批次不在执行中")
            db.execute("UPDATE batch_runs SET state='stopping',step='正在停止' WHERE id=?", (key,))
            log(db, key, actor, "请求停止")
            return dict(ok=True)
        _latest(db, run)
        if json.loads(run["review"]):
            raise ValueError("本版已签收，验收记录已锁定")
        summary = json.loads(run["summary"])
        from . import delta_store

        delta_store.require_clear(db, project, family=run["family"])
        if op == "close":
            issue_closure.independent(db, actor, [run["actor"]])
            n = batch_cases.close_verified(db, run, body, summary)
            log(db, key, actor, "确认复测", f"已核实并关闭 {n} 个问题")
            return dict(ok=True, closed=n)
        links = batch_cases.linked(db, run)
        if body.get("versions") != batch_cases.revisions(links):
            raise ValueError("关联问题已更新，请刷新后再复核")
        note = checked(body.get("note", ""), 1000)
        if not note or body.get("confirmed") is not True:
            raise ValueError("请逐项核对验收清单并填写复核意见")
        checks = _checks(run, json.loads(run["config"]), summary, links)
        if actor.casefold() == run["actor"].casefold():
            raise ValueError("复核人与本版经办人应为不同人员")
        if any(c["status"] == "block" for c in checks):
            raise ValueError("有未通过的验收项，请先完成整改或问题复核")
        decision = "已签收"
        exception = checked(body.get("exception", ""), 1000)
        if any(c["status"] == "explain" for c in checks):
            if not exception or body.get("allowException") is not True:
                raise ValueError("本版有待说明事项，请确认例外并记录依据")
            decision = "附说明签收"
        review = dict(
            decision=decision,
            actor=actor,
            created=int(time.time()),
            note=note,
            exception=exception,
            links=links,
        )
        if any(c["label"] == "条件覆盖" and c["status"] == "explain" for c in checks):
            if body.get("checkedDetails") is not True:
                raise ValueError("请核对原始异常明细与本版逐笔检查凭据")
            review["conditionEvidence"] = required(
                body.get("conditionEvidence", ""), 300, "请填写逐笔复核底稿编号与核实依据"
            )
        db.execute("UPDATE batch_runs SET review=? WHERE id=?", (dump(review), key))
        log(db, key, actor, decision, note)
        return dict(ok=True)


def _exercise_bytes(version):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    if version:
        writer.writerow(["业务编号", "报送日期", "机构号", "科目", "币种", "余额", "分类"])
    else:
        writer.writerow(["记录号", "数据日期", "报送机构", "科目码", "币种", "历史余额", "历史分类"])
    for i in range(1, 357):
        amount = 32175 + i * 283
        label = "正常"
        if version in (1, 2):
            if i in (14, 67):
                continue
            if i in (38, 65, 102):
                amount *= 100
            if i in (39, 96):
                label = "待定"
            if i == 41:
                amount = -amount
            if i in (2, 17, 111, 158):
                amount += 2500 if i in (2, 111) else -2500
            if version == 1 and i in (50, 91, 109, 155, 202, 223, 268, 271, 273, 304):
                amount += 91000
            if version == 2 and i in (130, 203):
                amount -= 12580
        values = [
            f"JR-{i:05d}",
            "2026-11-30",
            f"{1 + i % 4:03d}",
            "A" + str(10 + i % 7),
            "CNY",
            amount,
            label,
        ]
        writer.writerow(values)
        if version == 1 and i == 80:
            writer.writerow(values)
    # A separate export convention models the independent baseline.
    return out.getvalue().encode("utf-8-sig")


def _exercise_file(service, version):
    data = _exercise_bytes(version)
    name = f"演练_初始化_V{version}.csv" if version else "演练_历史报送.csv"
    return materials.store(service, "huadong", name, len(data), io.BytesIO(data))


def exercise(service, project, body):
    if project != "huadong":
        raise ValueError("演练仅在内置示例项目提供")
    parent = body.get("parent")
    if parent:
        with service.db() as db:
            run = _run(db, project, parent, True)
            if run["demo"] not in (1, 2):
                raise ValueError("此批次无后续演练文件")
            _latest(db, run)
            stage = run["demo"] + 1
    else:
        stage = 1
    a = _exercise_file(service, stage)
    actor = body.get("actor")
    if parent:
        return submit(service, project, dict(parent=parent, left=dict(id=a["id"]), actor=actor), stage)
    b = _exercise_file(service, 0)

    def pair(x, y):
        return dict(left=x, right=y)

    cfg = dict(
        name="合成 G01 初始化与历史报送比对",
        date="2026-11-30",
        scheme="历史报送",
        mode="detail",
        left=dict(id=a["id"]),
        right=dict(id=b["id"]),
        keys=[pair("业务编号", "记录号")],
        groups=[pair("机构号", "报送机构"), pair("科目", "科目码"), pair("币种", "币种")],
        fields=[pair("分类", "历史分类")],
        dates=pair("报送日期", "数据日期"),
        value=pair("余额", "历史余额"),
        units=pair("元", "元"),
        rules=[
            dict(id="Q01", field="分类", check="enum", arg="正常|关注", message="分类应在允许的码表范围内"),
            dict(id="Q02", field="余额", check="nonnegative", arg="", message="本演练科目余额须为非负数"),
            dict(id="Q03", field="机构号", check="required", arg="", message="机构号必填"),
        ],
    )
    return submit(service, project, dict(actor=actor, config=cfg), stage)


def handle(service, body):
    project = checked(body.get("project"), 50)
    op = checked(body.get("op"), 30)
    if op.startswith("wire"):
        from . import wire_plan

        return wire_plan.handle(service, project, body, op)
    if op.startswith("grid"):
        from . import report_grids

        return report_grids.handle(service, project, body, op)
    if op == "index":
        return dict(items=index(service, project))
    if op == "materials":
        docs = materials.list_files(service, project)
        return dict(
            items=docs if body.get("includeXml") is True else [d for d in docs if d["format"] != "xml"]
        )
    if op == "preview":
        return materials.preview(service, project, body.get("source"))
    if op == "drop":
        return materials.drop(service, project, body.get("id"))
    if op == "submit":
        return submit(service, project, body)
    if op == "exercise":
        return exercise(service, project, body)
    if op in ("close", "review", "stop"):
        return transition(service, project, body, op)
    key = checked(body.get("id"), 40)
    if op == "detail":
        return detail(service, project, key)
    with service.db() as db:
        run = _run(db, project, key, True)
    path = result(service, project, key)
    cfg = json.loads(run["config"])
    if op == "analyze":
        from . import batch_advisor

        return batch_advisor.analyze(service, project, path, run, body.get("model") is True)
    if op == "records":
        if body.get("view") == "conditions":
            return batch_conditions.records(
                verify_result(service, project, run), cfg, json.loads(run["summary"]), body
            )
        return batch_queries.records(path, cfg, body)
    if op == "evidence":
        return batch_queries.evidence(
            path, cfg, body, result(service, project, run["parent"]) if run["parent"] else None
        )
    raise ValueError("未知批次操作")
