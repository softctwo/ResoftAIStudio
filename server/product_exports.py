"""Separate interfaces for the shared product roadmap and private validation evidence."""

import base64
import datetime as dt
import json

from . import mapping_excel, product_round
from .report import CST


def date(stamp):
    return dt.datetime.fromtimestamp(stamp, CST).strftime("%Y-%m-%d %H:%M:%S") if stamp else ""


def excel(*tables):
    sheets = []
    for name, rows in tables:
        if len(rows) > 25000:
            raise ValueError("验收清单超过单表 25000 行上限，请拆分")
        sheets.append(dict(name=name, rows=[[str(s) for s in r] for r in rows], freeze="C2", headerRow=1))
    return dict(encoded=base64.b64encode(mapping_excel.write_workbook(sheets)).decode())


def number(key):
    return "REQ-" + key[:8].upper()


def company(db, items, columns):
    rows = [list(columns) + ["需求编号"]]
    rounds = [
        [
            "需求编号",
            "标题",
            "轮次",
            "目标版本",
            "验收方式",
            "发起时间",
            "结束时间",
            "状态",
            "纳入项目",
            "通过",
            "未通过",
            "待重验",
            "未反馈",
        ]
    ]
    checks = [
        [
            "需求编号",
            "标题",
            "轮次",
            "目标版本",
            "序号",
            "验收条件",
            "通过",
            "未通过",
            "待重验",
            "未执行或未反馈",
        ]
    ]
    for item in items:
        code = number(item["id"])
        rows.append(
            [
                item[k]
                for k in (
                    "title",
                    "area",
                    "priority",
                    "status",
                    "owner",
                    "release",
                    "due",
                    "projects",
                    "evidence",
                    "passed",
                    "failed",
                    "acceptance",
                )
            ]
            + [code]
        )
        for r in db.execute("SELECT * FROM product_rounds WHERE item=? ORDER BY cycle DESC", (item["id"],)):
            counts = json.loads(r["totals"]) if r["closed"] else item["round"]
            head = [code, item["title"], r["cycle"], r["release"]]
            rounds.append(
                head
                + [
                    product_round.MODES[r["mode"]],
                    date(r["created"]),
                    date(r["closed"]),
                    r["decision"] or "待验收",
                    counts["scope"],
                    counts["passed"],
                    counts["failed"],
                    counts["stale"],
                    counts["pending"],
                ]
            )
            for i, c in enumerate(counts["criteria"], 1):
                checks.append(head + [i, c["title"], c["passed"], c["failed"], c["stale"], c["untested"]])
    return excel(("产品迭代清单", rows), ("验收轮次", rounds), ("逐项覆盖", checks))


def private(db, project, old):
    """Source-project identities and fingerprints stay behind the internal-export permission."""
    key = old["id"]
    local = db.execute("SELECT 1 FROM product_signals WHERE item=? AND project=?", (key, project)).fetchone()
    if not local:
        raise ValueError("请选择本项目涉及的产品需求")
    title = json.loads(old["content"])["title"]
    entries = [
        [
            "需求编号",
            "标题",
            "轮次",
            "回访版次",
            "经办人",
            "回访时间",
            "结果",
            "本轮决定",
            "目标版本",
            "实测版本",
            "环境",
            "项目回访说明",
            "任务类型",
            "引用编号",
        ]
    ]
    checks = [
        [
            "需求编号",
            "标题",
            "轮次",
            "回访版次",
            "序号",
            "验收条件",
            "结论",
            "类型",
            "名称",
            "轮次或版本",
            "摘要",
            "成果编号",
            "依据 SHA-256",
            "成果时间",
        ]
    ]
    for r in db.execute(
        """SELECT f.*, t.record,b.decision,b.release FROM product_feedback f
     LEFT JOIN product_trials t USING(item,cycle,project,version)
     LEFT JOIN product_rounds b ON b.item=f.item AND b.cycle=f.cycle
     WHERE f.item=? AND f.project=? ORDER BY f.cycle DESC,f.version DESC""",
        (key, project),
    ):
        snap = json.loads(r["record"]) if r["record"] else {}
        head = [number(key), title, r["cycle"], r["version"]]
        entries.append(
            head
            + [
                r["actor"],
                date(r["created"]),
                r["state"],
                r["decision"] or ("待验收" if r["release"] else "历史记录"),
                r["release"] or "",
                snap.get("build", ""),
                snap.get("environment", ""),
                r["note"],
                r["kind"],
                r["ref"],
            ]
        )
        for i, c in enumerate(snap.get("results", []), 1):
            checks.append(
                head
                + [i, c["criterion"], c["state"]]
                + [c.get(label, "") for label in ("label", "title", "revision", "summary", "id", "digest")]
                + [date(c.get("updated"))]
            )
    if len(entries) == 1:
        raise ValueError("本项目尚未提交回访")
    return excel(("本项目回访历史", entries), ("实测依据快照", checks))
