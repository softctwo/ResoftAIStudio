"""Assemble only complete sibling ETL runs from one authorized group and one target."""

from __future__ import annotations

import csv
import json
import os
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from . import batches, book_reviews, etl_design, etl_regression, extracts, extract_groups
from . import extract_coverage, logbook, mapping_matrix, materials, scope_proof
from . import standard_spec as spec, standards, meta_lineage
from .etl_runtime import dump
from .reconciliation import required

SCHEMA = """
CREATE TABLE IF NOT EXISTS extract_merges(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id), token TEXT NOT NULL,
 created INTEGER, actor TEXT NOT NULL, config TEXT NOT NULL, state TEXT NOT NULL, step TEXT NOT NULL,
 processed INTEGER DEFAULT 0, completed INTEGER DEFAULT 0, sha TEXT DEFAULT '',
 summary TEXT DEFAULT '{}', output TEXT DEFAULT '', review TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS merge_project ON extract_merges(project,token);
UPDATE extract_merges SET state='failed', step='服务中断，请重新核对', completed=strftime('%s','now')
WHERE state IN ('queued','running','stopping');
"""


def get(db, project, key):
    row = db.execute(
        "SELECT * FROM extract_merges WHERE project=? AND id=?", (project, required(key, 40))
    ).fetchone()
    if not row:
        raise ValueError("本项目没有这份跨场景核对记录")
    return row


def view(db, row):
    result = {
        k: row[k]
        for k in ("id", "created", "actor", "state", "step", "processed", "completed", "sha", "token")
    }
    return result | dict(
        config=json.loads(row["config"]),
        summary=json.loads(row["summary"]),
        review=json.loads(row["review"]),
        output=materials.get(db, row["project"], row["output"]) if row["output"] else None,
    )


def merge_proof(service, project, cfg):
    book = etl_design.Workbook.load(service, project, cfg, hints=False)
    fields = book.fields[cfg["table"]]
    scenes = []
    for part in cfg["parts"]:
        sid = part["scene"]
        line, values = book.scenes[sid]
        summary, _ = mapping_matrix.branch(book, sid, line, values, fields)
        scenes.append(mapping_matrix.scene_scope(summary))
    return scope_proof.review(scenes, cfg["date"])


def refuse_overlap(proof, summary):
    if proof["exclusive"] and not summary.get("reused"):
        return
    samples = [scope_proof.describe(item) for item in proof["overlaps"][:3]]
    keys = [" + ".join(key) for key in summary.get("overlapKeys") or []]
    detail = "；".join(samples + (["重叠业务键：" + "、".join(keys)] if keys else []))
    raise ValueError("互斥未证明，禁止合并导出" + ("。" + detail if detail else ""))


def plan(service, db, project, body):
    group = required(body.get("group"), 40)
    target = required(body.get("target"), 200)
    status = extract_groups.status(db, project, group)
    rows = [
        extracts._get(db, project, r["id"])
        for r in status["items"]
        if r["target"].casefold() == target.casefold()
    ]
    if len(rows) < 2:
        raise ValueError("请在同一批量联调内选择至少两个写入同一目标表的场景")
    if any(r["state"] != "ready" for r in rows):
        raise ValueError("组内该目标表仍有未完成或未通过的场景，不能跳过或合并")
    base = json.loads(rows[0]["config"])
    book = etl_design.Workbook.load(service, project, base, hints=False)
    first = json.loads(rows[0]["summary"])
    tid = book.scenes[base["scene"]][1][1]
    target = base["target"]
    if book.digest != base["digest"] or not first["keys"] or book.tables[tid][1] != target:
        raise ValueError("工作簿版本、目标表或业务主键不一致")
    parts = []
    sources = []
    indices = {}
    demo = False
    for r in rows:
        cfg = json.loads(r["config"])
        info = json.loads(r["summary"])
        if (
            any(cfg[k] != base[k] for k in ("version", "digest", "date", "target", "metadata"))
            or any(info[k] != first[k] for k in ("headers", "keys"))
            or book.scenes[cfg["scene"]][1][1] != tid
        ):
            raise ValueError("同一目标表的场景版本、字段或主键不兼容，无法合并")
        binding = cfg["bindings"][0]
        doc = materials.get(db, project, binding["source"]["id"])
        selection = materials.select(doc, binding["source"])
        if binding["sha"] != doc["sha"]:
            raise ValueError("联调主表材料已变化，请重新联调")
        ref = (doc["sha"], selection["sheet"])
        primary = info["sources"][0]
        shape = {k: v for k, v in selection.items() if k != "id"} | dict(
            encoding=doc.get("encoding"), format=doc["format"]
        )
        if ref not in indices:
            indices[ref] = len(sources)
            sources.append(
                dict(
                    sha=doc["sha"],
                    spec=selection,
                    shape=shape,
                    rows=primary["rows"],
                    name=doc["name"],
                    columns=[],
                )
            )
        src = indices[ref]
        existing = sources[src]
        if existing["shape"] != shape or existing["rows"] != primary["rows"]:
            raise ValueError("同一主表的读取方式不一致，请先统一表头和分隔符")
        for col in binding["columns"].values():
            if col not in existing["columns"]:
                existing["columns"].append(col)
        parts.append(
            dict(
                id=r["id"],
                sha=r["sha"],
                scene=cfg["scene"],
                name=cfg["name"],
                where=cfg["where"],
                rows=info["rows"],
                source=src,
                table=primary["table"],
                file=doc["name"],
            )
        )
        demo = demo or cfg["demo"]
    ids = {p["scene"] for p in parts}
    omitted = [
        s
        for s, (_, line) in book.scenes.items()
        if book.tables.get(line[1], ["", ""])[1].casefold() == target.casefold() and s not in ids
    ]
    total = sum(p["rows"] for p in parts)
    if total > materials.MAX_RECORDS or sum(s["rows"] for s in sources) > 5000000:
        raise ValueError(f"合并上限为 {materials.MAX_RECORDS} 笔、主表合计 500 万行，请按日期或机构拆分")
    config = dict(
        group=group,
        version=book.version,
        date=book.date,
        digest=book.digest,
        target=target,
        table=tid,
        headers=first["headers"],
        keys=first["keys"],
        sources=sources,
        parts=parts,
        rows=total,
        demo=demo,
        omitted=omitted,
        note=status["group"]["note"],
    )
    token = spec.digest([project, config])
    existing = db.execute(
        "SELECT * FROM extract_merges WHERE project=? AND token=? ORDER BY rowid DESC LIMIT 1",
        (project, token),
    ).fetchone()
    return dict(token=token, config=config, current=view(db, existing) if existing else None)


