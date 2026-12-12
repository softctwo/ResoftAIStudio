"""Record a customer response as witnessed, not as a signature made by RegPilot."""

import datetime as dt
import re
import time
from uuid import uuid4

from . import operations, requirements
from .report import CST
from .workbench import checked
from .reconciliation import required

SCHEMA = """
CREATE TABLE IF NOT EXISTS dossier_receipts (
 record TEXT PRIMARY KEY REFERENCES dossier_records(id),project TEXT NOT NULL REFERENCES projects(id),
 recorded INTEGER NOT NULL,actor TEXT NOT NULL,decision TEXT NOT NULL,received TEXT NOT NULL,
 unit TEXT NOT NULL,reference TEXT NOT NULL,note TEXT NOT NULL,file_sha TEXT NOT NULL,
 ticket TEXT REFERENCES cases(id), UNIQUE(project,reference)
);
"""


def find(db, row):
    v = db.execute(
        """SELECT recorded,actor,decision,received,unit,reference,note,file_sha,ticket
                   FROM dossier_receipts WHERE project=? AND record=?""",
        (row["project"], row["id"]),
    ).fetchone()
    return dict(v) if v else None


def record(db, row, person, actor, body):
    project = row["project"]
    if row["scope"] != "client":
        raise ValueError("只有客户摘要可以登记客户回执")
    export = db.execute(
        "SELECT min(created) FROM dossier_events WHERE record=? AND state='导出摘要'", (row["id"],)
    ).fetchone()[0]
    if not export:
        raise ValueError("尚未生成该版客户摘要")
    if find(db, row):
        raise ValueError("该交接单已登记回执，不能覆盖")
    if body.get("confirmed") is not True:
        raise ValueError("请核实回执、摘要编号及原件留存位置")
    decision = checked(body.get("decision"), 15)
    if decision not in ("已签收", "附条件签收", "退回整改"):
        raise ValueError("请选择客户回执结论")
    reference = required(body.get("reference"), 90, "请登记原件编号或档案索引")
    unit = required(body.get("unit"), 60, "请登记接收部门")
    received = requirements.due(body.get("received"))
    if (
        not received
        or not dt.datetime.fromtimestamp(export, CST).date().isoformat()
        <= received
        <= dt.datetime.now(CST).date().isoformat()
    ):
        raise ValueError("回执日期必须在首次导出日期至今天之间")
    note = required(body.get("note"), 800, "请记录交接意见")
    sha = checked(body.get("file_sha", ""), 64).lower()
    if sha and not re.fullmatch("[a-f0-9]{64}", sha):
        raise ValueError("回执 SHA-256 指纹无效")
    if db.execute(
        """SELECT 1 FROM dossier_receipts WHERE project=? AND
                     (lower(reference)=lower(?) OR (file_sha!='' AND file_sha=?))""",
        (project, reference, sha),
    ).fetchone():
        raise ValueError("本项目已登记同一回执编号或指纹")
    now = int(time.time())
    ticket = None
    if decision != "已签收":
        if person:
            person.require(project, "issue")
        owner = required(body.get("owner"), 40, "请指定整改责任人")
        deadline = requirements.due(body.get("due"))
        if not deadline or deadline < received:
            raise ValueError("整改日期不能早于回执日期")
        category = checked(body.get("category"), 20)
        if category not in ("产品问题", "数据问题", "口径问题", "实施问题"):
            raise ValueError("请选择整改问题类别")
        ticket = uuid4().hex
        detail = dict(
            task="",
            retest="",
            history=[],
            actor=actor,
            status="待处理",
            due=deadline,
            owner=owner,
            title=f"交接单 #{row['number']} · {decision} · " + row["title"],
            category=category,
            priority="高" if decision == "退回整改" else "中",
            note=note,
            evidence=f"客户回执 {reference} · {received} · {unit} · {decision}\n" + note,
        )
        operations.write_ticket(db, ticket, detail, now, create=True, project=project)
    db.execute(
        "INSERT INTO dossier_receipts VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (row["id"], project, now, actor, decision, received, unit, reference, note, sha, ticket),
    )
    return dict(id=row["id"], decision=decision, ticket=ticket)
