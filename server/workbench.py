"""Durable jobs and a closed registry of data, report and deployment tools."""

from __future__ import annotations

import json
import re
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .bootstrap import install
from . import analysis_tools, deploy, local_model, logbook, package_release, planner, report

NAMES = dict(
    policy="监管发文解读",
    metadata="元数据分析",
    etl="ETL 开发",
    test="监管数据测试",
    compare="报表比对",
    detail="明细比对",
    cause="问题归因",
    compliance="合规分析",
    cross="跨制度校验",
    delivery="交付文档",
    weekly="项目周报",
    deploy="应用部署",
    ssh="SSH 远程部署",
    package="取数工程包",
)
TOOLS = {
    kind: module
    for module in (analysis_tools, report, deploy, package_release)
    for kind in module.templates()
}
HEAD = "id,project,batch,kind,title,created,status,issues,summary,filename,model,reviewed,generated,has_word"


def templates(project="huadong"):
    schema = analysis_tools.templates() | deploy.templates() | package_release.templates() | report.templates()
    if project != "huadong":
        for kind, items in schema.items():
            for item in items:
                if (
                    item["key"]
                    in {
                        "data",
                        "history",
                        "east",
                        "rules",
                        "document",
                        "dictionary",
                        "mapping",
                        "keys",
                        "amount",
                        "dimensions",
                    }
                    or kind in ("ssh", "package")
                ):
                    item["value"] = ""
                if kind != "cross" and item["label"].startswith("G01 "):
                    item["label"] = item["label"].removeprefix("G01 ")
    return schema


def checked(value, limit):
    if (
        not isinstance(value, str)
        or len(value) > limit
        or "\x00" in value
        or re.search(r"[\ud800-\udfff]", value)
    ):
        raise ValueError(f"请使用 {limit} 字以内的文本")
    return value.strip()


def plan(body):
    prompt = checked(body.get("prompt"), 2000)
    kinds = planner.suggest(prompt)
    mode = "本地意图识别"
    if body.get("model") is True and not set(kinds).intersection({"ssh", "deploy", "package"}):
        try:
            picked = local_model.plan(prompt, NAMES, kinds)
            if picked and not set(picked).intersection({"ssh", "deploy", "package"}):
                # An LLM may refine an ambiguous request, never silently drop explicit stages.
                if not kinds or set(picked) == set(kinds):
                    kinds = kinds or picked
                    mode = local_model.status()["model"] + " · 本地规划"
        except ValueError:
            mode += " · 采用内置方案"
    if not kinds:
        raise ValueError("未识别出实施场景，请补充任务内容或直接选择智能体")
    values = {}
    if "etl" in kinds:
        match = re.search(r"(\d+)\s*(?:行|条|笔)", prompt)
        if match:
            values["count"] = match[1]
    if "deploy" in kinds or "ssh" in kinds or "package" in kinds:
        if "deploy" in kinds and "回滚" in prompt:
            values["action"] = "回滚"
        match = re.search(r"(?<![0-9.])[vV]?(\d+\.\d+\.\d+)(?![0-9.])", prompt)
        if match:
            values["version"] = match[1]
    return dict(kinds=kinds, mode=mode, values=values)