def current(service, db, project, config):
    for part in config["parts"]:
        r = extracts._get(db, project, part["id"])
        cfg = json.loads(r["config"])
        if (
            r["state"] != "ready"
            or r["sha"] != part["sha"]
            or etl_regression.newest(db, project, cfg["family"]) != r["id"]
        ):
            raise ValueError("该组场景已有新一轮联调，请重新批量联调后送测")
        for binding in cfg["bindings"]:
            materials.require_current(db, project, binding["source"], config["date"])
    book = etl_design.Workbook.load(service, project, config, hints=False)
    if book.digest != config["digest"] or meta_lineage.editions(db, project, book) != cfg["metadata"]:
        raise ValueError("工作簿或客户字典已变化，请核对后重新批量联调")


def start(service, project, body):
    key = uuid4().hex
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        result = plan(service, db, project, body)
        standards.confirm(body, result["token"])
        old = result["current"]
        if old and old["state"] not in ("cancelled", "failed"):
            return old
        if (
            db.execute(
                "SELECT count(*) FROM extract_merges WHERE state IN ('queued','running','stopping')"
            ).fetchone()[0]
            >= 3
        ):
            raise ValueError("已有三份跨场景核对进行中，请稍后再试")
        db.execute(
            """INSERT INTO extract_merges(id,project,token,created,actor,config,state,step)
                  VALUES(?,?,?,?,?,?,'queued','等待核对')""",
            (
                key,
                project,
                result["token"],
                int(time.time()),
                required(body.get("actor"), 40),
                dump(result["config"]),
            ),
        )
        record = view(db, get(db, project, key))
    try:
        service.workers.submit(execute, service, project, key)
    except RuntimeError:
        with service.db() as db:
            db.execute(
                "UPDATE extract_merges SET state='failed',step='队列不可用，请重试' WHERE id=?", (key,)
            )
        raise ValueError("核对队列不可用，请重试") from None
    return record


def execute(service, project, key):
    folder = service.root / project / "extracts"
    tmp = folder / (key + ".part")
    dest = folder / (key + ".sqlite3")
    last = 0
    prev = ""

    def update(step, n):
        nonlocal last, prev
        now = time.monotonic()
        if step == prev and now - last < 0.2:
            return
        with service.db() as db:
            if not db.execute(
                """UPDATE extract_merges SET state='running',step=?,processed=? WHERE project=?
                  AND id=? AND state IN ('queued','running')""",
                (step, n, project, key),
            ).rowcount:
                raise batches.Cancelled
        prev, last = step, now

    try:
        update("读取联调记录", 0)
        with service.db() as db:
            cfg = json.loads(get(db, project, key)["config"])
        result = extract_coverage.build(service, project, cfg, tmp, update)
        proof = merge_proof(service, project, cfg)
        result["exclusive"] = proof["exclusive"]
        result["overlaps"] = proof["overlaps"]
        result["overlapKeys"] = extract_coverage.overlap_keys(tmp)
        blocked = bool(result["duplicate"] or not proof["exclusive"] or result["reused"])
        update("核验证据摘要", result["selected"])
        sha = batches.digest(tmp)
        with service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if get(db, project, key)["state"] != "running":
                raise batches.Cancelled
            db.execute(
                "UPDATE extract_merges SET state=?,step=?,summary=?,completed=?,sha=? WHERE id=?",
                (
                    "blocked" if blocked else "ready",
                    (
                        "发现重复主键，已拦截"
                        if result["duplicate"]
                        else "互斥未证明，已禁止合并导出"
                        if blocked
                        else "核对完成，待复核"
                    ),
                    dump(result),
                    int(time.time()),
                    sha,
                    key,
                ),
            )
            os.replace(tmp, dest)
    except Exception as exc:
        with service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            stopped = get(db, project, key)["state"] == "stopping" or isinstance(exc, batches.Cancelled)
            detail = (
                str(exc)
                if stopped or isinstance(exc, ValueError)
                else logbook.explain(exc, "核对失败，请检查联调证据与沙箱空间", "跨场景核对", key)
            )
            db.execute(
                "UPDATE extract_merges SET state=?,step=?,completed=? WHERE id=?",
                (
                    "cancelled" if stopped else "failed",
                    "已停止核对" if stopped else detail,
                    int(time.time()),
                    key,
                ),
            )
        dest.unlink(missing_ok=True)
    finally:
        tmp.unlink(missing_ok=True)


