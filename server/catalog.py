"""Project-scoped, rebuildable metadata index.

Only definitions are indexed. Source documents and mapping text remain on their
original task or workbook and are read through existing project-bound APIs.
The caller owns the transaction, including the task or workbook update.
"""

from __future__ import annotations

import hashlib
import json
import zlib
from collections import defaultdict
from uuid import uuid4

from . import notice_pages


SCHEMA = """
CREATE TABLE IF NOT EXISTS catalog_assets (
    id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id),
    kind TEXT NOT NULL, title TEXT NOT NULL, task TEXT NOT NULL,
    version INTEGER NOT NULL, created INTEGER NOT NULL, digest TEXT NOT NULL,
    UNIQUE(project,kind,digest), UNIQUE(project,kind,version)
);
CREATE TABLE IF NOT EXISTS catalog_fields (
    asset TEXT NOT NULL REFERENCES catalog_assets(id) ON DELETE CASCADE,
    table_name TEXT NOT NULL, field TEXT NOT NULL, name TEXT NOT NULL,
    type TEXT NOT NULL, nullable TEXT NOT NULL, source TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS catalog_fields_asset ON catalog_fields(asset);
CREATE TABLE IF NOT EXISTS catalog_indexed (
    project TEXT NOT NULL REFERENCES projects(id), origin TEXT NOT NULL,
    PRIMARY KEY(project,origin)
);
"""


def _digest(*texts):
    normalized = [text.lstrip("\ufeff").strip().replace("\r\n", "\n") for text in texts]
    return hashlib.sha256(json.dumps(normalized, ensure_ascii=False).encode()).hexdigest()


def _store(db, project, kind, title, task, created, digest, fields, version=None):
    if db.execute(
        "SELECT 1 FROM catalog_assets WHERE project=? AND kind=? AND digest=?", (project, kind, digest)
    ).fetchone():
        return
    if version is None:
        version = db.execute(
            "SELECT COALESCE(MAX(version),0)+1 FROM catalog_assets WHERE project=? AND kind=?",
            (project, kind),
        ).fetchone()[0]
    key = uuid4().hex
    db.execute(
        "INSERT INTO catalog_assets(id,project,kind,title,task,version,created,digest) VALUES(?,?,?,?,?,?,?,?)",
        (key, project, kind, title, task, version, created, digest),
    )
    db.executemany(
        "INSERT INTO catalog_fields(asset,table_name,field,name,type,nullable,source) VALUES(?,?,?,?,?,?,?)",
        ((key, *row) for row in dict.fromkeys(fields)),
    )


def _metadata_fields(dictionary, mapping):
    from .policy_enhanced import _dictionary, _mapping, _qualified

    fields = []
    try:
        entries = _dictionary(dictionary)
    except (ValueError, TypeError):
        return []
    for records in entries.values():
        for item in records:
            fields.append(
                (item["table"], item["field"], item["label"], item["type"], item["nullable"], "源字段")
            )
    try:
        mappings = _mapping(mapping)
    except (ValueError, TypeError, AttributeError, RecursionError):
        return fields
    for item in mappings:
        if not item["target"]:
            continue
        source = _qualified(item["table"], item["source"])
        # The simple mapping CSV describes the source type, never a target type.
        fields.append(
            (
                item["destination"],
                item["target"],
                item["label"],
                item["targetType"],
                {"Y": "否", "N": "是", "C": "条件必填", "是": "否", "否": "是"}.get(
                    item["required"].upper(), ""
                ),
                f"目标字段 ← {source}" if source else "目标字段",
            )
        )
    return fields


def _mark(db, project, origin):
    db.execute("INSERT OR IGNORE INTO catalog_indexed VALUES(?,?)", (project, origin))


def register(db, project, task_id, kind, payload):
    """Register task materials once, sharing a version across identical inputs."""
    if kind not in ("policy", "metadata") or not isinstance(payload, dict):
        return
    task = db.execute(
        "SELECT title,created FROM tasks WHERE id=? AND project=? AND kind=?", (task_id, project, kind)
    ).fetchone()
    if not task:
        return
    from .analysis_tools import _sample

    title, created = task

    def text(key):
        value = payload.get(key)
        return value if isinstance(value, str) and value.strip() else ""

    document, dictionary, mapping = map(text, ("document", "dictionary", "mapping"))
    sample_doc = document.strip() == _sample("policy.txt")
    sample_data = dictionary.strip() == _sample("dictionary.csv") and mapping.strip() == _sample(
        "mapping.csv"
    )
    if document and (kind == "policy" or not sample_doc):
        prefix = "演练样例 · " if sample_doc else ""
        _store(
            db, project, "policy", prefix + "监管发文 · " + title, task_id, created, _digest(document), []
        )
    if dictionary and (kind == "metadata" or not sample_data):
        fields = _metadata_fields(dictionary, mapping)
        if fields:
            prefix = "演练样例 · " if sample_data else ""
            _store(
                db,
                project,
                "metadata",
                prefix + "字典与映射 · " + title,
                task_id,
                created,
                _digest(dictionary, mapping),
                fields,
            )
    _mark(db, project, "task:" + task_id)


