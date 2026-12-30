"""Project-private, immutable ETL runs. The task ledger and evidence share an ID."""

from __future__ import annotations

import csv
import datetime
import hashlib
import io
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from .bootstrap import install
from . import batches, book_reviews, etl_design, etl_regression, etl_runtime, logbook, materials, operations
from .etl_runtime import dump
from .reconciliation import required
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS extract_runs(
 id TEXT PRIMARY KEY REFERENCES tasks(id),project TEXT NOT NULL REFERENCES projects(id),actor TEXT NOT NULL,
 created INTEGER, completed INTEGER DEFAULT 0, state TEXT, step TEXT, processed INTEGER DEFAULT 0,
 config TEXT NOT NULL, summary TEXT DEFAULT '{}',sha TEXT DEFAULT '',output TEXT DEFAULT '',fingerprint TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS extract_project ON extract_runs(project,created);
CREATE INDEX IF NOT EXISTS extract_group ON extract_runs(project,json_extract(config,'$.group.id'))
 WHERE json_extract(config,'$.group.id') IS NOT NULL;
"""
ACTIVE = ("queued", "running", "stopping")


def init(db):
    from . import pg_registry, extract_merge

    install(db, SCHEMA + etl_regression.SCHEMA + pg_registry.SCHEMA + extract_merge.SCHEMA)
    # Workspaces created by a pre-release build may have individual runs without a series.
    for r in db.execute(
        "SELECT id,config,summary FROM extract_runs WHERE json_extract(config,'$.family') IS NULL"
    ).fetchall():
        key = r["id"]
        cfg = json.loads(r["config"]) | dict(family=key, parent="", round=1)
        db.execute("UPDATE extract_runs SET config=? WHERE id=?", (dump(cfg), key))
        for i, group in enumerate(json.loads(r["summary"]).get("groups", [])):
            db.execute(
                """INSERT OR IGNORE INTO extract_hits SELECT ?,id,?,?,?,0 FROM cases WHERE id=?""",
                (key, etl_regression.signature(group), i, group["count"], f"{key}-{i}"),
            )
    db.execute(
        """UPDATE extract_runs SET state='failed',completed=?,step='服务中断，请确认数据后重新执行'
        WHERE state IN ('queued','running','stopping')""",
        (int(time.time()),),
    )


def _get(db, project, key):
    row = db.execute(
        "SELECT * FROM extract_runs WHERE project=? AND id=?", (project, checked(key, 40))
    ).fetchone()
    if not row:
        raise ValueError("当前项目不存在此联调记录")
    return row


def _view(db, row, full=False):
    cfg = json.loads(row["config"])
    summary = json.loads(row["summary"])
    data = {k: row[k] for k in ("id", "actor", "created", "completed", "state", "step", "processed", "sha")}
    data.update(
        {
            k: cfg[k]
            for k in ("version", "scene", "date", "target", "name", "demo", "family", "parent", "round")
        },
        rows=summary.get("rows", 0),
        issues=summary.get("issues", 0),
        reviewNote=book_reviews.export_blocker(db, row["project"], cfg["version"]),
        **_pass_fields(cfg.get("demo"), summary.get("issues", 0), row["state"]),
    )
    if cfg.get("group"):
        data["group"] = cfg["group"]
    if full:
        data.update(
            summary=summary,
            config=cfg,
            output=materials.get(db, row["project"], row["output"]) if row["output"] else None,
            history=materials.get(db, row["project"], cfg["history"]) if cfg.get("history") else None,
            tickets=etl_regression.linked(db, row),
            latest=etl_regression.newest(db, row["project"], cfg["family"]),
        )
    return data


def bind(db, project, design, items):
    if not isinstance(items, list) or len(items) != len(design.sources):
        raise ValueError("请为每张源表绑定本项目的一份材料")
    specs = {r["key"]: r for r in design.sources}
    bindings = {}
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("源表绑定参数无效")
        key = checked(item.get("key"), 200)
        if key in bindings or key not in specs:
            raise ValueError("源表与工作簿场景不匹配")
        spec = specs[key]
        raw = item.get("source")
        if not isinstance(raw, dict):
            raise ValueError("请为 " + spec["table"] + " 指定材料")
        doc = materials.get(db, project, raw.get("id"))
        source = materials.select(doc, raw)
        columns = item.get("columns", {})
        if not isinstance(columns, dict) or set(columns) - set(spec["fields"]):
            raise ValueError("列绑定与工作簿源字段不匹配")
        values = {name: checked(columns.get(name, name), 128) for name in spec["fields"]}
        if not all(values.values()) or len({v.casefold() for v in values.values()}) != len(values):
            raise ValueError("同表不同源字段不能绑定到同一列，请检查 " + spec["table"])
        bindings[key] = dict(key=key, source=source, sha=doc["sha"], columns=values, name=doc["name"])
    return [bindings[key] for key in specs]


def _sql(design):
    return (
        "-- SQLite · 按字段契约载入文本源表，空单元格按 NULL 处理。\n-- 联调与异常拦截须在工作台执行。\n"
        + design.sql
        + "\n"
    )


def checked_book(service, project, body):
    book = etl_design.Workbook.load(service, project, body)
    if body.get("metaTag", "") != book.meta_tag:
        raise ValueError("客户字典已更新，请返回全簿检查重新核实来源定义")
    if body.get("digest") != book.digest:
        raise ValueError("工作簿校验值不一致，请刷新后重试")
    return book


def queue_slot(db, project, book):
    # Each multi-scene group is a single sequential worker, even when it contains many queued children.
    active = db.execute(
        """SELECT count(DISTINCT coalesce(json_extract(config,'$.group.id'),id))
        FROM extract_runs WHERE project=? AND state IN ('queued','running','stopping')""",
        (project,),
    ).fetchone()[0]
    if active >= 6:
        name = db.execute("SELECT name FROM projects WHERE id=?", (project,)).fetchone()[0]
        raise ValueError(
            f"项目「{name}」联调队列已满：当前 {active} 组占用。请等待其中一组结束后再提交。"
        )
    from . import meta_lineage

    if meta_lineage.editions(db, project, book) != book.metadata:
        raise ValueError("客户字典已更新，请重新核实来源定义")


def _history_day(raw):
    text = (raw or "").strip()
    if " " in text:
        day, clock = text.split(" ", 1)
        core, dot, frac = clock.partition(".")
        if dot and (not frac.isdigit() or not 1 <= len(frac) <= 9):
            raise ValueError("历史基准日期无效，请使用 YYYY-MM-DD、YYYYMMDD 或 YYYY-MM-DD HH:MM:SS")
        try:
            datetime.datetime.strptime(core, "%H:%M:%S")
        except ValueError:
            raise ValueError("历史基准日期无效，请使用 YYYY-MM-DD、YYYYMMDD 或 YYYY-MM-DD HH:MM:SS") from None
        text = day
    for fmt in ("%Y-%m-%d", "%Y%m%d"):
        try:
            parsed = datetime.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
        stamp = parsed.isoformat() if fmt == "%Y-%m-%d" else parsed.strftime("%Y%m%d")
        if stamp == text:
            return parsed
    raise ValueError("历史基准日期无效，请使用 YYYY-MM-DD、YYYYMMDD 或 YYYY-MM-DD HH:MM:SS")


def _history_spec(doc):
    item = dict(id=doc["id"])
    if doc["format"] == "xlsx":
        sheets = doc.get("sheets") or []
        if not sheets:
            raise ValueError("请重新选择可见的 Excel 工作表")
        first = sheets[0]
        item["sheet"] = first["name"]
        item["header"] = first.get("header") or 1
    return materials.select(doc, item)


def _check_history(service, db, project, design, book, history, bindings):
    doc = materials.get(db, project, history)
    if any(item["source"]["id"] == history for item in bindings):
        raise ValueError("历史基准不能使用本次源表材料")
    if not design.plan:
        raise ValueError("场景暂不能绑定历史基准")
    keys = [field.target for field in design.plan.fields if field.key]
    dates = [field for field in design.plan.fields if field.target_type.family in ("date", "datetime")]
    if not keys:
        raise ValueError("场景未声明目标主键，不能绑定历史基准")
    spec = _history_spec(doc)
    report = datetime.date.fromisoformat(book.date)
    seen = set()
    rows = 0
    with materials.table(service, project, doc, spec) as (headers, data):
        index = {name.casefold(): i for i, name in enumerate(headers)}
        missing = [name for name in keys if name.casefold() not in index]
        if missing:
            raise ValueError("历史基准缺少目标主键列：" + "、".join(missing))
        absent = [field.target for field in dates if field.target.casefold() not in index]
        if absent:
            raise ValueError("历史基准缺少日期列：" + "、".join(absent))
        for line, values in data:
            rows += 1
            key = tuple(values[index[name.casefold()]] for name in keys)
            if not all(str(part).strip() for part in key):
                raise ValueError(f"历史基准第 {line} 行主键为空")
            if key in seen:
                raise ValueError("历史基准主键重复，不能作为上期对照")
            seen.add(key)
            for field in dates:
                raw = values[index[field.target.casefold()]]
                if not str(raw or "").strip():
                    if field.required or field.key:
                        raise ValueError(f"历史基准第 {line} 行日期为空")
                    continue
                day = _history_day(raw)
                if day > report:
                    raise ValueError("历史基准日期晚于本次报送日")
    if not rows:
        raise ValueError("历史基准没有数据行")
    return doc


def enqueue(
    db, project, person, key, actor, book, design, items, *, parent="", history="", group=None, service=None
):
    scene = design.info["id"]
    now = int(time.time())
    bindings = bind(db, project, design, items)
    for binding in bindings:
        materials.require_current(db, project, binding["source"], book.date)
    demo = any(materials.is_exercise(db, project, b["sha"]) for b in bindings)
    history = checked(history, 40)
    history_doc = None
    if history:
        if service is None:
            raise ValueError("无法校验历史基准")
        history_doc = _check_history(service, db, project, design, book, history, bindings)
    cfg = dict(
        scene=scene,
        version=book.version,
        date=book.date,
        name=design.info["name"],
        target=design.info["target"],
        digest=book.digest,
        bindings=bindings,
        sql=_sql(design),
        where=design.where,
        demo=demo,
        history=history,
        workbook=book.name,
        warningCount=design.info["warnings"],
        metadata=book.metadata,
    )
    if design.composition:
        cfg["combined"] = True
    fingerprint = hashlib.sha256(dump(cfg).encode()).hexdigest()
    if db.execute(
        """SELECT 1 FROM extract_runs WHERE project=? AND fingerprint=?
            AND state IN ('queued','running','stopping')""",
        (project, fingerprint),
    ).fetchone():
        raise ValueError("相同联调已在执行，请在联调记录中查看")
    etl_regression.attach(db, project, cfg, key, checked(parent, 40))
    if group:
        cfg["group"] = group
    payload = {
        "联调轮次": f"{cfg['family'][:8].upper()} · 第 {cfg['round']} 轮",
        "工作簿": f"{book.name} · V{book.version}",
        "场景": scene + " · " + design.info["name"],
        "报送日": book.date,
        "输入材料": "\n".join(f"{b['key']} ← {b['name']} · {b['sha'][:16]}" for b in bindings),
        "取数条件": design.where or "全部主表记录",
        "extractId": key,
    }
    if history_doc:
        payload["历史基准"] = f"{history_doc['name']} · {history_doc['sha'][:16]}"
    if group:
        payload["联调组"] = f"{group['id'][:8]} · {group['index']}/{group['count']} · {group['note']}"
    title = (
        ("合成演练 · " if demo else "") + f"源表联调 · {cfg['target']} · V{book.version} · {cfg['date']}"
    )[:100]
    db.execute(
        """INSERT INTO tasks(id,project,batch,kind,title,created,status,prompt,payload)
       VALUES(?,?,?,'etl',?,?,'running','归档版本联调',?)""",
        (key, project, key, title, now, dump(payload)),
    )
    if person:
        db.execute("INSERT INTO team_submission VALUES(?,?,?)", (key, person.id, project))
    db.execute(
        """INSERT INTO extract_runs(id,project,actor,created,state,step,config,fingerprint)
       VALUES(?,?,?,?,'queued','排队中',?,?)""",
        (key, project, actor, now, dump(cfg), fingerprint),
    )
    db.executemany(
        "INSERT INTO material_uses VALUES(?,?,?)",
        [(b["source"]["id"], key, "source:" + b["key"]) for b in bindings],
    )
    if history:
        db.execute("INSERT INTO material_uses VALUES(?,?,?)", (history, key, "history"))


def submit(service, project, body, person=None, *, inline=None):
    if body.get("confirmed") is not True:
        raise ValueError("请确认报送日期、来源、过滤条件与授权范围")
    key = uuid4().hex
    actor = required(body.get("actor"), 40, "请填写联调经办人")
    book = checked_book(service, project, body)
    design = book.scene(checked(body.get("scene"), 200)).require()
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        queue_slot(db, project, book)
        enqueue(
            db,
            project,
            person,
            key,
            actor,
            book,
            design,
            body.get("bindings"),
            parent=body.get("parent", ""),
            history=body.get("history", ""),
            service=service,
        )
        if inline:
            inline(db, key)
    if inline:
        execute(service, project, key)
    else:
        service.workers.submit(execute, service, project, key)
    return dict(id=key)


def _store_output(db, service, project, key, path, config, keys):
    ident = uuid4().hex
    name = f"ETL-{config['target'][:80]}-V{config['version']}-{key[:8]}.csv"
    sha = batches.digest(path)
    meta = dict(
        format="csv",
        encoding="utf-8-sig",
        delimiter=",",
        warnings=[],
        sheets=[],
        extractId=key,
        etlKeys=keys,
        etlDate=config["date"],
    )
    db.execute(
        "INSERT INTO materials VALUES(?,?,?,?,?,?,?)",
        (ident, project, name, sha, path.stat().st_size, int(time.time()), dump(meta)),
    )
    db.execute("INSERT INTO material_uses VALUES(?,?,?)", (ident, key, "output"))
    os.replace(path, service.root / project / "inputs" / sha)
    return ident


def _pass_fields(demo, issues, state):
    """区分合成夹具通过和项目材料通过。未就绪或异常轮次不写成已通过。"""
    passed = state == "ready" and not issues
    return dict(
        passKind="fixture" if demo else "material",
        passLabel="" if not passed else ("合成夹具通过" if demo else "项目材料通过"),
    )


def _ready_step(demo, issues):
    if issues:
        return "异常拦截"
    return "合成夹具通过" if demo else "项目材料通过"


def _receipt(cfg, summary):
    rows = [[str(g[k]) for k in ("origin", "field", "reason", "count", "line")] for g in summary["groups"]]
    count = summary["issues"]
    total = summary["rows"]
    if count:
        status = f"联调拦截 {count} 项异常，未生成可用报送结果。"
    elif cfg.get("demo"):
        status = f"合成夹具通过，生成 {total:,} 行。只证明规则形状，不能当作项目材料已核对。"
    else:
        status = f"项目材料通过，生成 {total:,} 行可核对材料。"
    return dict(
        summary=status + f"工作簿 V{cfg['version']}，{cfg['scene']}，报送日 {cfg['date']}。",
        issues=count,
        columns=["源表", "字段", "原因", "项数", "首个源行"],
        rows=rows,
        metrics=[
            dict(label=k, value=str(v))
            for k, v in [
                ("主表行数", summary["sources"][0]["rows"]),
                ("投影行数", total),
                ("异常项数", count),
            ]
        ],
        steps=[
            "核验工作簿和源表摘要",
            "按已确认取数条件执行字段转换",
            "检查关联基数、主键、类型与必填约束",
            status,
        ],
        filename="etl-" + cfg["date"] + ".sql",
        content=cfg["sql"],
        extract=True,
    )


def execute(service, project, key, *, shared=None):
    folder = service.root / project / "extracts"
    dest = folder / (key + ".sqlite3")
    tmp = folder / (key + ".partial")
    output = folder / (key + ".csv")
    last = 0
    label = ""

    def update(step, n):
        nonlocal last, label
        now = time.monotonic()
        if label == step and now - last < 0.28:
            return
        with service.db() as db:
            if not db.execute(
                """UPDATE extract_runs SET state='running',step=?,processed=? WHERE id=? AND project=?
                    AND state IN ('running','queued')""",
                (step, n, key, project),
            ).rowcount:
                raise batches.Cancelled
        label, last = step, now

    try:
        update("校验版本", 0)
        folder.mkdir(mode=0o700, exist_ok=True, parents=True)
        with service.db() as db:
            cfg = json.loads(_get(db, project, key)["config"])
        book = etl_design.Workbook.load(service, project, cfg, hints=False)
        design = book.scene(cfg["scene"]).require()
        if book.digest != cfg["digest"] or _sql(design) != cfg["sql"]:
            raise ValueError("工作簿或编译结果已变化")

        def reader(binding):
            with service.db() as db:
                doc = materials.get(db, project, binding["source"]["id"])
            if doc["sha"] != binding["sha"]:
                raise ValueError("材料摘要发生变化，请重新选择")
            return materials.table(service, project, doc, binding["source"])

        result = etl_runtime.run(
            reader,
            design,
            cfg["bindings"],
            tmp,
            output,
            update,
            stage=shared.stage(cfg["scene"]) if shared else None,
        )
        if cfg["parent"]:
            update("核对复测覆盖", 0)
            with service.db() as db:
                old = _get(db, project, cfg["parent"])
            path = folder / (cfg["parent"] + ".sqlite3")
            if not path.is_file() or batches.digest(path) != old["sha"]:
                raise ValueError("上轮证据缺失或摘要不符，请核对备份")
            result["comparison"] = etl_regression.compare(tmp, path, json.loads(old["summary"]), update)
        update("整理结果并登记异常", result["rows"])
        sha = batches.digest(tmp)
        receipt = _receipt(cfg, result)
        issues = result["issues"]
        now = int(time.time())
        with service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if _get(db, project, key)["state"] != "running":
                raise batches.Cancelled
            doc = "" if issues else _store_output(db, service, project, key, output, cfg, result["keys"])
            etl_regression.capture(db, project, key, cfg, receipt, result, now)
            db.execute(
                """UPDATE tasks SET status=?,issues=?,summary=?,filename=?,result=?
                       WHERE id=? AND project=?""",
                (
                    "waiting" if issues else "done",
                    issues,
                    receipt["summary"],
                    receipt["filename"],
                    dump(receipt),
                    key,
                    project,
                ),
            )
            db.execute(
                """UPDATE extract_runs SET state=?,completed=?,output=?,step=?,summary=?,sha=? WHERE id=?""",
                (
                    "blocked" if issues else "ready",
                    now,
                    doc,
                    _ready_step(cfg.get("demo"), issues),
                    dump(result),
                    sha,
                    key,
                ),
            )
            os.replace(tmp, dest)
    except Exception as exc:
        with service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            state = _get(db, project, key)["state"]
            stopped = state == "stopping" or isinstance(exc, batches.Cancelled)
            detail = (
                "已停止联调"
                if stopped
                else (
                    str(exc)
                    if isinstance(exc, ValueError)
                    else logbook.explain(exc, "执行异常，请核对工作簿、源表材料和沙箱空间", "源表联调", key)
                )
            )
            db.execute(
                "UPDATE extract_runs SET state=?,completed=?,step=? WHERE id=?",
                ("cancelled" if stopped else "failed", int(time.time()), detail, key),
            )
            db.execute("UPDATE tasks SET status='failed',summary=? WHERE id=?", (detail, key))
            dest.unlink(missing_ok=True)
    finally:
        tmp.unlink(missing_ok=True)
        output.unlink(missing_ok=True)


@contextmanager
def evidence(service, project, row):
    path = service.root / project / "extracts" / (row["id"] + ".sqlite3")
    if row["state"] not in ("ready", "blocked") or not path.is_file() or batches.digest(path) != row["sha"]:
        raise ValueError("联调结果未就绪或摘要不符，请恢复备份或重新联调")
    db = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
    db.row_factory = sqlite3.Row
    try:
        yield db
    finally:
        db.close()


def records(service, project, run, body):
    page = body.get("page", 1)
    if type(page) is not int or not 1 <= page <= 1_000_000:
        raise ValueError("页码无效")
    q = checked(body.get("q", ""), 128)
    issue = body.get("issues") is True
    size = 25
    args = []
    where = ["1"]
    with evidence(service, project, run) as db:
        if "appliedIndex" in body or "appliedKind" in body:
            index = body.get("appliedIndex")
            kind = body.get("appliedKind")
            fields = json.loads(run["summary"]).get("substitutions", [])
            if (
                issue
                or type(index) is not int
                or kind not in ("empty", "unknown", "unmatched")
                or not any(item["index"] == index for item in fields)
            ):
                raise ValueError("请选择本轮使用默认值或备用字段的项目")
            where.append("instr(applied,?)>0")
            args.append(f",{index}:{kind},")
        if "gapSource" in body or "gapType" in body:
            index = body.get("gapSource")
            reason = body.get("gapType")
            info = json.loads(run["summary"]).get("sources", [])
            if (
                issue
                or type(index) is not int
                or not 1 <= index < len(info)
                or index > 32
                or reason not in ("missingKey", "noMatch")
            ):
                raise ValueError("请选择关联表与未命中原因")
            if reason not in info[index]:
                raise ValueError("这轮联调没有记录关联明细，请重新验证")
            where.append("(missing & ?) != 0" if reason == "missingKey" else "(unmatched & ?) != 0")
            args.append(1 << (index - 1))
        if issue:
            for field in ["field", "reason", "origin"]:
                value = checked(body.get(field, ""), 520 if field == "field" else 240)
                if value:
                    where.append(field + "=?")
                    args.append(value)
            if q:
                where.append("instr(lower(actual),lower(?)) OR CAST(line AS TEXT)=?")
                args.extend([q, q])
            table = "issues"
        else:
            if q:
                where.append("instr(lower(business_key),lower(?)) OR CAST(line AS TEXT)=?")
                args.extend([q, q])
            table = "records"
        clause = " FROM " + table + " WHERE " + " AND ".join("(" + v + ")" for v in where)
        total = db.execute("SELECT count(*)" + clause, args).fetchone()[0]
        items = []
        query = "SELECT *" + clause + " ORDER BY rowid LIMIT ? OFFSET ?"
        for r in db.execute(query, [*args, size, (page - 1) * size]):
            if issue:
                items.append(dict(r))
            else:
                items.append(
                    dict(
                        n=r["n"],
                        line=r["line"],
                        refs=json.loads(r["refs"]),
                        values=[str(v)[:240] if v is not None else "" for v in json.loads(r["payload"])],
                    )
                )
    return dict(items=items, total=total, page=page, size=size)


def _sample(problem):
    # Generate a source extract from the repository's synthetic G01 example. No customer data is read.
    inputs = Path(__file__).parent / "samples"
    rows = io.StringIO(newline="")
    writer = csv.writer(rows)
    writer.writerow(["acct_no", "branch_no", "gl_item", "ccy", "balance_fen", "biz_date"])
    with (inputs / "initial.csv").open(encoding="utf-8-sig", newline="") as src:
        for i, (acct, org, item, currency, balance, day) in enumerate(list(csv.reader(src))[1:]):
            writer.writerow(
                [
                    " " + acct + " ",
                    org,
                    item.lower(),
                    currency.lower(),
                    "异常金额" if problem and i == 2 else str(int(Decimal(balance) * 100)),
                    # Use a single synthetic partition for the handoff; uploaded inputs are never redated.
                    "20261130",
                ]
            )
            if problem and i == 1:
                writer.writerow([acct, org, item, currency, "10", "20261130"])

    return rows.getvalue().encode(), (inputs / "history.csv").read_bytes()


def demo(service, project, body):
    problem = body.get("invalid") is True
    data, history = _sample(problem)

    def upload(name, data):
        return materials.store(service, project, "合成联调-" + name + ".csv", len(data), io.BytesIO(data))

    return dict(
        input=upload("异常总账" if problem else "总账", data),
        history=upload("历史报送", history),
        date="2026-11-30",
    )


def handle(service, body, person=None):
    project = checked(body.get("project"), 50)
    op = checked(body.get("op"), 20)
    with service.db() as db:
        operations._require_project(db, project)
        if op == "runs":
            return [
                _view(db, r)
                for r in db.execute(
                    "SELECT * FROM extract_runs WHERE project=? ORDER BY created DESC,rowid DESC LIMIT 150",
                    (project,),
                )
            ]
        if op in ("detail", "records", "download", "stop", "close"):
            if op in ("stop", "close"):
                db.execute("BEGIN IMMEDIATE")
            run = _get(db, project, body.get("id"))
            if op == "close":
                return etl_regression.close(db, run, body)
            if op == "detail":
                return _view(db, run, True)
            if op == "stop":
                if not db.execute(
                    """UPDATE extract_runs SET state='stopping',step='正在停止' WHERE id=? AND state IN ('queued','running')""",
                    (run["id"],),
                ).rowcount:
                    raise ValueError("任务状态已变化，请刷新后重试")
                return dict(ok=True)
    if op == "composeTrialLab":
        from . import compose_trial_lab
        from .handover import Download

        data = compose_trial_lab.package()
        return Download(io.BytesIO(data), len(data), "RegPilot-Composition-Trial.zip")
    if op == "priorLab":
        from . import prior_lab
        from .handover import Download

        data = prior_lab.package()
        return Download(io.BytesIO(data), len(data), "RegPilot-Reuse-Composition.zip")
    if op == "replayLab":
        from . import compose_replay_lab
        from .handover import Download

        data = compose_replay_lab.package()
        return Download(io.BytesIO(data), len(data), "RegPilot-Compose-Replay.zip")
    if op == "blendLab":
        from . import blend_lab
        from .handover import Download

        data = blend_lab.package()
        return Download(io.BytesIO(data), len(data), "RegPilot-Blend-Practice.zip")
    if op == "composeLab":
        from . import compose_practice
        from .handover import Download

        data = compose_practice.package()
        return Download(io.BytesIO(data), len(data), "RegPilot-Composition-Practice.zip")
    if op in ("composeProof", "composeFile"):
        from . import compose_proof

        return compose_proof.handle(service, project, body, op)
    if op == "outputTrace":
        from . import extract_trace

        return extract_trace.trace(service, project, body)
    if op.startswith("merge"):
        from . import extract_merge

        return extract_merge.handle(service, project, body)
    if op.startswith("group"):
        from . import extract_groups

        return extract_groups.handle(service, project, body, person)
    if op in ("pgCheck", "pgRegister", "pgDetail", "pgList", "pgIssue", "pgReview"):
        from . import pg_registry

        return pg_registry.handle(service, project, op, body)
    if op == "records":
        return records(service, project, run, body)
    if op == "submit":
        return submit(service, project, body, person)
    if op == "demo":
        return demo(service, project, body)
    if op in ("jobPreview", "jobPackage"):
        from . import etl_jobs

        return etl_jobs.handle(service, project, body, op, person)
    if op in ("review", "plan", "package", "pgPreview", "pgPackage"):
        book = etl_design.Workbook.load(service, project, body)
        if op in ("pgPreview", "pgPackage"):
            from . import etl_pg_package

            result = etl_pg_package.handle(book, project, body, op)
            if op == "pgPackage":
                from . import pg_registry

                try:
                    pg_registry.remember(service, project, book, body)
                except Exception:
                    result.stream.close()
                    raise
            return result
        if op == "review":
            result = book.review()
            with service.db() as db:
                result["reviewNote"] = book_reviews.export_blocker(db, project, book.version)
            return result
        if op == "plan":
            return book.scene(checked(body.get("scene"), 200)).detail() | dict(
                metaTag=book.meta_tag, metadata=book.metadata
            )
        if body.get("confirmed") is not True:
            raise ValueError("请确认授权范围后再导出内部联调工程")
        with service.db() as db:
            book_reviews.require_export(db, project, book.version)
        from .etl_download import package

        return package(book)
    if op == "download":
        from .etl_download import download

        return download(service, project, run, body)
    raise ValueError("未知联调操作")