# Only the project input store receives an unmodified CSV. Review exports escape spreadsheet formulas.
def use(service, project, row, body):
    if row["state"] != "ready":
        raise ValueError("核对未通过或存在重复业务主键，禁止合并送测")
    config = json.loads(row["config"])
    summary = json.loads(row["summary"])
    refuse_overlap(merge_proof(service, project, config), summary)
    standards.confirm(body, row["sha"])
    review = dict(
        actor=required(body.get("actor"), 40),
        note=required(body.get("note"), 320, "请填写本次送测范围和复核依据"),
    )
    if (summary["missing"] or config["omitted"]) and body.get(
        "acceptExceptions"
    ) is not True:
        raise ValueError("请分别核实未取行及未纳入场景，并确认送测范围")
    folder = service.root / project / "inputs"
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        tmp = Path(temp) / "merge.csv"
        with (
            extracts.evidence(service, project, row) as db,
            tmp.open("w", encoding="utf-8-sig", newline="") as out,
        ):
            writer = csv.writer(out, quoting=csv.QUOTE_ALL)
            writer.writerow(config["headers"])
            count = 0
            for count, (raw,) in enumerate(db.execute("SELECT payload FROM pieces ORDER BY pos"), 1):
                writer.writerow(json.loads(raw))
                if count % 1024 == 0 and out.tell() > materials.MAX_INPUT:
                    raise ValueError(f"合并结果超过 {materials.MAX_INPUT // (1024 * 1024)} MiB，请拆分机构或日期")
        size = tmp.stat().st_size
        if size > materials.MAX_INPUT or count != config["rows"]:
            raise ValueError("合并结果过大或行数与核对记录不一致")
        sha = batches.digest(tmp)
        key = row["id"]
        now = int(time.time())
        with service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            latest = get(db, project, key)
            if latest["output"]:
                previous = json.loads(latest["review"])
                if any(previous[k] != v for k, v in review.items()):
                    raise ValueError("该核对已经送测，请刷新查看原复核记录")
                return view(db, latest)
            current(service, db, project, config)
            book_reviews.require(db, project, config["version"])
            material = uuid4().hex
            name = f"合并-{config['target'][:70]}-V{config['version']}-{key[:8]}.csv"
            meta = dict(
                format="csv",
                encoding="utf-8-sig",
                delimiter=",",
                warnings=[],
                sheets=[],
                mergeId=key,
                mergeDemo=config["demo"],
                etlKeys=config["keys"],
                etlDate=config["date"],
                mergeTarget=config["target"],
            )
            db.execute(
                "INSERT INTO materials VALUES(?,?,?,?,?,?,?)",
                (material, project, name, sha, size, now, dump(meta)),
            )
            db.execute("INSERT INTO material_uses VALUES(?,?,?)", (material, key, "merge"))
            db.execute(
                "UPDATE extract_merges SET output=?,review=?,step='已生成送测材料' WHERE id=?",
                (material, dump(review | dict(time=now)), key),
            )
            os.replace(tmp, folder / sha)
            return view(db, get(db, project, key))


def handle(service, project, body):
    op = body["op"]
    if op == "mergeBuild":
        return start(service, project, body)
    with service.db() as db:
        if op == "mergePlan":
            db.execute("BEGIN")
            return plan(service, db, project, body)
        if op == "mergeCancel":
            db.execute("BEGIN IMMEDIATE")
            if (
                body.get("confirmed") is not True
                or not db.execute(
                    """UPDATE extract_merges SET state='stopping',step='正在停止'
                 WHERE id=? AND project=? AND state IN ('queued','running')""",
                    (required(body.get("id"), 40), project),
                ).rowcount
            ):
                raise ValueError("请先确认停止或刷新核对状态")
        row = get(db, project, body.get("id"))
        if op in ("mergeRecord", "mergeCancel"):
            return view(db, row)
    if op == "mergeRows":
        return extract_coverage.page(service, project, row, body)
    if op == "mergeFile":
        if body.get("confirmed") is not True:
            raise ValueError("请确认项目内部数据授权范围后再导出")
        from . import extract_merge_export

        return extract_merge_export.download(service, project, row)
    if op == "mergeUse":
        return use(service, project, row, body)
    raise ValueError("未知跨场景核对操作")
