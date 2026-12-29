"""现场 dbx 接入包：安装检查、只读配置样例、连通性自检和验收记录。

作者：张彦龙
本模块不接收数据库口令，不把凭证明文写入样例或验收记录。没有 dbx 时退回合成演练库和只读 SQLite 快照。
"""

from __future__ import annotations

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile

from . import dbx_connector as cx, mart, mart_fixture, mart_plan, workbench

SECRET_KEYS = {
    "password",
    "passwd",
    "secret",
    "token",
    "dsn",
    "connection",
    "connstr",
    "connectionstring",
}
FALLBACK = "未安装 dbx 时，请使用合成演练库或管理员批准的只读 SQLite 快照完成找表、汇总和单笔追查。"


def _secret_hits(value, trail=""):
    hits = []
    if isinstance(value, dict):
        for key, item in value.items():
            name = str(key)
            path = f"{trail}.{name}" if trail else name
            if name.casefold() in SECRET_KEYS:
                hits.append(path)
            hits.extend(_secret_hits(item, path))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            hits.extend(_secret_hits(item, f"{trail}[{index}]"))
    return hits


def _write_new(path, payload):
    target = Path(path)
    if not target.is_absolute():
        raise ValueError("输出路径须为绝对路径")
    raw = payload if isinstance(payload, bytes) else (
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    ).encode()
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as dest:
        dest.write(raw)
    return str(target)


def locate_dbx(binary=None):
    """查找原生 dbx。找不到时返回明确原因，不抛出业务异常。"""
    candidates = []
    if binary:
        candidates.append(Path(binary))
    found = shutil.which("dbx")
    if found:
        candidates.append(Path(found))
    for path in candidates:
        if path.is_file() and os.access(path, os.X_OK):
            version = ""
            try:
                version = subprocess.check_output(
                    [str(path), "--version"],
                    text=True,
                    stderr=subprocess.STDOUT,
                    timeout=5,
                ).strip()
            except (OSError, subprocess.SubprocessError):
                version = ""
            return dict(
                available=True,
                binary=str(path.resolve()),
                version=version.splitlines()[0][:120] if version else "",
                reason="",
            )
    if binary:
        reason = "指定的 dbx 可执行文件不存在或不可执行。" + FALLBACK
    else:
        reason = "未在 PATH 中找到 dbx 原生 CLI。" + FALLBACK
    return dict(available=False, binary="", version="", reason=reason)


def doctor(binary=None):
    report = locate_dbx(binary)
    report.update(
        kit="dbx-onsite",
        readonly=True,
        storesPlaintextSecrets=False,
        fallback="synthetic-or-sqlite-snapshot",
        nextStep=(
            "已找到 dbx，可继续登记只读连接并运行 --accept。"
            if report["available"]
            else FALLBACK
        ),
    )
    return report


def sample_sqlite(project, snapshot):
    profile = mart_fixture.profile(project)
    return dict(
        version=1,
        links=dict(memory=dict(engine="sqlite", file=str(Path(snapshot).resolve()))),
        profiles=[
            dict(
                id="bank",
                project=project,
                label="合成只读快照",
                vendor="合成数据",
                orgs=list(mart_fixture.ORGS),
                limit=cx.MAX_ROWS,
                views=profile["views"],
            )
        ],
    )


def sample_dbx(project):
    profile = mart_fixture.profile(project)
    views = []
    for view in profile["views"]:
        item = {k: v for k, v in view.items() if k != "link"}
        item["link"] = "reporting"
        item["schema"] = "public"
        views.append(item)
    return dict(
        version=1,
        links=dict(
            reporting=dict(
                engine="dbx",
                binary="/opt/dbx/dbx",
                state="/srv/regpilot/dbx",
                name="替换为只读连接名",
                pin="0" * 64,
                dialect="postgres",
            )
        ),
        profiles=[
            dict(
                id="reporting",
                project=project,
                label="监管报送联测",
                vendor="请按实际项目适配",
                orgs=["001"],
                limit=cx.MAX_ROWS,
                views=views,
            )
        ],
    )


