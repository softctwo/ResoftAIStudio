"""Independent partitions for output business keys and physical source-row coverage."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing

from . import extracts, materials
from .etl_runtime import dump

SCHEMA = """
CREATE TABLE pieces(
 pos INTEGER PRIMARY KEY, part INTEGER NOT NULL, seq INTEGER NOT NULL,
 src INTEGER NOT NULL, line INTEGER NOT NULL, biz TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE gaps(src INTEGER, line INTEGER, sample TEXT NOT NULL, PRIMARY KEY(src,line)) WITHOUT ROWID;
CREATE TABLE covered(src INTEGER, line INTEGER, hits INTEGER, PRIMARY KEY(src,line)) WITHOUT ROWID;
CREATE TABLE collisions(biz TEXT PRIMARY KEY, hits INTEGER, conflict INTEGER) WITHOUT ROWID;
"""


def collect(service, project, db, cfg, progress):
    total = 0
    for i, part in enumerate(cfg["parts"]):
        with service.db() as main:
            run = extracts._get(main, project, part["id"])
        if run["state"] != "ready" or run["sha"] != part["sha"]:
            raise ValueError("场景联调结果已变化，请重新核对")
        count = 0
        step = "读取 " + part["scene"]
        progress(step, total)
        with extracts.evidence(service, project, run) as proof:
            cursor = proof.execute("SELECT n,line,business_key,payload FROM records ORDER BY n")
            while rows := cursor.fetchmany(512):
                db.executemany(
                    "INSERT INTO pieces(part,src,seq,line,biz,payload) VALUES(?,?,?,?,?,?)",
                    ((i, part["source"], *r) for r in rows),
                )
                count += len(rows)
                progress(step, total + count)
        if count != part["rows"]:
            raise ValueError("场景行数与联调登记不符")
        total += count
    return total


def cover(service, project, db, src, source, progress):
    with service.db() as main:
        doc = materials.get(main, project, source["spec"]["id"])
    if doc["sha"] != source["sha"]:
        raise ValueError("主表原件登记不符")
    count = covered = reused = hits = 0
    step = "复核主表 " + str(src + 1)
    progress(step, 0)
    with materials.table(service, project, doc, source["spec"]) as (headers, records):
        indices = {h.casefold(): i for i, h in enumerate(headers)}
        columns = [indices[h.casefold()] for h in source["columns"]]
        by_line = iter(db.execute("SELECT line,hits FROM covered WHERE src=? ORDER BY line", (src,)))
        item = next(by_line, None)
        for count, (line, values) in enumerate(records, 1):
            if count % 2048 == 0:
                progress(step, count)
            if item and item[0] == line:
                covered += 1
                hits += item[1]
                reused += int(item[1] > 1)
                item = next(by_line, None)
            else:
                # Retain only explicitly bound columns. No unselected source columns enter the proof.
                db.execute("INSERT INTO gaps VALUES(?,?,?)", (src, line, dump([values[k] for k in columns])))
    if count != source["rows"] or item is not None:
        raise ValueError("主表实际行号与场景证据不符，请核对来源文件及表头")
    return dict(rows=count, covered=covered, reused=reused, selected=hits, missing=count - covered)


def build(service, project, cfg, path, progress):
    with closing(sqlite3.connect(path)) as db:
        db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA temp_store=FILE;" + SCHEMA)
        n = collect(service, project, db, cfg, progress)
        step = "检查跨场景业务主键"

        def poll():
            progress(step, n)
            return 0

        progress(step, n)
        db.set_progress_handler(poll, 250000)
        db.execute("CREATE INDEX pieces_by_key ON pieces(biz)")
        db.execute("""INSERT INTO collisions SELECT biz,count(*),min(payload)<>max(payload) FROM pieces
             GROUP BY biz HAVING count(*)>1""")
        duplicate, conflict, affected = db.execute(
            "SELECT count(*),coalesce(sum(conflict),0),coalesce(sum(hits),0) FROM collisions"
        ).fetchone()
        step = "汇总主表行号"
        db.execute("CREATE UNIQUE INDEX pieces_by_line ON pieces(src,line,part)")
        db.execute("INSERT INTO covered SELECT src,line,count(*) FROM pieces GROUP BY src,line")
        # Dense indexes keep deep evidence pages independent of the ratio of exceptions.
        db.execute("CREATE TABLE findings(num INTEGER PRIMARY KEY,kind TEXT,pos INTEGER)")
        db.execute("""INSERT INTO findings(kind,pos) SELECT CASE WHEN c.conflict THEN 'conflict' ELSE 'same' END,p.pos
                    FROM collisions c JOIN pieces p ON p.biz=c.biz ORDER BY c.biz,p.pos""")
        db.execute("""INSERT INTO findings(kind,pos) SELECT 'reuse',p.pos FROM covered c JOIN pieces p
                  ON p.src=c.src AND p.line=c.line WHERE c.hits>1 ORDER BY c.src,c.line,p.pos""")
        db.execute("CREATE INDEX by_kind ON findings(kind)")
        db.set_progress_handler(None, 0)
        sources = [cover(service, project, db, i, src, progress) for i, src in enumerate(cfg["sources"])]
        summary = {
            k: sum(s[k] for s in sources) for k in ("rows", "covered", "reused", "selected", "missing")
        }
        if summary["selected"] != n or n != cfg["rows"]:
            raise ValueError("合并前后行数不守恒，已停止核对")
        counts = dict(db.execute("SELECT kind,count(*) FROM findings GROUP BY kind"))
        db.commit()
        return dict(
            summary,
            sources=sources,
            duplicate=duplicate,
            conflict=conflict,
            affected=affected,
            counts=dict(counts, all=n, gap=summary["missing"]),
        )


def query(db, kind, limit="", args=()):
    if kind == "gap":
        return db.execute("SELECT src,line,sample FROM gaps ORDER BY src,line" + limit, args)
    cols = "p.pos,p.part,p.seq,p.src,p.line,p.biz,p.payload"
    if kind == "all":
        return db.execute("SELECT " + cols + " FROM pieces p ORDER BY p.pos" + limit, args)
    if kind not in ("same", "conflict", "reuse"):
        raise ValueError("请选择正确的行清单")
    return db.execute(
        "SELECT "
        + cols
        + " FROM findings f JOIN pieces p ON f.pos=p.pos WHERE kind=? ORDER BY f.num"
        + limit,
        (kind, *args),
    )


def overlap_keys(path, limit=5):
    found = []
    seen = set()
    with closing(sqlite3.connect(path)) as db:
        for (biz,) in db.execute(
            "SELECT p.biz FROM findings f JOIN pieces p ON f.pos=p.pos WHERE f.kind='reuse' ORDER BY f.num"
        ):
            if biz in seen:
                continue
            seen.add(biz)
            found.append(json.loads(biz))
            if len(found) >= limit:
                break
    return found


def page(service, project, row, body):
    kind = body.get("kind", "all")
    page = body.get("page", 1)
    if type(page) is not int or not 1 <= page <= 1000000:
        raise ValueError("页码无效")
    size = 25
    with extracts.evidence(service, project, row) as db:
        items = []
        conflicts = {}
        for r in query(db, kind, " LIMIT ? OFFSET ?", (size, (page - 1) * size)):
            if kind == "gap":
                items.append(dict(source=r[0], line=r[1], values=json.loads(r[2])))
            else:
                if kind == "conflict" and r[5] not in conflicts:
                    rows = iter(db.execute("SELECT payload FROM pieces WHERE biz=?", (r[5],)))
                    first = json.loads(next(rows)[0])
                    conflicts[r[5]] = sorted(
                        {i for (payload,) in rows for i, v in enumerate(json.loads(payload)) if first[i] != v}
                    )
                items.append(
                    dict(
                        pos=r[0],
                        part=r[1],
                        seq=r[2],
                        source=r[3],
                        line=r[4],
                        key=json.loads(r[5]),
                        values=json.loads(r[6]),
                        changed=conflicts.get(r[5], []),
                    )
                )
        return dict(
            page=page,
            kind=kind,
            items=items,
            size=size,
            total=json.loads(row["summary"])["counts"].get(kind, 0),
        )
