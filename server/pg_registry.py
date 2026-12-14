"""Immutable project records for compiled packages and returned execution evidence."""

from __future__ import annotations
import json
import time
from uuid import uuid4
from . import (
    etl_design,
    etl_pg_package,
    etl_pgsql,
    etl_regression,
    materials,
    meta_lineage,
    operations,
    pg_contents,
    pg_receipt,
)
from .etl_runtime import dump
from .reconciliation import required
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS pg_packages(
 project TEXT NOT NULL REFERENCES projects(id),program TEXT NOT NULL,
 created INTEGER NOT NULL,actor TEXT NOT NULL,spec TEXT NOT NULL,
 PRIMARY KEY(project,program)
);
CREATE TABLE IF NOT EXISTS pg_receipts(
 id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),
 created INTEGER NOT NULL,actor TEXT NOT NULL,program TEXT NOT NULL,
 digest TEXT NOT NULL,attachment TEXT NOT NULL REFERENCES materials(id),
 receipt TEXT NOT NULL,summary TEXT NOT NULL,groups TEXT NOT NULL,note TEXT NOT NULL,
 UNIQUE(project,digest)
);
CREATE INDEX IF NOT EXISTS pg_receipts_latest ON pg_receipts(project,created);
CREATE TABLE IF NOT EXISTS pg_cases(
 receipt TEXT NOT NULL REFERENCES pg_receipts(id),position INTEGER NOT NULL,
 ticket TEXT NOT NULL REFERENCES cases(id),reused INTEGER NOT NULL,
 PRIMARY KEY(receipt,position)
);
CREATE INDEX IF NOT EXISTS pg_issues ON pg_cases(ticket);
"""


def spec(book, scene, program):
    design = book.scene(scene).require()
    pg = etl_pgsql.Program(book, design)
    return dict(
        version=book.version,
        workbook=book.digest,
        scene=scene,
        date=book.date,
        metaTag=book.meta_tag,
        metadata=book.metadata,
        program=program,
        views=pg.views,
    )


def remember(service, project, book, body):
    program = body["program"]
    who = required(body.get("actor", "本机用户"), 40)
    package = spec(book, checked(body["scene"], 200), program)
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        if meta_lineage.editions(db, project, book) != book.metadata:
            raise ValueError("客户字典已变化，请重新预览工程")
        db.execute(
            "INSERT OR IGNORE INTO pg_packages VALUES(?,?,?,?,?)",
            (project, program, int(time.time()), who, dump(package)),
        )


def match_package(service, project, receipt, body):
    with service.db() as db:
        row = db.execute(
            "SELECT * FROM pg_packages WHERE project=? AND program=?", (project, receipt["program"])
        ).fetchone()
    if row:
        package = json.loads(row["spec"])
        issuer = dict(actor=row["actor"], created=row["created"])
    else:
        # An exported 0.24 program may predate the local register. Only allow an exact rebuild.
        day = body.get("exportDay") or receipt["date"]
        current = etl_design.Workbook.load(service, project, dict(version=receipt["version"], date=day))
        _, _, _, rebuilt = etl_pg_package.project(current, receipt["scene"], project)
        if rebuilt["program"] != receipt["program"]:
            raise ValueError("本项目没有匹配的工程。旧包请核对导出时的默认报告日、工作簿和字典版本")
        package = spec(current, receipt["scene"], receipt["program"])
        issuer = None
    if any(receipt[k] != package[k] for k in ("scene", "workbook", "program", "metaTag", "version")):
        raise ValueError("回执与已导出的工作簿、字典或场景不符")
    book = etl_design.Workbook.load(service, project, receipt, hints=False)
    if book.digest != receipt["workbook"]:
        raise ValueError("工作簿版本摘要不符")
    design = book.scene(receipt["scene"]).require()
    pg_receipt.verify_coverage(receipt, design)
    names = (
        package["views"]
        if receipt["sourceMode"] == "views"
        else [f"source_{i}.csv" for i in range(1, len(design.sources) + 1)]
    )
    if [s["file"] for s in receipt["sources"]] != names:
        raise ValueError("回执中的源文件或视图清单与工程不符")
    return book, design, package, issuer


def local_run(db, project, r, package):
    if r["sourceMode"] != "files":
        return None
    candidates = db.execute(
        """SELECT * FROM extract_runs WHERE project=? AND state IN ('ready','blocked')
        AND json_extract(config,'$.scene')=? AND json_extract(config,'$.version')=?
        AND json_extract(config,'$.date')=? ORDER BY completed DESC,rowid DESC""",
        (project, r["scene"], r["version"], r["date"]),
    )
    for item in candidates:
        config = json.loads(item["config"])
        if config["digest"] != r["workbook"] or config.get("metadata", []) != package["metadata"]:
            continue
        links = config["bindings"]
        if [b["sha"] for b in links] != [s["sha"] for s in r["sources"]]:
            continue
        if any(
            b["source"]["header"] != 1
            or b["source"]["delimiter"] != ","
            or b["source"]["sheet"]
            or any(c.casefold() != v.casefold() for c, v in b["columns"].items())
            for b in links
        ):
            continue
        return item
    return None


def missing_reason(db, project, r, spec):
    if r["sourceMode"] == "views":
        return "来源为授权视图，工作台未取得同一事务的原始快照。"
    rows = db.execute(
        """SELECT config FROM extract_runs WHERE project=? AND state IN ('ready','blocked')
          AND json_extract(config,'$.scene')=? ORDER BY completed DESC, rowid DESC""",
        (project, r["scene"]),
    )
    level = 0
    days = []
    for row in rows:
        cfg = json.loads(row[0])
        if cfg["version"] != r["version"] or cfg["digest"] != r["workbook"]:
            level = max(level, 1)
        elif cfg.get("metadata", []) != spec["metadata"]:
            level = max(level, 2)
        elif cfg["date"] != r["date"]:
            level = max(level, 3)
            if len(days) < 2 and cfg["date"] not in days:
                days.append(cfg["date"])
        elif [b["sha"] for b in cfg["bindings"]] != [s["sha"] for s in r["sources"]]:
            level = max(level, 4)
        else:
            return "联调文件格式、表头位置或字段绑定不同。"
    return [
        "本项目还没有该场景已完成的联调记录。",
        "本地联调使用了不同的工作簿版本。",
        "客户字典基线与本地联调不同。",
        "报送日不同。最近的本地联调日期为" + "、".join(days) + "。",
        "同一报送日的来源文件摘要不同，请检查文件版本、顺序与编码。",
    ][level]


def compare(service, project, run, attachment, r, review):
    if not run:
        return "仅核对附件", None
    from . import extracts

    result = json.loads(run["summary"])
    match = (
        result["rows"] == r["projected"]
        and result["excluded"] == r["excluded"]
        and result["issues"] == r["referenceIssues"]
        and [s["rows"] for s in result["sources"]] == [s["rows"] for s in r["sources"]]
        and (run["state"] == "ready") == (r["state"] == "matched")
    )
    check = dict(
        id=run["id"],
        actor=run["actor"],
        at=run["completed"],
        state=run["state"],
        count=result["rows"],
        issues=result["issues"],
        sha=run["sha"],
    )
    if match and run["state"] == "ready":
        with service.db() as db:
            output = materials.get(db, project, run["output"])
        materials.verify(service, project, output)
        check["fileSha"] = output["sha"]
        match = output["sha"] == attachment["sha"]
    if match and r.get("coverage"):
        reference = [
            dict(selected=s["selected"], groups=s["groups"], outside=s["extraRows"], matched=s["matched"])
            for s in result["sources"]
        ]
        match = r["coverage"] == reference
        check["coverage"] = match
    if match and run["state"] == "blocked":
        with extracts.evidence(service, project, run) as proof:
            reference = pg_receipt.checks_digest(
                proof.execute("""SELECT origin,line,field,reason,count(*) FROM issues
                GROUP BY origin,line,field,reason ORDER BY origin,line,field,reason""")
            )
        match = review["reference"] == reference and not r["findings"]["engineDifferences"]
    return "同源一致" if match else "同源不符", check


def duplicate(db, project, key):
    return db.execute("SELECT id FROM pg_receipts WHERE project=? AND digest=?", (project, key)).fetchone()


def inspect(service, project, body, save):
    receipt = pg_receipt.parse(project, body.get("receipt"))
    fingerprint = pg_receipt.digest(receipt)
    with service.db() as db:
        exists = duplicate(db, project, fingerprint)
        if exists:
            return dict(id=exists["id"], existing=True)
    book, design, package, issuer = match_package(service, project, receipt, body)
    if not save and body.get("envelopeOnly") is True:
        name = "output.csv" if receipt["state"] == "matched" else "triage.csv"
        return dict(existing=False, file=name, sha=receipt["hashes"][name])
    with service.db() as db:
        material = materials.get(db, project, body.get("material"))
    proof = pg_contents.verify(service, project, material, receipt, design)
    with service.db() as db:
        current = meta_lineage.editions(db, project, book)
        run = local_run(db, project, receipt, package)
        reason = "" if run else missing_reason(db, project, receipt, package)
        demo = any(
            materials.is_exercise(db, project, s["sha"]) for s in receipt["sources"]
        ) or materials.is_exercise(db, project, material["sha"])
    status, linked = compare(service, project, run, material, receipt, proof)
    groups = proof["groups"]
    if status == "同源不符":
        groups.insert(
            0,
            dict(
                origin=design.info["target"],
                field="执行结果",
                reason="同源结果不一致",
                count=1,
                first=0,
                differences=1,
                linked=0,
            ),
        )
    profile = dict(
        scene=receipt["scene"],
        name=design.info["name"],
        target=design.info["target"],
        version=book.version,
        date=receipt["date"],
        sourceMode=receipt["sourceMode"],
        state=receipt["state"],
        projected=receipt["projected"],
        items=receipt["findings"]["checkItems"],
        status=status,
        groupCount=len(groups),
        local=linked,
        gap=reason,
        demo=demo,
        file=material["name"],
        keys=proof["keys"],
        issuer=issuer,
        exportDay=package["date"],
        metadata=package["metadata"],
        **(
            {"lanes": [{k: s[k] for k in ("system", "role", "missing")} for s in design.sources]}
            if design.composition
            else {}
        ),
        changed=current != package["metadata"],
    )
    token = pg_receipt.digest([project, material["id"], fingerprint, profile, groups])
    if not save:
        return dict(existing=False, summary=profile, receipt=receipt, groups=groups[:25], token=token)
    if body.get("token") != token or body.get("confirmed") is not True:
        raise ValueError("核验依据已变化，请重新预检回执并确认授权")
    actor = required(body.get("actor"), 40, "请填写经办人")
    note = required(body.get("note"), 400, "请记录执行环境标识、交接来源及核查说明，无需提供账号或地址")
    key = uuid4().hex
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        exists = duplicate(db, project, fingerprint)
        if exists:
            return dict(id=exists["id"], existing=True)
        if (
            current != meta_lineage.editions(db, project, book)
            or materials.get(db, project, material["id"])["sha"] != material["sha"]
        ):
            raise ValueError("材料或字典基线已变化，请重新核验")
        local = local_run(db, project, receipt, package)
        if (local["id"] if local else None) != (run["id"] if run else None):
            raise ValueError("同源联调记录已变化，请重新核验")
        db.execute(
            "INSERT INTO pg_receipts VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                key,
                project,
                int(time.time()),
                actor,
                receipt["program"],
                fingerprint,
                material["id"],
                body["receipt"],
                dump(profile),
                dump(groups),
                note,
            ),
        )
        db.execute("INSERT INTO material_uses VALUES(?,?,?)", (material["id"], key, "pg-receipt"))
        if status == "同源一致" and run["state"] == "blocked":
            links = {
                r["signature"]: r["ticket"]
                for r in db.execute(
                    """SELECT h.signature,h.ticket FROM extract_hits h
                JOIN cases c ON c.id=h.ticket WHERE c.project=? AND h.run=? AND h.position>=0""",
                    (project, run["id"]),
                )
            }
            for idx, g in enumerate(groups):
                ticket = links.get(etl_regression.signature(g))
                if ticket:
                    db.execute("INSERT INTO pg_cases VALUES(?,?,?,1)", (key, idx, ticket))
    return dict(id=key, existing=False)


def lookup(db, project, key):
    row = db.execute(
        "SELECT * FROM pg_receipts WHERE project=? AND id=?", (project, checked(key, 40))
    ).fetchone()
    if not row:
        raise ValueError("本项目没有该工程回执")
    return row


def ticket(db, project, row, body):
    positions = body.get("positions")
    groups = json.loads(row["groups"])
    if (
        not isinstance(positions, list)
        or not 1 <= len(positions) <= 50
        or not all(type(n) is int and 0 <= n < len(groups) for n in positions)
        or len(set(positions)) != len(positions)
    ):
        raise ValueError("请选择 1 至 50 组待核实记录")
    actor = required(body.get("actor"), 40)
    owner = required(body.get("owner"), 40, "请指定责任人")
    category = body.get("category")
    if category not in ("实施问题", "数据问题", "产品问题", "口径问题"):
        raise ValueError("请核实问题分类")
    summary = json.loads(row["summary"])
    ids = []
    created = 0
    for index in positions:
        entry = db.execute(
            "SELECT ticket FROM pg_cases WHERE receipt=? AND position=?", (row["id"], index)
        ).fetchone()
        if entry:
            ids.append(entry["ticket"])
            continue
        data = groups[index]
        key = uuid4().hex
        evidence = (
            f"PostgreSQL 工程回执 {row['id']} · 工作簿 V{summary['version']} · {summary['date']}\n"
            f"{summary['scene']} / {data['origin']} / {data['field']} · {data['reason']} · {data['count']} 项\n"
            f"首个来源位置 {data['first'] or '整体'} · 两侧次数差异 {data['differences']} 项 · 同笔主键列转换异常 {data['linked']} 项\n"
            f"验收范围 {summary['status']} · 工程 {row['program']}"
        )
        issue = dict(
            title=(summary["target"] + " · " + data["field"] + " · " + data["reason"])[:140],
            task="",
            actor=actor,
            owner=owner,
            category=category,
            priority="高" if data["differences"] or "主键" in data["reason"] else "中",
            status="待处理",
            due="",
            note="",
            history=[],
            evidence=evidence,
            retest="",
        )
        operations.write_ticket(db, key, issue, int(time.time()), True, project)
        db.execute("INSERT INTO pg_cases VALUES(?,?,?,0)", (row["id"], index, key))
        created += 1
        ids.append(key)
    return dict(ids=ids, created=created)


def detail(db, project, row):
    details = {k: row[k] for k in ("id", "actor", "created", "note", "program", "digest")}
    details.update(
        receipt=json.loads(row["receipt"]),
        summary=json.loads(row["summary"]),
        groups=json.loads(row["groups"]),
        attachment=materials.get(db, project, row["attachment"]),
    )
    for item in db.execute(
        """SELECT k.position,k.ticket,k.reused,c.content FROM pg_cases k
           JOIN cases c ON k.ticket=c.id WHERE k.receipt=? AND c.project=?""",
        (row["id"], project),
    ):
        issue = json.loads(item["content"])
        details["groups"][item["position"]]["ticket"] = dict(
            id=item["ticket"], status=issue["status"], owner=issue["owner"], reused=bool(item["reused"])
        )
    return details


def listing(db, project):
    result = []
    for r in db.execute(
        """SELECT id,created,actor,summary,(SELECT count(*) FROM pg_cases h WHERE h.receipt=p.id) AS tickets
        FROM pg_receipts p WHERE project=? ORDER BY created DESC,rowid DESC""",
        (project,),
    ):
        summary = json.loads(r["summary"])
        result.append(
            {k: r[k] for k in ("id", "created", "actor", "tickets")}
            | {
                k: summary[k]
                for k in (
                    "scene",
                    "version",
                    "target",
                    "date",
                    "status",
                    "state",
                    "projected",
                    "items",
                    "groupCount",
                    "demo",
                )
            }
        )
    return dict(items=result)


def handle(service, project, op, body):
    if op in ("pgCheck", "pgRegister"):
        return inspect(service, project, body, op == "pgRegister")
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE" if op == "pgIssue" else "BEGIN")
        if op == "pgList":
            return listing(db, project)
        row = lookup(db, project, body.get("id"))
        if op == "pgIssue":
            return ticket(db, project, row, body)
        if op == "pgDetail":
            return detail(db, project, row)
        if op == "pgReview":
            if body.get("confirmed") is not True:
                raise ValueError("请确认有权导出内部回执资料")
            from .pg_review import export

            return export(service, project, detail(db, project, row), row["receipt"])
    raise ValueError("未知回执操作")
