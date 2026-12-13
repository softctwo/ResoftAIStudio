"""Offline sandbox inventory. Only persisted project assets are transferable.

Do not expose this operation via the workstation HTTP API. An operator who owns
the local sandbox may check an exact SQLite snapshot and its referenced files.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import stat
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass

DATABASE = "workbench.sqlite3"
MAX_ENTRIES = 100_000
GIB = 1 << 30
MAX_FILE = 24 * GIB
MAX_TOTAL = 48 * GIB
MIB = 1 << 20
COUNTS = {
    "projects": "projects",
    "tasks": "tasks",
    "issues": "cases",
    "books": "mapping_books",
    "rules": "trace_items",
    "dictionaries": "customer_versions",
    "plans": "project_plans",
    "deliveries": "dossier_records",
    "knowledge": "knowledge",
    "products": "product_plans",
    "materials": "materials",
    "releases": "release_jobs",
    "members": "team_users",
}
RUNS = {
    "batch_runs": ("reconciliation", ("ready",)),
    "extract_runs": ("extracts", ("ready", "blocked")),
    "quality_runs": ("quality", ("ready",)),
}
ACTIVE = {
    "tasks": "status='running'",
    "release_jobs": "state IN ('checking','deploying')",
    "rerun_groups": "state IN ('running','stopping')",
    **{name: "state IN ('queued','running','stopping')" for name in RUNS},
}


class Invalid(ValueError):
    pass


@dataclass(frozen=True)
class Content:
    sha: str
    size: int | None = None


def check_id(name, pattern):
    if not isinstance(name, str) or not re.fullmatch(pattern, name):
        raise Invalid("资产标识无效，请检查台账")
    return name


def safe_file(root: Path, rel: str) -> Path:
    path = root
    for name in rel.split("/"):
        if name in {"", ".", ".."} or "\\" in name:
            raise Invalid("资产路径无效")
        path = path / name
        if path.is_symlink():
            raise Invalid("不能备份指向其他目录或文件的链接")
    if not path.is_file():
        raise Invalid("登记的文件缺失，请检查数据目录")
    return path


def transfer(source, target=None, *, limit=MAX_FILE):
    checksum = hashlib.sha256()
    length = 0
    while block := source.read(MIB):
        length += len(block)
        if length > limit:
            raise Invalid("备份文件超出容量限制或实际长度不一致")
        checksum.update(block)
        if target is not None:
            target.write(block)
    return Content(checksum.hexdigest(), length)


def copy_file(root, rel, expected, output=None):
    try:
        path = safe_file(root, rel)
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE or info.st_size <= 0:
                raise Invalid("源文件类型或大小异常")
            if expected.size is not None and expected.size != info.st_size:
                raise Invalid("文件长度不一致")
            actual = transfer(stream, output, limit=info.st_size)
        if actual.sha != expected.sha or actual.size != info.st_size:
            raise Invalid("文件摘要不一致")
        return actual
    except (OSError, Invalid) as exc:
        label = rel.split("/")
        group = {
            "reconciliation": "比对结果",
            "inputs": "输入材料",
            "quality": "测试结果",
            "extracts": "联调结果",
        }.get(label[1], "项目材料")
        reason = str(exc) if isinstance(exc, Invalid) else "读取或写入失败，请检查权限和磁盘空间"
        raise Invalid(f"{group} {label[-1][:12]} 无法核实，{reason}") from None


def readonly(path, immutable=False):
    db = sqlite3.connect(
        path.as_uri() + "?mode=ro" + ("&immutable=1" if immutable else ""), uri=True, timeout=6
    )
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA query_only=ON")
    return db


def structure(db):
    rows = db.execute("SELECT type,name,sql FROM sqlite_master")
    tables = set()
    for kind, name, sql in rows:
        if kind not in ("table", "index") or (sql and re.search(r"\bCREATE\s+VIRTUAL\s+TABLE\b", sql, re.I)):
            raise Invalid("不支持附加数据库对象，请检查工作区版本")
        if kind == "table":
            tables.add(name)
    required = (
        set(COUNTS.values())
        | set(ACTIVE)
        | {"team_settings", "team_sessions", "notice_sources", "team_roles"}
    )
    if not required <= tables:
        raise Invalid("数据库结构与当前版本不符，请先用同版本工作台检查数据目录")
    if (
        db.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok"
        or db.execute("PRAGMA foreign_key_check").fetchone()
    ):
        raise Invalid("主库完整性或引用检查失败")
    if (
        "extract_merges" in tables
        and db.execute(
            "SELECT 1 FROM extract_merges WHERE state IN ('queued','running','stopping') LIMIT 1"
        ).fetchone()
    ):
        raise Invalid("还有跨场景核对未结束，请在完成后重试")
    if any(
        db.execute(f"SELECT 1 FROM {table} WHERE {flag} LIMIT 1").fetchone() for table, flag in ACTIVE.items()
    ):
        raise Invalid("还有任务、批次或发布未结束，请在完成后重试")


def inventory(db, *, sealed=False):
    structure(db)
    counters = {k: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for k, table in COUNTS.items()}
    if sealed and (
        db.execute("SELECT 1 FROM team_sessions LIMIT 1").fetchone()
        or db.execute("SELECT 1 FROM team_users WHERE token<>('disabled:'||id) LIMIT 1").fetchone()
        or db.execute("SELECT 1 FROM release_jobs WHERE state='waiting' LIMIT 1").fetchone()
        or db.execute("SELECT 1 FROM tasks WHERE kind='ssh' AND status='waiting' LIMIT 1").fetchone()
    ):
        raise Invalid("快照中存在未撤销的会话、成员凭证或待执行预检")
    projects = {check_id(r[0], r"huadong|[0-9a-f]{32}") for r in db.execute("SELECT id FROM projects")}
    if not projects:
        raise Invalid("当前数据目录尚未初始化项目")
    counters["team"] = bool(
        db.execute("SELECT 1 FROM team_settings WHERE key='team' AND value='1'").fetchone()
    )
    if counters["team"] != bool(counters["members"]):
        raise Invalid("成员信息与团队设置不一致")
    files = {}

    def record(project, sub, filename, sha, size=None):
        if project not in projects:
            raise Invalid("材料引用了未登记的项目")
        if size is not None and (type(size) is not int or not 1 <= size <= MAX_FILE):
            raise Invalid("材料登记大小无效")
        name = f"{project}/{sub}/{filename}"
        entry = Content(check_id(sha, r"[a-f0-9]{64}"), size)
        if files.setdefault(name, entry) != entry:
            raise Invalid("同一资产存在冲突登记")
        if len(files) > MAX_ENTRIES:
            raise Invalid("当前工作区文件数量超过备份上限")

    for project, sha, size in db.execute("SELECT project,sha,size FROM materials ORDER BY project,sha"):
        record(project, "inputs", sha, sha, size)
    counters["inputs"] = len(files)
    groups = dict(RUNS)
    # Backups before grouped ETL reconciliation do not have this table.
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='extract_merges'").fetchone():
        groups["extract_merges"] = RUNS["extract_runs"]
    for table, (folder, states) in groups.items():
        count = 0
        for project, key, state, sha in db.execute(
            f"SELECT project,id,state,sha FROM {table} ORDER BY project,id"
        ):
            if state not in states:
                if sha:
                    raise Invalid("未完成的记录存在证据摘要，请先检查台账")
                continue
            record(project, folder, check_id(key, r"[a-f0-9]{32}") + ".sqlite3", sha)
            count += 1
        counters[folder] = counters.get(folder, 0) + count
    return files, counters


def snapshot(root, temp):
    """Never start Workbench on the live data directory. Startup can retire pending work."""
    from . import releases

    source = safe_file(root, DATABASE)
    if not 0 < source.stat().st_size <= MAX_FILE:
        raise Invalid("主库为空或大小超过当前限制")
    path = temp / DATABASE
    deadline = time.monotonic() + 120

    def progress(status, remaining, total):
        if time.monotonic() > deadline:
            raise Invalid("主库繁忙，请在空闲时重试")

    with closing(readonly(source)) as src, closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        src.backup(db, pages=512, progress=progress)
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA secure_delete=ON")
        structure(db)
        with db:
            db.execute("DELETE FROM team_sessions")
            db.execute("UPDATE team_users SET token='disabled:'||id")
            now = int(time.time())
            for row in db.execute("SELECT * FROM release_jobs WHERE state='waiting'").fetchall():
                releases._retire(db, row, "expired", "工作区恢复", "恢复后需重新预检和审批。", now)
            db.execute("""UPDATE tasks SET status='failed',summary='工作区恢复后需重新预检',
             result=json_set(result,'$.canConfirm',json('false')) WHERE kind='ssh' AND status='waiting'""")
        db.execute("VACUUM")
    with closing(readonly(path, True)) as db:
        return inventory(db, sealed=True)
