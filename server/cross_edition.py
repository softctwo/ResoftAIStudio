"""跨表计划绑定项目已登记的制度版本。作者：张彦龙。"""

from __future__ import annotations

import json
import time

from .reconciliation import required
from .workbench import checked

# 合成演练专用快照，不对应任何真实制度名称、文号或版本号。
EXERCISE = dict(
    catalog="synthetic-exercise",
    version="合成演练",
    versionDate="",
    source="合成演练示例",
    title="合成演练示例",
    status="sample",
)
SCHEMA = """
CREATE TABLE IF NOT EXISTS cross_edition_reviews(
 run TEXT PRIMARY KEY REFERENCES quality_runs(id),
 catalog TEXT NOT NULL, version TEXT NOT NULL, version_date TEXT NOT NULL, source TEXT NOT NULL,
 title TEXT NOT NULL, actor TEXT NOT NULL, note TEXT NOT NULL, created INTEGER NOT NULL
);
"""


def snapshot(row):
    return dict(
        catalog=row["catalog"],
        version=row["version"],
        versionDate=row["version_date"],
        source=row["source"],
        title=row["title"],
        status=row["status"],
    )


def catalogs(db, project):
    return [
        snapshot(row)
        for row in db.execute(
            "SELECT * FROM regime_adoptions WHERE project=? ORDER BY catalog",
            (project,),
        )
    ]


def lookup(db, project, catalog):
    return db.execute(
        "SELECT * FROM regime_adoptions WHERE project=? AND catalog=?",
        (project, catalog),
    ).fetchone()


def _catalog_id(raw):
    if isinstance(raw, str):
        return checked(raw, 40)
    if isinstance(raw, dict) and raw.get("catalog"):
        return checked(raw.get("catalog"), 40)
    return ""


def _same(edition, row):
    return (
        edition.get("version") == row["version"]
        and edition.get("versionDate") == row["version_date"]
        and edition.get("source") == row["source"]
        and edition.get("title") == row["title"]
        and edition.get("status") == row["status"]
    )


def _stale_message(edition, current):
    old = edition.get("version") or "未登记"
    new = (current or {}).get("version") or "已移除"
    return f"制度已由 {old} 升至 {new}，旧计划待复核，不能写入正式交付"


def bind(db, project, body, cfg):
    from . import quality

    catalog = _catalog_id(body.get("edition"))
    parent = checked(body.get("parent", ""), 40)
    if cfg.get("demo") and (not catalog or catalog == EXERCISE["catalog"]):
        cfg["edition"] = dict(EXERCISE)
        return cfg["edition"]
    if not catalog and parent:
        prior = json.loads(quality._get(db, project, parent)["config"]).get("edition") or {}
        catalog = prior.get("catalog") or ""
        if catalog == EXERCISE["catalog"]:
            cfg["edition"] = dict(EXERCISE)
            return cfg["edition"]
    registered = catalogs(db, project)
    if not catalog:
        if registered and not cfg.get("demo"):
            raise ValueError("请绑定本项目已登记的制度版本")
        cfg.pop("edition", None)
        return None
    row = lookup(db, project, catalog)
    if not row:
        raise ValueError("请选择本项目已登记的制度版本")
    cfg["edition"] = snapshot(row)
    return cfg["edition"]


def status(db, project, run_id, cfg):
    edition = cfg.get("edition")
    if not edition:
        return dict(
            state="未绑定",
            message="计划未绑定制度版本，不能写入正式交付",
            edition=None,
            current=None,
        )
    if edition.get("catalog") == EXERCISE["catalog"]:
        return dict(state="已绑定", message="", edition=edition, current=edition)
    row = lookup(db, project, edition.get("catalog") or "")
    current = snapshot(row) if row else None
    if not row:
        return dict(
            state="待复核",
            message="绑定的制度版本已不在本项目，计划待复核，不能写入正式交付",
            edition=edition,
            current=None,
        )
    if _same(edition, row):
        if edition.get("status") == "sample":
            return dict(
                state="示例",
                message="计划绑定的是示例口径，不能写入正式交付",
                edition=edition,
                current=current,
            )
        return dict(state="已绑定", message="", edition=edition, current=current)
    ack = db.execute("SELECT * FROM cross_edition_reviews WHERE run=?", (run_id,)).fetchone()
    if (
        ack
        and ack["catalog"] == row["catalog"]
        and ack["version"] == row["version"]
        and ack["version_date"] == row["version_date"]
        and ack["source"] == row["source"]
        and ack["title"] == row["title"]
    ):
        if row["status"] == "sample":
            return dict(
                state="示例",
                message="计划绑定的是示例口径，不能写入正式交付",
                edition=edition,
                current=current,
            )
        return dict(state="已复核", message="", edition=edition, current=current)
    return dict(
        state="待复核",
        message=_stale_message(edition, current),
        edition=edition,
        current=current,
    )


def confirm(service, project, body, person=None):
    from . import operations, quality

    if body.get("confirmed") is not True:
        raise ValueError("请确认已按当前制度版本复核原计划")
    note = required(body.get("note"), 400, "请填写复核说明")
    actor = person.name if person else required(body.get("actor"), 40, "请填写复核人")
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        operations._require_project(db, project)
        run = quality._get(db, project, body.get("id"))
        cfg = json.loads(run["config"])
        if cfg["plan"]["kind"] != "cross":
            raise ValueError("请从跨表勾稽复核制度版本")
        if run["state"] != "ready":
            raise ValueError("请在检查完成后复核制度版本")
        info = status(db, project, run["id"], cfg)
        if info["state"] != "待复核":
            raise ValueError("当前计划无需复核制度版本")
        current = info["current"]
        if not current:
            raise ValueError("请先重新登记制度版本后再复核")
        expected = body.get("edition")
        if not isinstance(expected, dict):
            raise ValueError("请提交本次核对的制度版本")
        if (
            checked(expected.get("catalog"), 40) != current["catalog"]
            or checked(expected.get("version"), 40) != current["version"]
            or checked(expected.get("versionDate"), 20) != current["versionDate"]
            or checked(expected.get("source"), 200) != current["source"]
            or checked(expected.get("title"), 120) != current["title"]
            or checked(expected.get("status"), 20) != current["status"]
        ):
            raise ValueError("制度版本已变化，请重新核对后再复核")
        db.execute(
            """INSERT INTO cross_edition_reviews(run,catalog,version,version_date,source,title,actor,note,created)
               VALUES(?,?,?,?,?,?,?,?,?)
               ON CONFLICT(run) DO UPDATE SET
                 catalog=excluded.catalog, version=excluded.version, version_date=excluded.version_date,
                 source=excluded.source, title=excluded.title, actor=excluded.actor, note=excluded.note,
                 created=excluded.created""",
            (
                run["id"],
                current["catalog"],
                current["version"],
                current["versionDate"],
                current["source"],
                current["title"],
                actor,
                note,
                int(time.time()),
            ),
        )
        return quality._view(db, quality._get(db, project, run["id"]), True)