def write_samples(folder, project):
    root = Path(folder)
    if not root.is_absolute():
        raise ValueError("样例目录须为绝对路径")
    root.mkdir(parents=True, exist_ok=True)
    snapshot = root / "snapshot.sqlite3"
    if snapshot.exists():
        raise FileExistsError("样例目录中已有快照文件，请另选空目录")
    with closing(sqlite3.connect(snapshot)) as db:
        mart_fixture.populate(db)
    sqlite_cfg = sample_sqlite(project, snapshot)
    dbx_cfg = sample_dbx(project)
    for payload in (sqlite_cfg, dbx_cfg):
        hits = _secret_hits(payload)
        if hits:
            raise ValueError("配置样例不能包含口令或连接串字段")
    written = [
        _write_new(root / "sqlite-snapshot.example.json", sqlite_cfg),
        _write_new(root / "dbx-readonly.example.json", dbx_cfg),
        str(snapshot),
    ]
    return dict(project=project, files=written, storesPlaintextSecrets=False)


def _record_check(checks, key, ok, detail):
    checks.append(dict(id=key, ok=bool(ok), detail=detail))
    if not ok:
        raise ValueError(detail)


def _lookup_bindings(profile):
    draft = mart_plan.initial(profile)
    return [
        {k: item[k] for k in ("id", "fields", "unit")}
        for item in draft["bindings"]
        if item["id"] != "indicators"
    ]


def drill(service, project, profile_id):
    """在合成库或只读快照上完成找表、汇总预览确认和单笔追查。"""
    profile = cx.resolve(project, profile_id)
    stamp = cx.digest(profile)
    checks = []
    found = mart.handle(
        service,
        dict(
            op="find",
            project=project,
            actor="验收",
            profile=profile_id,
            question="贷款余额在哪些表",
            stamp=stamp,
        ),
    )
    _record_check(
        checks,
        "find",
        bool(found.get("items")),
        "已按业务名称检索已登记视图和字段",
    )
    scope = dict(day=mart_fixture.DAY, orgs=list(mart_fixture.ORGS), batch="B01")
    preview = mart.handle(
        service,
        dict(
            op="queryPlan",
            project=project,
            actor="验收",
            profile=profile_id,
            view="loans",
            scope=scope,
            question="按机构和币种汇总贷款余额",
        ),
    )
    sql = preview.get("plan", {}).get("sql", "")
    _record_check(checks, "preview", bool(sql), "汇总问句已返回预览 SQL，尚未取数")
    answer = mart.handle(
        service,
        dict(
            op="query",
            project=project,
            actor="验收",
            token=preview["token"],
            confirmed=True,
        ),
    )
    _record_check(checks, "summary", bool(answer.get("rows")), "确认后已完成只读汇总取数")
    lookup = mart.handle(
        service,
        dict(
            op="lookupPlan",
            project=project,
            actor="验收",
            profile=profile_id,
            stamp=stamp,
            view="loans",
            scope=scope,
            question="追查借据号 000204",
            bindings=_lookup_bindings(profile),
            options=mart_plan.initial(profile)["options"],
        ),
    )
    trace_sql = " ".join(
        item.get("sql", "") for item in lookup.get("bindings", []) if isinstance(item, dict)
    )
    _record_check(
        checks,
        "tracePreview",
        "000204" in trace_sql,
        "单笔追查已返回预览 SQL，尚未取数",
    )
    traced = mart.handle(
        service,
        dict(
            op="lookup",
            project=project,
            actor="验收",
            token=lookup["token"],
            confirmed=True,
        ),
    )
    _record_check(checks, "trace", bool(traced), "确认后已完成单笔跨层追查")
    return dict(profile=profile_id, checks=checks, previewSql=sql)


def _read_config(path):
    target = Path(path)
    if not target.is_absolute() or not target.is_file():
        raise ValueError("验收配置须为已存在的绝对路径")
    raw = json.loads(target.read_text(encoding="utf-8"))
    hits = _secret_hits(raw)
    if hits:
        raise ValueError("配置中不能包含口令或连接串字段：" + "、".join(hits[:6]))
    if not isinstance(raw, dict):
        raise ValueError("配置版本或内容无效")
    return raw


def _engines(raw):
    links = raw.get("links") if isinstance(raw, dict) else None
    if not isinstance(links, dict):
        return set()
    return {item.get("engine") for item in links.values() if isinstance(item, dict)}


def _rewrite_project(raw, project):
    copied = json.loads(json.dumps(raw))
    for item in copied.get("profiles", []):
        if isinstance(item, dict):
            item["project"] = project
    return copied


def _with_config(path, action):
    previous = os.environ.get("RESOFT_DBX_CONFIG")
    os.environ["RESOFT_DBX_CONFIG"] = str(Path(path).resolve())
    try:
        return action()
    finally:
        if previous is None:
            os.environ.pop("RESOFT_DBX_CONFIG", None)
        else:
            os.environ["RESOFT_DBX_CONFIG"] = previous


