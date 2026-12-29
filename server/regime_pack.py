"""项目口径状态：公开样板与已确认正式口径。作者：张彦龙"""

from __future__ import annotations

import json
import time
from datetime import date

from .workbench import checked

SAMPLE = "示例/非正式口径"
OFFICIAL = "正式口径"
SCHEMA = """
CREATE TABLE IF NOT EXISTS regime_adoptions(
 project TEXT NOT NULL REFERENCES projects(id),
 catalog TEXT NOT NULL,
 status TEXT NOT NULL, source TEXT NOT NULL,
 version TEXT NOT NULL, version_date TEXT NOT NULL, title TEXT NOT NULL,
 payload TEXT NOT NULL, updated INTEGER NOT NULL,
 PRIMARY KEY (project, catalog)
);
"""


def _row(row):
    return dict(
        status=row["status"],
        label=SAMPLE if row["status"] == "sample" else OFFICIAL,
        catalog=row["catalog"],
        source=row["source"],
        version=row["version"],
        versionDate=row["version_date"],
        title=row["title"],
    )


def current(db, project):
    rows = [
        _row(row)
        for row in db.execute(
            "SELECT * FROM regime_adoptions WHERE project=? ORDER BY catalog",
            (project,),
        )
    ]
    if not rows:
        return dict(
            status="unused",
            label="",
            catalog="",
            source="",
            version="",
            versionDate="",
            title="",
            catalogs=[],
        )
    samples = [item for item in rows if item["status"] == "sample"]
    chosen = samples[0] if samples else rows[-1]
    return chosen | dict(
        status="sample" if samples else "official",
        label=SAMPLE if samples else OFFICIAL,
        catalogs=rows,
    )


def mark_sample(db, project, catalog_id, title, source, version):
    existing = db.execute(
        "SELECT status FROM regime_adoptions WHERE project=? AND catalog=?",
        (project, catalog_id),
    ).fetchone()
    if existing and existing["status"] == "official":
        return current(db, project)
    db.execute(
        """INSERT INTO regime_adoptions(project,catalog,status,source,version,version_date,title,payload,updated)
           VALUES(?,?,?,?,?,?,?,?,?)
           ON CONFLICT(project, catalog) DO UPDATE SET
             status=excluded.status, source=excluded.source,
             version=excluded.version, version_date=excluded.version_date, title=excluded.title,
             payload=excluded.payload, updated=excluded.updated""",
        (
            project,
            catalog_id,
            "sample",
            source,
            version,
            "",
            title,
            "{}",
            int(time.time()),
        ),
    )
    return current(db, project)


def import_official(db, project, body):
    pack = body.get("pack")
    if isinstance(pack, str):
        try:
            pack = json.loads(pack)
        except json.JSONDecodeError:
            raise ValueError("正式口径包不是有效 JSON") from None
    if not isinstance(pack, dict):
        raise ValueError("请提供正式口径包")
    source = pack.get("source")
    version_date = pack.get("versionDate") or pack.get("version_date")
    if not isinstance(source, str) or len(source.strip()) < 2:
        raise ValueError("正式口径包必须写明来源")
    if not isinstance(version_date, str) or len(version_date.strip()) < 8:
        raise ValueError("正式口径包必须写明版本日期")
    source = checked(source, 200)
    version_date = checked(version_date, 20)
    try:
        date.fromisoformat(version_date)
    except ValueError:
        raise ValueError("正式口径包的版本日期须为 YYYY-MM-DD") from None
    title = checked(pack.get("title") or pack.get("id") or "正式口径包", 120)
    version = checked(pack.get("version") or "", 40) or version_date
    catalog_id = checked(pack.get("catalog") or pack.get("id") or "official", 40)
    tables = pack.get("tables")
    if tables is not None and not isinstance(tables, list):
        raise ValueError("正式口径包的表清单格式无效")
    db.execute(
        """INSERT INTO regime_adoptions(project,catalog,status,source,version,version_date,title,payload,updated)
           VALUES(?,?,?,?,?,?,?,?,?)
           ON CONFLICT(project, catalog) DO UPDATE SET
             status=excluded.status, source=excluded.source,
             version=excluded.version, version_date=excluded.version_date, title=excluded.title,
             payload=excluded.payload, updated=excluded.updated""",
        (
            project,
            catalog_id,
            "official",
            source,
            version,
            version_date,
            title,
            json.dumps(pack, ensure_ascii=False),
            int(time.time()),
        ),
    )
    return current(db, project)


def require_replaced(db, project):
    state = current(db, project)
    if state["status"] == "sample":
        raise ValueError("当前项目仍使用示例/非正式口径，请先导入带来源和版本日期的正式口径包")
    return state


def label_for(catalog, adoption=None):
    if adoption and adoption.get("status") == "official":
        catalogs = adoption.get("catalogs") or []
        match = next((item for item in catalogs if item.get("catalog") == catalog), None)
        if match:
            return OFFICIAL if match.get("status") == "official" else SAMPLE
        if not catalogs:
            return OFFICIAL
    return SAMPLE
