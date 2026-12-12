"""Share approved generic guides while keeping the diagnosis, reviewer and ticket links private."""

from __future__ import annotations
import json
import time

from . import diagnosis, diagnosis_patterns as patterns, handover, issue_export, knowledge
from .workbench import checked


def ready(row):
    if row["stale"] or row["stage"] != "已复核":
        raise ValueError("仅当前已复核的归因可用于共享。请核对来源问题并重新提交复核")


def propose(db, row, body):
    ready(row)
    data = json.loads(row["content"])
    kind = checked(body.get("kind"), 20)
    if kind not in ("产品需求", "解决方案"):
        raise ValueError("请选择解决方案或产品需求")
    guide = patterns.info(data["theme"])
    facts = json.loads(row["facts"])
    # Use only controlled vocabulary. No free-text analysis, ticket IDs from other projects or customer data.
    topic = guide["theme"]
    action = "提供可配置的检查和例外明细。" if kind == "产品需求" else ""
    return dict(
        kind=kind,
        title=topic + ("检查与定位" if kind == "产品需求" else "排查与复测"),
        area=data["layer"],
        context=f"监管报送实施中出现「{topic}」异常，需要追溯到首次产生差异的环节。",
        solution=action + guide["check"] + "\n" + guide["action"],
        acceptance=guide["test"],
        ticket=facts[0]["id"],
        diagnosisId=row["record"],
        diagnosisVersion=row["version"],
        diagnosisCount=len(facts),
        status="待评估" if kind == "产品需求" else "已发布",
    )


def validate(db, project, body, sources, data, old):
    key = checked(body.get("diagnosisId", ""), 50)
    if not key:
        return
    if old or type(body.get("diagnosisVersion")) is not int or data["kind"] not in ("产品需求", "解决方案"):
        raise ValueError("复盘来源仅支持提报新的解决方案或产品需求")
    row = diagnosis._get(db, project, key, body["diagnosisVersion"])
    ready(row)
    facts = json.loads(row["facts"])
    if sources["ticket"] != facts[0]["id"] or sources["task"]:
        raise ValueError("请核对复盘关联的问题范围")
    if data["kind"] == "产品需求":
        check_signals(db, row, "")
    if db.execute(
        """SELECT 1 FROM diagnosis_publications p JOIN knowledge k ON k.id=p.item
                   WHERE p.record=? AND p.version=? AND json_extract(k.content,'$.kind')=?""",
        (key, row["version"], data["kind"]),
    ).fetchone():
        raise ValueError("本版本已经发布过此类条目")
    sources.update(diagnosisId=key, diagnosisVersion=row["version"], diagnosisCount=len(facts))


def check_signals(db, row, allowed):
    if db.execute(
        """SELECT 1 FROM diagnosis_cases a JOIN product_signals s ON a.ticket=s.ticket
                    WHERE s.project=? AND a.record=? AND a.version=? AND s.item!=?""",
        (row["project"], row["record"], row["version"], allowed),
    ).fetchone():
        raise ValueError("有问题已关联其他需求，请核实归因范围或并入同一已有需求")


def attach(db, project, sources, item, is_product):
    key = sources.get("diagnosisId")
    if not key:
        return
    version = sources["diagnosisVersion"]
    edition = db.execute("SELECT version FROM knowledge WHERE id=?", (item,)).fetchone()[0]
    now = int(time.time())
    db.execute("INSERT INTO diagnosis_publications VALUES(?,?,?,?,?)", (key, version, item, edition, now))
    if is_product:
        db.execute(
            """INSERT OR IGNORE INTO product_signals(item,project,ticket,created)
                      SELECT ?,?,ticket,? FROM diagnosis_cases WHERE record=? AND version=?""",
            (item, project, now, key, version),
        )


def link(db, row, body):
    ready(row)
    if body.get("confirmed") is not True:
        raise ValueError("请确认全部问题均与目标需求有关")
    target = knowledge.original(db, dict(id=body.get("item"), version=body.get("edition")))
    if not target or json.loads(target["content"])["kind"] != "产品需求":
        raise ValueError("请选择要关联的产品需求")
    check_signals(db, row, target["id"])
    if db.execute(
        "SELECT 1 FROM diagnosis_publications WHERE record=? AND version=? AND item=?",
        (row["record"], row["version"], target["id"]),
    ).fetchone():
        raise ValueError("已关联此需求")
    attach(
        db,
        row["project"],
        dict(diagnosisId=row["record"], diagnosisVersion=row["version"]),
        target["id"],
        True,
    )
    return dict(id=row["record"], count=len(json.loads(row["facts"])))


