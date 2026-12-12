"""User-planned delivery milestones stay separate from automatically observed project activity."""

from __future__ import annotations
import datetime as dt
import json
import time
from . import report, operations, requirements
from .etl_runtime import dump
from .reconciliation import required
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS project_plans(
 project TEXT NOT NULL REFERENCES projects(id),version INTEGER NOT NULL,
 created INTEGER NOT NULL,actor TEXT NOT NULL,reason TEXT NOT NULL,content TEXT NOT NULL,
 PRIMARY KEY(project,version)
);
"""

# Relative windows yield an editable first pass with parallel validation. These are not contract dates.
STAGES = {
    "policy": ("法规与需求", 0, 22, "确认适用条款、责任部门和系统字典"),
    "etl": ("ETL 开发", 10, 53, "确认字段来源并完成源表联调"),
    "test": ("数据测试", 42, 72, "执行全量测试并验证复测覆盖"),
    "compare": ("数据比对", 49, 80, "核对历史与初始化结果并复测差异"),
    "compliance": ("合规校验", 52, 82, "核对制度范围与跨表关系"),
    "delivery": ("项目交付", 82, 100, "复核交接范围并跟踪客户回执"),
    "release": ("应用部署", 78, 96, "核实目标环境、发布依据及健康回执"),
}
FINAL = {"已完成", "不适用"}
STATUS = {"待开始", "推进中", "受阻", *FINAL}


def latest(db, project, version=None):
    if version is not None and (type(version) is not int or version <= 0):
        raise ValueError("请选择有效的计划版本")
    q = "SELECT * FROM project_plans WHERE project=?"
    row = db.execute(
        q + (" AND version=?" if version else " ORDER BY version DESC LIMIT 1"),
        (project, version) if version else (project,),
    ).fetchone()
    if not row:
        if version:
            raise ValueError("本项目没有该计划版本")
        return dict(version=0, items=[])
    return dict(
        version=row["version"],
        items=json.loads(row["content"]),
        actor=row["actor"],
        created=row["created"],
        reason=row["reason"],
    )


def _date(text):
    day = requirements.due(text)
    if not day:
        raise ValueError("请填写计划日期")
    return day


def draft(body):
    start = dt.date.fromisoformat(_date(body.get("start")))
    end = dt.date.fromisoformat(_date(body.get("end")))
    span = (end - start).days
    if span < 0:
        raise ValueError("项目结束日早于起始日")

    def date(x):
        return (start + dt.timedelta(days=(span * x + 50) // 100)).isoformat()

    return [
        dict(id=key, start=date(a), due=date(b), owner="", status="待开始", criterion=detail, note="")
        for key, (_, a, b, detail) in STAGES.items()
    ]


def save(db, project, body):
    current = latest(db, project)
    if type(body.get("version")) is not int or current["version"] != body["version"]:
        raise ValueError("计划已被其他人更新，请刷新并重新核对")
    actor = required(body.get("actor"), 40, "请填写计划编制人")
    reason = required(body.get("reason"), 240, "请填写立项或变更说明")
    rows = body.get("items")
    if not isinstance(rows, list) or len(rows) != len(STAGES):
        raise ValueError("请按工作台阶段维护计划")
    result = []
    for (k, (name, *_)), raw in zip(STAGES.items(), rows, strict=True):
        if not isinstance(raw, dict) or raw.get("id") != k:
            raise ValueError("请核实阶段顺序")
        status = checked(raw.get("status"), 10)
        if status not in STATUS:
            raise ValueError("请选择阶段状态")
        note = checked(raw.get("note", ""), 400)
        if status in FINAL | {"受阻"} and not note:
            raise ValueError(name + "需填写完成依据、阻塞原因或不适用理由")
        begin, finish = raw.get("start", ""), raw.get("due", "")
        if status == "不适用" and not begin and not finish:
            begin = finish = ""
        else:
            begin = _date(begin)
            finish = _date(finish)
            if finish < begin:
                raise ValueError(name + "的结束日期早于开始日期")
        owner = checked(raw.get("owner", ""), 40)
        if status in ("受阻", "已完成") and not owner:
            raise ValueError(name + "需注明责任人")
        criterion = required(raw.get("criterion"), 180, "请填写" + name + "的交付目标")
        result.append(
            dict(id=k, start=begin, due=finish, owner=owner, status=status, criterion=criterion, note=note)
        )
    if result == current["items"]:
        raise ValueError("阶段计划没有改动")
    db.execute(
        "INSERT INTO project_plans VALUES(?,?,?,?,?,?)",
        (project, current["version"] + 1, int(time.time()), actor, reason, dump(result)),
    )
    return latest(db, project)


def assess(plan, today=None):
    today = today or requirements.today()
    rows = []
    for item in plan["items"]:
        remain = (
            (dt.date.fromisoformat(item["due"]) - dt.date.fromisoformat(today)).days if item["due"] else None
        )
        open_ = item["status"] not in FINAL
        rows.append(
            item
            | dict(
                label=STAGES[item["id"]][0],
                remain=remain,
                open=open_,
                late=open_ and remain < 0,
                soon=open_ and 0 <= remain <= 3,
            )
        )
    return dict(
        items=rows,
        total=sum(r["status"] != "不适用" for r in rows),
        done=sum(r["status"] == "已完成" for r in rows),
        late=sum(r["late"] for r in rows),
        soon=sum(r["soon"] for r in rows),
        blocked=sum(r["status"] == "受阻" for r in rows),
        unassigned=sum(r["open"] and not r["owner"] for r in rows),
    )


def _xlsx(db, project, version):
    import io
    from . import handover, mapping_excel, project_board

    plan = latest(db, project, version)
    snapshot = assess(plan)
    current = project_board.activity(db, project, requirements.today())
    title = db.execute("SELECT name FROM projects WHERE id=?", (project,)).fetchone()[0]
    overview = [
        ["项目", title],
        ["版本", "V" + str(version)],
        ["编制人", plan["actor"]],
        ["归档日期", handover._when(plan["created"])],
        ["变更原因", plan["reason"]],
        ["用途", "内部跟踪 · 阶段状态由项目组维护。实际活动为导出时汇总，不代替验收。"],
    ]
    rows = [
        [
            r["label"],
            r["owner"],
            r["start"],
            r["due"],
            r["status"],
            r["criterion"],
            r["note"],
            "已逾期" if r["late"] else "即将到期" if r["soon"] else "",
        ]
        for r in snapshot["items"]
    ]
    history = [
        [r["version"], handover._when(r["created"]), r["actor"], r["reason"]]
        for r in db.execute(
            "SELECT * FROM project_plans WHERE project=? AND version<=? ORDER BY version DESC LIMIT 1000",
            (project, version),
        )
    ]
    facts = [[STAGES[k][0], v["text"], v["label"]] for k, v in current.items()]
    tabs = [
        handover._sheet("计划说明", ["内容", "记录"], overview, [17, 90]),
        handover._sheet(
            "实施计划",
            ["阶段", "责任人", "起始日", "计划完成日", "阶段状态", "交付目标", "情况与依据", "今日提醒"],
            rows,
            [19, 18, 16, 16, 16, 51, 58, 18],
        ),
        handover._sheet("当前活动", ["工作项", "执行概况", "结果"], facts, [20, 65, 20]),
        handover._sheet("变更记录", ["版本", "计划归档", "编制人", "变更原因"], history, [13, 26, 20, 78]),
    ]
    data = mapping_excel.write_workbook(tabs)
    return handover.Download(
        io.BytesIO(data),
        len(data),
        f"RegPilot-Plan-V{version}.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def handle(service, body, person=None):
    from . import project_board

    op = checked(body.get("op"), 20)
    project = checked(body.get("project"), 50)
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE" if op == "save" else "BEGIN")
        operations._require_project(db, project)
        if op == "board":
            return project_board.board(db, project)
        if op == "portfolio":
            return project_board.portfolio(db, person)
        if op == "draft":
            return draft(body)
        if op == "history":
            return [
                dict(r)
                for r in db.execute(
                    "SELECT version,created,actor,reason FROM project_plans WHERE project=? ORDER BY version DESC",
                    (project,),
                )
            ]
        if op == "detail":
            return latest(db, project, body.get("version"))
        if op == "export":
            if type(body.get("version")) is not int:
                raise ValueError("请选择计划版本")
            return _xlsx(db, project, body["version"])
        if op == "save":
            save(db, project, body)
            return project_board.board(db, project)
        raise ValueError("未知实施计划操作")


def records(db, project):
    return [
        dict(r)
        for r in db.execute(
            "SELECT version,created,content FROM project_plans WHERE project=? ORDER BY version", (project,)
        )
    ]


def progress(history, end, blocks, sections, stats):
    at_end = [r for r in history if dt.datetime.fromtimestamp(r["created"], report.CST).date() <= end]
    if not at_end:
        return
    info = at_end[-1]
    plan = assess(dict(items=json.loads(info["content"])), min(requirements.today(), end.isoformat()))
    stats.update(
        planVersion=info["version"],
        milestonesDone=plan["done"],
        milestonesLate=plan["late"],
        milestonesBlocked=plan["blocked"],
    )
    blocks.append(
        (
            "p",
            f"计划 V{info['version']}，纳入 {plan['total']} 个阶段，已完成 {plan['done']} 个。受阻 {plan['blocked']} 个，逾期 {plan['late']} 个，未指定责任人 {plan['unassigned']} 个。阶段状态由项目人员登记。",
        )
    )
    report._table_block(
        blocks,
        sections,
        "实施计划与里程碑",
        ["阶段", "责任人", "计划完成", "状态", "目标与处置"],
        [
            [
                r["label"],
                r["owner"] or "—",
                r["due"] or "—",
                r["status"] + (" · 逾期" if r["late"] else ""),
                r["note"] or r["criterion"],
            ]
            for r in plan["items"]
        ],
        [1500, 1300, 1500, 1450, 3950],
    )