class Workbench:
    def __init__(self, directory, *, seed_examples=True):
        from . import (
            batches,
            book_reviews,
            knowledge,
            library_exchange,
            standards,
            interviews,
            meetings,
            rulebooks,
            delta_store,
            ledger_store,
            dossiers,
            schedule,
            reruns,
            assistant,
            notice_pages,
            atlas_catalog,
            catalog,
            operations,
            team,
            product,
            extracts,
            quality,
            mart_store,
            releases,
            issues,
            diagnosis,
            collection,
            customer,
            intake,
            requirements,
            regime_pack,
            review_gate,
        )

        self.root = Path(directory).resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.workers = ThreadPoolExecutor(max_workers=3)
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            install(
                db,
                """
                CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL);
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY, project TEXT REFERENCES projects(id), batch TEXT, kind TEXT, title TEXT,
                    created INTEGER, status TEXT, issues INTEGER DEFAULT 0, summary TEXT DEFAULT '',
                    filename TEXT DEFAULT '', model TEXT DEFAULT '', reviewed INTEGER DEFAULT 0,
                    generated INTEGER DEFAULT 0, has_word INTEGER DEFAULT 0,
                    prompt TEXT, payload TEXT, result TEXT DEFAULT '{}');
                CREATE TABLE IF NOT EXISTS indexed_tasks(id TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS cases (
                    id TEXT PRIMARY KEY, project TEXT REFERENCES projects(id), version INTEGER,
                    created INTEGER, updated INTEGER, content TEXT);
                CREATE INDEX IF NOT EXISTS cases_project ON cases(project,updated);
                CREATE TABLE IF NOT EXISTS mapping_books (
                    project TEXT REFERENCES projects(id), version INTEGER, created INTEGER, name TEXT, note TEXT,
                    data BLOB NOT NULL, PRIMARY KEY (project,version));
                CREATE INDEX IF NOT EXISTS tasks_project ON tasks(project,created);
            """,
            )
            held = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='quality_runs'"
            ).fetchone()
            if held:
                db.execute(
                    """UPDATE tasks SET status='failed',summary='服务重启，任务中断，请核实执行状态',filename='',result='{}'
                       WHERE status='running' AND id NOT IN (
                         SELECT id FROM quality_runs WHERE state IN ('queued','running','stopping'))"""
                )
            else:
                db.execute(
                    "UPDATE tasks SET status='failed',summary='服务重启，任务中断，请核实执行状态',filename='',result='{}' WHERE status='running'"
                )
            install(db, knowledge.SCHEMA)
            install(db, library_exchange.SCHEMA)
            install(db, standards.SCHEMA)
            install(db, product.SCHEMA)
            product.backfill(db)
            install(db, book_reviews.SCHEMA)
            install(db, catalog.SCHEMA)
            batches.init(db)
            extracts.init(db)
            quality.init(db)
            mart_store.init(db)
            reruns.init(db)
            install(db, assistant.SCHEMA)
            install(db, notice_pages.SCHEMA)
            install(db, atlas_catalog.SCHEMA)
            install(db, customer.SCHEMA)
            install(db, collection.SCHEMA)
            install(db, interviews.SCHEMA)
            install(db, interviews.interview_draft.SCHEMA)
            install(db, meetings.SCHEMA)
            install(db, rulebooks.SCHEMA)
            install(db, delta_store.SCHEMA)
            install(db, ledger_store.SCHEMA)
            install(db, dossiers.SCHEMA)
            install(db, schedule.SCHEMA)
            install(db, issues.SCHEMA)
            install(db, diagnosis.SCHEMA)
            install(db, intake.SCHEMA)
            install(db, team.SCHEMA)
            install(db, regime_pack.SCHEMA)
            install(db, review_gate.SCHEMA)
            self.team_enabled = team.enabled(db)
            releases.init(db)
            package_release.init(db)
            catalog.backfill(db)
            requirements.init(db)
            operations.backfill(db)
            initial = db.execute("SELECT value FROM team_settings WHERE key='initial_project'").fetchone()
            if self.team_enabled and initial:
                seed = False
                if not db.execute("SELECT 1 FROM projects LIMIT 1").fetchone():
                    db.execute("INSERT INTO projects VALUES(?,?)", (uuid4().hex, initial[0]))
            else:
                seed = db.execute(
                    "INSERT OR IGNORE INTO projects VALUES ('huadong','华东银行监管报送项目')"
                ).rowcount
        if seed and seed_examples:
            for n, (kind, title) in enumerate(
                [
                    ("compare", "合成 G01 初始化与历史报送比对"),
                    ("policy", "G01 报送口径调整通知解读"),
                    ("metadata", "监管数据口径梳理与元数据分析"),
                    ("etl", "报送应用 ETL 开发与造数验证"),
                    ("test", "1104 监管报送数据质量测试"),
                    ("cross", "EAST 与 1104 余额一致性校验"),
                ]
            ):
                self.submit(
                    dict(
                        project="huadong",
                        title=title,
                        prompt="合成样例演练",
                        jobs=[dict(kind=kind, payload={})],
                    ),
                    seed_time=int(time.time()) - 600 - 3600 * n,
                )
        quality.resume(self)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.root / "workbench.sqlite3", timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute("PRAGMA foreign_keys=ON")
                yield db
        finally:
            db.close()

    def projects(self):
        with self.db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM projects ORDER BY rowid")]

    def new_project(self, name):
        name = checked(name, 50)
        if not name or "\n" in name:
            raise ValueError("请填写项目名称")
        key = uuid4().hex
        with self.db() as db:
            if not db.execute("INSERT OR IGNORE INTO projects VALUES (?,?)", (key, name)).rowcount:
                raise ValueError("项目名称已存在")
        return {"id": key}

    def tasks(self, project):
        with self.db() as db:
            rows = db.execute(
                f"SELECT {HEAD} FROM tasks WHERE project=? ORDER BY created DESC,rowid DESC", (project,)
            )
            return [dict(row) | dict(agent=NAMES[row["kind"]]) for row in rows]

    def task(self, key, project):
        from . import intake, notice_pages

        with self.db() as db:
            row = db.execute("SELECT * FROM tasks WHERE id=? AND project=?", (key, project)).fetchone()
            if not row:
                raise ValueError("项目中找不到该任务")
            return dict(row) | dict(
                agent=NAMES[row["kind"]],
                releaseId=key
                if row["kind"] in ("deploy", "ssh", "package")
                and db.execute(
                    "SELECT 1 FROM release_jobs WHERE project=? AND id=?", (project, key)
                ).fetchone()
                else "",
                origins=intake.origins(db, key),
                pdfSource=notice_pages.read(db, project, key),
                result=json.loads(row["result"]),
                payload=json.loads(row["payload"]),
            )

    def submit(self, body, seed_time=None, member=None):
        project = checked(body.get("project"), 50)
        title = checked(body.get("title", ""), 100)
        prompt = checked(body.get("prompt", ""), 2000)
        jobs = body.get("jobs")
        if not isinstance(jobs, list) or not 1 <= len(jobs) <= 4:
            raise ValueError("一次可编排 1 到 4 个智能体")
        if project not in {p["id"] for p in self.projects()}:
            raise ValueError("项目不存在")
        from . import intake, notice_pages

        cache = {}
        schema, batch, ids, seen = templates(project), uuid4().hex, [], set()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            pending = db.execute("SELECT count(*) FROM tasks WHERE status='running'").fetchone()[0]
            if pending + len(jobs) > 24:
                raise ValueError("执行队列已满，请稍后再试")
            for job in jobs:
                if not isinstance(job, dict) or not isinstance(job.get("kind"), str):
                    raise ValueError("智能体参数无效")
                kind, params = job["kind"], job.get("payload")
                if kind not in TOOLS or kind in seen or not isinstance(params, dict):
                    raise ValueError("智能体或输入参数无效")
                if kind in ("ssh", "deploy", "package") and len(jobs) > 1:
                    raise ValueError("部署任务须单独执行")
                seen.add(kind)
                fields = {f["key"]: f["value"] for f in schema[kind]}
                optional = {
                    "policy": {"dictionary", "mapping"},
                    "metadata": {"document"},
                    "compare": {"amount", "tolerance"},
                    "cross": {"amount", "tolerance"},
                }.get(kind, set())
                if set(params) - fields.keys() or (
                    seed_time is None and fields.keys() - set(params) - optional
                ):
                    raise ValueError("请检查任务输入是否完整")
                for k, v in params.items():
                    checked(v, 600000)
                    fields[k] = (
                        v
                        if k in ("mapping", "history", "data", "east", "rules", "dictionary", "document")
                        else v.strip()
                    )
                key = uuid4().hex
                ids.append(key)
                name = title or prompt[:55] or NAMES[kind]
                if len(jobs) > 1:
                    name += " · " + NAMES[kind]
                db.execute(
                    """INSERT INTO tasks(id, project,batch,kind,title,created,status,prompt,payload)
                              VALUES(?,?,?,?,?,?,'running',?,?)""",
                    (
                        key,
                        project,
                        batch,
                        kind,
                        name,
                        seed_time or int(time.time()),
                        prompt,
                        json.dumps(fields, ensure_ascii=False),
                    ),
                )
                intake.attach(
                    self,
                    db,
                    project,
                    key,
                    job,
                    fields,
                    cache,
                    "etl" in seen and kind in ("test", "compliance"),
                )
                notice_pages.attach(db, project, key, job, fields, member or "本机用户")
                if kind in ("deploy", "ssh", "package"):
                    from . import releases

                    releases.register(
                        db,
                        project,
                        key,
                        kind,
                        fields,
                        body.get("release", {}),
                        member,
                        seed_time or int(time.time()),
                    )
                if member:
                    db.execute("INSERT INTO team_submission VALUES(?,?,?)", (key, member, project))
        if seed_time is None:
            self.workers.submit(self.execute, project, ids, body.get("model") is True)
        else:
            self.execute(project, ids, False)
        return ids

    def review(self, key, project, person=None):
        from .team import Denied

        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if (
                person
                and db.execute(
                    "SELECT 1 FROM team_submission WHERE task=? AND project=? AND member=?",
                    (key, project, person.id),
                ).fetchone()
            ):
                raise Denied("该任务由您提交且有待核实事项，请由另一位有复核权限的成员处理")
            if not db.execute(
                """UPDATE tasks SET status='done',reviewed=?
                WHERE id=? AND project=? AND status='waiting' AND kind NOT IN ('ssh','package')""",
                (int(time.time()), key, project),
            ).rowcount:
                raise ValueError("任务无需复核")

    def confirm(self, key, project, digest, *, person=None, details=None):
        task = self.task(key, project)
        result = task["result"]
        if (
            task["kind"] not in ("ssh", "package")
            or not result.get("canConfirm")
            or not digest
            or digest != result.get("previewId")
        ):
            raise ValueError("部署预检无效，请重新预检")
        from . import releases

        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            releases.approve(db, project, key, digest, person, details)
            if not db.execute(
                """UPDATE tasks SET status='running',reviewed=?,summary=?
              WHERE id=? AND project=? AND status='waiting'""",
                (
                    int(time.time()),
                    "已确认，正在执行 SSH 发布" if task["kind"] == "ssh" else "已确认，正在切换工程包版本",
                    key,
                    project,
                ),
            ).rowcount:
                raise ValueError("该预检已失效")
        self.workers.submit(self.execute, project, [key], False, digest)

    def execute(self, project, ids, use_model, preview_id=""):
        name = next(p["name"] for p in self.projects() if p["id"] == project)
        blocked = False
        generated = None
        for key in ids:
            task = self.task(key, project)
            kind = task["kind"]
            payload = task["payload"]
            try:
                if blocked:
                    raise ValueError("前序步骤失败，未执行本步骤")
                ctx = dict(
                    project=name,
                    project_id=project,
                    workdir=str(self.root / project),
                    confirmed=bool(preview_id),
                    preview_id=preview_id,
                    service=self,
                )
                if kind in ("ssh", "deploy", "package"):
                    from . import releases

                    ctx["proof_verified"] = releases.dispatch(self, project, key, bool(preview_id))
                if kind in ("weekly", "delivery"):
                    from .batches import report_rows
                    from .operations import cases
                    from . import (
                        product,
                        customer,
                        requirements,
                        quality,
                        releases,
                        diagnosis_links,
                        progress_report,
                    )

                    ctx["activity"] = progress_report.events(self, project)
                    ctx["tasks"] = self.tasks(project)
                    ctx["cases"] = cases(self, project)
                    ctx["batches"] = report_rows(self, project)
                    ctx["products"] = product.report_rows(self, project)
                    ctx["dictionaries"] = customer.report_rows(self, project)
                    ctx["requirements"] = requirements.report_rows(self, project)
                    ctx["quality"] = quality.report_rows(self, project)
                    ctx["releaseEvents"] = releases.report_rows(self, project)
                    ctx["diagnoses"] = diagnosis_links.report_rows(self, project)
                inherited = generated and kind in ("test", "compliance")
                if inherited:
                    payload["data"] = generated
                if kind == "etl" and payload["mapping"].lstrip().startswith("{"):
                    from .mapping_store import execute

                    result = execute(payload)
                else:
                    result = TOOLS[kind].run(kind, payload, ctx)
                    if task.get("pdfSource"):
                        from . import notice_pages

                        notice_pages.annotate(task, result)
                if inherited:
                    result["steps"].insert(0, "使用前序 ETL 输出的造数明细")
                if kind == "etl":
                    generated = result["generatedData"]
                mode = "内置工具"
                if use_model and not preview_id:
                    evidence = {k: result[k] for k in ["summary", "metrics", "issues", "columns"]}
                    rows = result["rows"]
                    if kind in ("test", "compliance"):
                        rows = sorted(rows, key=lambda row: row[3] != "异常")
                    if kind == "metadata":
                        rows = sorted(rows, key=lambda row: row[-1] == "匹配")
                    evidence["rows"] = rows[:4] if kind != "ssh" else []
                    while evidence["rows"] and len(json.dumps(evidence, ensure_ascii=False)) > 3400:
                        evidence["rows"].pop()
                    try:
                        result["advice"] = local_model.review(
                            task["prompt"] or task["title"], NAMES[kind], evidence
                        )
                        mode = local_model.status()["model"]
                    except ValueError:
                        result["modelError"] = "本地模型暂不可用，已保留工具执行结果。"
                status = (
                    "waiting"
                    if result["issues"] or result.get("conditionGaps") or result.get("canConfirm")
                    else "done"
                )
                if kind == "ssh" and result["issues"]:
                    status = "failed"
                from . import catalog, operations, requirements

                with self.db() as db:
                    if kind in ("ssh", "deploy", "package"):
                        db.execute("BEGIN IMMEDIATE")
                        releases.finish(db, project, key, result, int(time.time()))
                    operations.capture(db, project, key, kind, result, task["created"])
                    catalog.register(db, project, key, kind, payload)
                    requirements.register(db, project, key, kind, payload, result, task["created"])
                    db.execute(
                        """UPDATE tasks SET status=?,issues=?,summary=?,filename=?,model=?,payload=?,result=?,
                       generated=?,has_word=? WHERE id=?""",
                        (
                            status,
                            result["issues"],
                            result["summary"],
                            result["filename"],
                            mode,
                            json.dumps(payload, ensure_ascii=False),
                            json.dumps(result, ensure_ascii=False),
                            int("generatedData" in result),
                            int("docxBase64" in result),
                            key,
                        ),
                    )
            except Exception as exc:
                blocked = True
                reason = (
                    str(exc)
                    if isinstance(exc, ValueError)
                    else logbook.explain(exc, "沙箱执行失败，请检查输入和服务环境", "任务 " + kind, key)
                )
                with self.db() as db:
                    if kind in ("ssh", "deploy", "package"):
                        from . import releases

                        db.execute("BEGIN IMMEDIATE")
                        releases.failed(db, project, key, exc, reason[:800])
                    db.execute(
                        "UPDATE tasks SET status='failed',summary=?,filename='',result='{}' WHERE id=?",
                        (reason[:800], key),
                    )