def _sandbox_drill(folder, raw, profile_id):
    service = workbench.Workbench(Path(folder) / "sandbox", seed_examples=False)
    try:
        live = service.new_project("现场接入验收")["id"]
        cfg_path = Path(folder) / "sandbox-views.json"
        cfg_path.write_text(
            json.dumps(_rewrite_project(raw, live), ensure_ascii=False),
            encoding="utf-8",
        )
        return _with_config(cfg_path, lambda: drill(service, live, profile_id))
    finally:
        service.workers.shutdown()


def accept(project, output, config=None, binary=None):
    checks = []
    doctor_report = doctor(binary)
    _record_check(checks, "install", True, doctor_report["nextStep"])
    mode = "sqlite-snapshot"
    drill_report = None
    with tempfile.TemporaryDirectory(prefix="rp-dbx-onsite-") as folder:
        root = Path(folder)
        if config:
            raw = _read_config(config)
            engines = _engines(raw)
            if "dbx" in engines and not doctor_report["available"]:
                raise ValueError(doctor_report["reason"])
            profiles = cx.validate(raw, project)
            if not profiles:
                raise ValueError("没有找到指定项目的数据源授权")
            if "dbx" in engines:
                cx.check_registration(config, project)
                mode = "dbx"
                _record_check(
                    checks,
                    "schema",
                    True,
                    "已核对接线配置和授权视图结构，未读取业务明细",
                )
                drill_report = _sandbox_drill(root, raw, profiles[0]["id"])
            else:
                mode = "sqlite-snapshot"
                drill_report = _sandbox_drill(root, raw, profiles[0]["id"])
        else:
            snapshot = root / "snapshot.sqlite3"
            with closing(sqlite3.connect(snapshot)) as db:
                mart_fixture.populate(db)
            raw = sample_sqlite(project, snapshot)
            drill_report = _sandbox_drill(root, raw, "bank")
            _record_check(
                checks,
                "fallback",
                True,
                "未提供现场配置，已在只读 SQLite 快照上完成找表、汇总和单笔追查。"
                + FALLBACK,
            )
        if drill_report:
            checks.extend(drill_report["checks"])
    record = dict(
        kit="dbx-onsite",
        project=project,
        mode=mode,
        dbxAvailable=doctor_report["available"],
        readonly=True,
        storesPlaintextSecrets=False,
        checks=checks,
        result="通过" if all(item["ok"] for item in checks) else "未通过",
    )
    if output:
        _write_new(output, record)
        record["output"] = output
    return record


def command(args):
    if args.doctor:
        if args.sample or args.accept or args.output or args.project or args.config:
            raise ValueError("安装检查只接受 --doctor 和可选的 --binary")
        return doctor(args.binary)
    if args.sample:
        if args.accept or args.config or args.binary:
            raise ValueError("生成样例只接受 --sample 目录和 --project")
        if not args.project:
            raise ValueError("生成样例须指定 --project")
        return write_samples(args.sample, args.project)
    if args.accept:
        if not args.project or not args.output:
            raise ValueError("验收须指定 --project 和 --output")
        return accept(args.project, args.output, args.config, args.binary)
    raise ValueError("请指定 --doctor、--sample 或 --accept")


def main():
    parser = argparse.ArgumentParser(
        description="检查 dbx 安装、生成只读配置样例，并写出不含凭证明文的验收记录。"
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--doctor", action="store_true", help="检查 dbx 是否可用，并给出无 dbx 时的退回路径")
    mode.add_argument("--sample", metavar="DIR", help="在空目录生成合成快照和只读配置样例")
    mode.add_argument("--accept", action="store_true", help="执行连通性自检并写出验收记录")
    parser.add_argument("--binary", help="原生 dbx 可执行文件绝对路径")
    parser.add_argument("--project", help="项目编号")
    parser.add_argument("--config", help="已审核的只读配置绝对路径")
    parser.add_argument("--output", help="新验收记录，不覆盖已有文件")
    try:
        print(json.dumps(command(parser.parse_args()), ensure_ascii=False, indent=2))
    except FileExistsError:
        parser.error("输出文件已存在，请另选路径")
    except (OSError, TypeError, RuntimeError):
        parser.error("无法完成本地检查，请核对路径、权限和只读配置")
    except ValueError as exc:
        parser.error(str(exc)[:260])


if __name__ == "__main__":
    main()