def _book_fields(book):
    # Only the four structured tabs are read. Free-form customer attachments,
    # interview notes, literal defaults and raw data sheets are never indexed.
    sheets = book.get("sheets", [])
    if not isinstance(sheets, list):
        return []
    tabs = {s["name"]: s for s in sheets if isinstance(s, dict) and isinstance(s.get("name"), str)}

    def records(name, required):
        sheet = tabs.get(name, {})
        rows = sheet.get("rows", [])
        header = sheet.get("headerRow", 1)
        if not isinstance(rows, list) or type(header) is not int or not 1 <= header <= len(rows):
            return
        keys = rows[header - 1]
        if (
            not isinstance(keys, list)
            or not all(isinstance(v, str) for v in keys)
            or not required <= set(keys)
        ):
            return
        for values in rows[header:]:
            if isinstance(values, list) and all(isinstance(v, str) for v in values):
                yield defaultdict(str, zip(keys, (v.strip() for v in values)))

    fields = []
    known_sources = set()
    for row in records("源字段目录", {"源表", "源字段"}):
        if row["源字段"]:
            known_sources.add((row["源系统"], row["源表"], row["源字段"]))
            source = "源字段" + (" · " + row["源系统"] if row["源系统"] else "")
            fields.append(
                (row["源表"], row["源字段"], row["中文名"], row["数据类型"], row["是否可空"], source)
            )

    tables = {
        r["表ID"]: r["目标表"] or r["表中文名"]
        for r in records("目标表目录", {"表ID", "目标表"})
        if r["表ID"]
    }
    links = defaultdict(dict)
    for row in records("字段映射", {"字段ID", "源表", "源字段"}):
        if row["字段ID"] and row["源字段"]:
            name = ".".join(item for item in [row["源系统"], row["源表"], row["源字段"]] if item)
            links[row["字段ID"]][name] = None
            source_key = (row["源系统"], row["源表"], row["源字段"])
            if source_key not in known_sources:
                known_sources.add(source_key)
                source = "源字段" + (" · " + row["源系统"] if row["源系统"] else "")
                fields.append((row["源表"], row["源字段"], "", "", "", source))
        if row["字段ID"] and row["关联字段"]:
            name = ".".join(item for item in [row["关联表"], row["关联字段"]] if item)
            links[row["字段ID"]]["关联 " + name] = None
    # A repeated field ID must not multiply a very long origin chain per row.
    traces = {key: " / ".join(values) for key, values in links.items()}
    nullable = {"Y": "否", "N": "是", "C": "条件必填", "是": "否", "否": "是"}
    for row in records("目标字段", {"表ID", "字段ID", "目标字段"}):
        if row["目标字段"]:
            table = tables.get(row["表ID"], row["表ID"])
            origins = traces.get(row["字段ID"], "")
            if len(origins) > 1024:
                origins = origins[:1024] + "…（详见工作簿）"
            source = "目标字段" + (" ← " + origins if origins else "")
            fields.append(
                (
                    table,
                    row["目标字段"],
                    row["中文名"],
                    row["数据类型"],
                    nullable.get(row["必填"].upper(), ""),
                    source,
                )
            )
    return fields


def index_book(db, project, version, book):
    """Link an immutable workbook version. An unfamiliar layout is still reusable."""
    if type(version) is not int or not isinstance(book, dict):
        return
    stored = db.execute(
        "SELECT name,created FROM mapping_books WHERE project=? AND version=?", (project, version)
    ).fetchone()
    if not stored:
        return
    name, created = stored
    _store(db, project, "mapping", name, "", created, str(version), _book_fields(book), version)
    _mark(db, project, f"book:{version}")


def backfill(db):
    """Re-index legacy records just once. Safe on subsequent workbench starts."""
    tasks = db.execute(
        """SELECT project,id,kind,payload FROM tasks t
           WHERE kind IN ('policy','metadata') AND status IN ('waiting','done')
             AND NOT EXISTS (SELECT 1 FROM catalog_indexed i WHERE i.project=t.project AND i.origin='task:'||t.id)
           ORDER BY created,rowid"""
    )
    for project, key, kind, raw in tasks:
        try:
            register(db, project, key, kind, json.loads(raw))
        except (ValueError, TypeError, RecursionError):
            continue
    books = db.execute(
        """SELECT project,version,data FROM mapping_books b
           WHERE NOT EXISTS (SELECT 1 FROM catalog_indexed i WHERE i.project=b.project AND i.origin='book:'||b.version)
           ORDER BY project,version"""
    )
    for project, version, raw in books:
        try:
            index_book(db, project, version, json.loads(zlib.decompress(raw)))
        except (ValueError, TypeError, RecursionError, zlib.error):
            continue


def handle(service, project):
    with service.db() as db:
        if not db.execute("SELECT 1 FROM projects WHERE id=?", (project,)).fetchone():
            raise ValueError("项目不存在")
        assets = [
            dict(row)
            for row in db.execute(
                """SELECT id,title,kind,task,version,created FROM catalog_assets
               WHERE project=? ORDER BY created DESC,rowid DESC""",
                (project,),
            )
        ]
        fields = [
            dict(row)
            for row in db.execute(
                """SELECT f.asset,f.table_name AS "table",f.field,f.name,f.type,f.nullable,f.source
               FROM catalog_fields f JOIN catalog_assets a ON a.id=f.asset
               WHERE a.project=? ORDER BY a.created DESC,a.rowid DESC,f.rowid""",
                (project,),
            )
        ]
        notices = notice_pages.files(db, project)
    return dict(assets=assets, fields=fields, notices=notices)