def export(db, item, body):
    if body.get("confirmed") is not True:
        raise ValueError("请确认内部底稿导出范围")
    d = item["data"]
    header = [
        ("复盘标题", d["title"]),
        ("归因版本", item["version"]),
        ("当前状态", "来源已变化" if item["stale"] else item["stage"]),
        ("排查信号", d["theme"]),
        ("根因环节", d["layer"]),
        ("责任人", d["owner"]),
        ("计划整改日", d["due"]),
        ("影响范围", d["impact"]),
        ("根因与依据", d["reason"]),
        ("纠正措施", d["solution"]),
        ("验证记录", d["proof"]),
        ("防复发检查", d["prevention"]),
        ("使用范围", "仅限当前项目内部，不代替问题关单、复测签收或上线确认"),
    ]
    rows = [
        (
            x["id"],
            x["version"],
            x["external"],
            x["title"],
            x["category"],
            x["status"],
            x["owner"],
            x["reopenCount"],
            x["task"],
            x["retest"],
            x["evidence"],
            x["reportedCause"],
            x["note"],
        )
        for x in item["items"]
    ]
    snapshots = []
    versions = []
    for r in item["history"]:
        versions.append(
            [
                r["version"],
                handover._when(r["created"]),
                r["stage"],
                r["actor"],
                r["comment"],
                *(
                    r["data"][k]
                    for k in ("title", "theme", "layer", "reason", "solution", "proof", "prevention")
                ),
            ]
        )
        snapshots.extend(
            [r["version"], f["id"], f["version"], f["title"], f["status"], f["priority"], f["owner"]]
            for f in r["facts"]
        )
    return issue_export._book(
        [
            handover._sheet("归因复盘", ["项目内部", "内容"], header, [20, 100]),
            handover._sheet(
                "当前问题证据",
                [
                    "内部编号",
                    "当前版本",
                    "外部编号",
                    "标题",
                    "分类",
                    "状态",
                    "责任人",
                    "重开次数",
                    "原任务",
                    "复测任务",
                    "原始证据",
                    "外部根因",
                    "最新说明",
                ],
                rows,
                [37, 10, 18, 38, 17, 16, 15, 13, 35, 35, 60, 42, 56],
            ),
            handover._sheet(
                "决策历史",
                [
                    "版本",
                    "时间",
                    "阶段",
                    "经办人",
                    "意见",
                    "标题",
                    "信号",
                    "根因环节",
                    "根因",
                    "措施",
                    "验证依据",
                    "防复发",
                ],
                versions,
                [10, 22, 13, 16, 34, 35, 18, 18, 44, 44, 44, 44],
            ),
            handover._sheet(
                "锁定问题版本",
                ["归因版本", "内部编号", "问题版本", "标题", "状态", "优先级", "责任人"],
                snapshots,
                [12, 37, 13, 43, 15, 14, 17],
            ),
            handover._sheet(
                "共享与研发",
                ["归因版本", "共享编号", "关联时版本", "类型", "当前标题", "当前状态"],
                [
                    [s[k] for k in ("version", "item", "edition", "kind", "title", "status")]
                    for s in item["shared"]
                ],
                [14, 36, 18, 16, 44, 16],
            ),
        ],
        "RegPilot-diagnosis-" + item["id"][:8] + ".xlsx",
    )


def report_rows(service, project):
    # Record only the controlled classification, state and first subsequent source change.
    with service.db() as db:
        return [
            dict(r)
            for r in db.execute(
                """SELECT v.record,v.version,v.created,v.stage,
           json_extract(v.content,'$.theme') theme,json_extract(v.content,'$.layer') layer,
           count(*) total,min(CASE WHEN c.version>a.revision THEN coalesce(
               json_extract(c.content,'$.history['||a.revision||'].time'),c.updated) END) changed
           FROM investigations i JOIN diagnosis_versions v ON i.id=v.record
           JOIN diagnosis_cases a ON a.record=v.record AND a.version=v.version
           JOIN cases c ON c.id=a.ticket AND c.project=i.project WHERE i.project=?
           GROUP BY v.record,v.version ORDER BY v.record,v.version""",
                (project,),
            )
        ]
