"""取数工程包的版本登记、摘要核对和回退记录。

作者：张彦龙
本模块只处理已经生成的工程包或作业包，不导出 Mapping，不连接客户库，也不保存口令。
预检只核对本机登记文件；确认后切换项目内的活动版本，并留下回执。
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import time
import zipfile
from pathlib import Path

from . import deploy
from .bootstrap import install


def checked(value, limit):
    if not isinstance(value, str) or len(value) > limit or "\x00" in value:
        raise ValueError(f"请使用 {limit} 字以内的文本")
    return value.strip()


MAX_BYTES = 16 * 1024 * 1024
KINDS = {"extract": "取数工程", "job": "作业包"}
SECRET = re.compile(
    r"(?i)[\"']?(?:password|passwd|pwd)[\"']?\s*[:=]\s*[\"']?\S+"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|(?:postgres|mysql|oracle|mongodb)://\S+"
    r"|jdbc:[a-z0-9]+://"
)
SCHEMA = """
CREATE TABLE IF NOT EXISTS package_artifacts (
 project TEXT NOT NULL REFERENCES projects(id),
 version TEXT NOT NULL,
 kind TEXT NOT NULL,
 name TEXT NOT NULL,
 sha256 TEXT NOT NULL,
 bytes INTEGER NOT NULL,
 created INTEGER NOT NULL,
 actor TEXT NOT NULL,
 sample INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(project, version)
);
CREATE TABLE IF NOT EXISTS package_active (
 project TEXT PRIMARY KEY REFERENCES projects(id),
 current TEXT NOT NULL DEFAULT '',
 previous TEXT NOT NULL DEFAULT ''
);
"""


def templates():
    return {
        "package": [
            {
                "key": "version",
                "label": "工程包版本",
                "value": "1.0.0",
                "help": "使用已登记的三段式版本号。回退时忽略该版本号，改用上一版。",
            },
            {
                "key": "action",
                "label": "操作",
                "value": "发布",
                "help": "发布或回滚。只切换本项目已登记的工程包版本，不连接客户数据库。",
            },
        ]
    }


def init(db):
    install(db, SCHEMA)
    cols = {row[1] for row in db.execute("PRAGMA table_info(package_artifacts)")}
    if "sample" not in cols:
        db.execute("ALTER TABLE package_artifacts ADD COLUMN sample INTEGER NOT NULL DEFAULT 0")


def _root(service, project):
    folder = Path(service.root) / project / "package-releases"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _file(service, project, version):
    return _root(service, project) / version / "package.zip"


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _text(raw):
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError as exc:
            raise ValueError("工程包文本无法解码，已拒绝登记") from exc
    if raw.startswith(b"\xef\xbb\xbf"):
        try:
            return raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("工程包文本无法解码，已拒绝登记") from exc
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _read_member(archive, info, budget):
    try:
        with archive.open(info) as handle:
            chunks = []
            got = 0
            while True:
                piece = handle.read(65536)
                if not piece:
                    break
                got += len(piece)
                budget[0] -= len(piece)
                if got > MAX_BYTES or budget[0] < 0:
                    raise ValueError("工程包解压后超过 16 MiB，请拆分后重新登记")
                chunks.append(piece)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
        raise ValueError("工程包无法打开，请重新导出后再登记") from exc
    return b"".join(chunks)


def _synthetic(data, flagged):
    if flagged:
        return 1
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        matches = [info for info in archive.infolist() if info.filename == "MANIFEST.json"]
        if len(matches) != 1:
            return 0
        meta = json.loads(_read_member(archive, matches[0], [MAX_BYTES]))
    except (zipfile.BadZipFile, json.JSONDecodeError, UnicodeDecodeError, KeyError, ValueError):
        return 0
    return 1 if isinstance(meta, dict) and meta.get("synthetic") is True else 0


def _scan(data):
    if len(data) > MAX_BYTES:
        raise ValueError("工程包超过 16 MiB，请拆分后重新登记")
    if not data.startswith(b"PK"):
        raise ValueError("请上传 ZIP 格式的取数工程或作业包")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ValueError("工程包无法打开，请重新导出后再登记") from exc
    members = [info for info in archive.infolist() if not info.is_dir()]
    if not members:
        raise ValueError("工程包是空的，不能登记")
    if len(members) > 200:
        raise ValueError("工程包文件过多，请核对后再登记")
    names = [info.filename for info in members]
    if len(names) != len(set(names)):
        raise ValueError("工程包包含重复文件名，已拒绝登记")
    budget = [MAX_BYTES]
    for info in members:
        name = info.filename
        path = Path(name)
        if path.is_absolute() or ".." in path.parts or name.startswith("/") or "\\" in name:
            raise ValueError("工程包包含不安全路径，已拒绝登记")
        raw = _read_member(archive, info, budget)
        text = _text(raw)
        if SECRET.search(text) or SECRET.search(name):
            raise ValueError("工程包中出现口令、连接串或私钥，已拒绝登记")
    return names


def sample_bytes():
    data = io.BytesIO()
    stamp = (2026, 1, 1, 0, 0, 0)
    with zipfile.ZipFile(data, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, text in (
            ("README.md", "# 合成取数工程包\n\n本包只用于发布台账演练，不含客户数据、口令或连接串。\n"),
            ("program.txt", "SELECT 1;\n"),
            (
                "MANIFEST.json",
                json.dumps(dict(format="regpilot.package.sample.v1", synthetic=True), ensure_ascii=False),
            ),
        ):
            info = zipfile.ZipInfo(name, date_time=stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, text)
    return data.getvalue()


def inventory(service, project):
    with service.db() as db:
        init(db)
        rows = [
            dict(r)
            for r in db.execute(
                """SELECT version,kind,name,sha256,bytes,created,actor,sample
                FROM package_artifacts WHERE project=? ORDER BY created DESC, version DESC""",
                (project,),
            )
        ]
        active = db.execute(
            "SELECT current,previous FROM package_active WHERE project=?", (project,)
        ).fetchone()
    current = active["current"] if active else ""
    previous = active["previous"] if active else ""
    return dict(items=rows, current=current, previous=previous, kinds=KINDS)


def register(service, project, body, person=None):
    version = deploy._checked(body.get("version", ""), deploy.VERSION, "版本号")
    kind = checked(body.get("kind", "extract"), 12)
    if kind not in KINDS:
        raise ValueError("请选择取数工程或作业包")
    name = checked(body.get("name", "package.zip"), 80) or "package.zip"
    if "/" in name or "\\" in name:
        raise ValueError("文件名不能包含路径")
    if body.get("sample") is True:
        data = sample_bytes()
        name = "synthetic-package.zip"
    else:
        encoded = body.get("encoded")
        if not isinstance(encoded, str) or not encoded:
            raise ValueError("请上传已生成的工程包")
        try:
            data = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError) as exc:
            raise ValueError("工程包内容无法解码") from exc
    _scan(data)
    digest = _digest(data)
    sample = _synthetic(data, body.get("sample") is True)
    actor = person.name if person else checked(body.get("actor", ""), 40) or "本机用户"
    path = _file(service, project, version)
    path.parent.mkdir(parents=True, exist_ok=True)
    with service.db() as db:
        init(db)
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT sha256 FROM package_artifacts WHERE project=? AND version=?",
            (project, version),
        ).fetchone()
        if row:
            if row["sha256"] != digest:
                raise ValueError("该版本已登记且摘要不同，请使用新版本号")
            if not path.is_file() or _digest(path.read_bytes()) != digest:
                path.write_bytes(data)
            return dict(version=version, sha256=digest, existing=True)
        path.write_bytes(data)
        db.execute(
            """INSERT INTO package_artifacts(project,version,kind,name,sha256,bytes,created,actor,sample)
            VALUES(?,?,?,?,?,?,?,?,?)""",
            (project, version, kind, name, digest, len(data), int(time.time()), actor, sample),
        )
    return dict(
        version=version, sha256=digest, existing=False, kind=kind, name=name, bytes=len(data), sample=sample
    )


def _load(service, project, version):
    with service.db() as db:
        init(db)
        row = db.execute(
            "SELECT * FROM package_artifacts WHERE project=? AND version=?",
            (project, version),
        ).fetchone()
    if not row:
        raise ValueError("该版本尚未登记，请先上传工程包并核对摘要")
    path = _file(service, project, version)
    if path.is_symlink() or not path.is_file():
        raise ValueError("登记的工程包文件缺失，请重新登记")
    data = path.read_bytes()
    digest = _digest(data)
    if digest != row["sha256"] or len(data) != row["bytes"]:
        raise ValueError("工程包摘要与登记记录不符，请重新登记")
    _scan(data)
    return dict(row), data, digest


def _active(db, project):
    row = db.execute(
        "SELECT current,previous FROM package_active WHERE project=?", (project,)
    ).fetchone()
    if row:
        return row["current"], row["previous"]
    return "", ""


def run(kind, payload, context):
    if kind != "package":
        raise ValueError("未知工程包发布操作")
    service = context["service"]
    project = context["project_id"]
    action = checked(payload.get("action", "发布"), 12)
    if action not in ("发布", "回滚"):
        raise ValueError("请选择发布或回滚")
    with service.db() as db:
        init(db)
        current, previous = _active(db, project)
    if action == "回滚":
        if not previous:
            raise ValueError("当前没有可回退的工程包版本")
        version = previous
    else:
        version = deploy._checked(payload.get("version", ""), deploy.VERSION, "版本号")
    record, data, digest = _load(service, project, version)
    if context.get("proof_verified") is not True:
        reason = "该目标要求关联已通过的测试证据，请从发布中心选择"
        if context.get("confirmed"):
            raise ValueError("工程包发布已阻止，" + reason)
        return deploy._report(
            "工程包预检未通过。",
            [("执行状态", "未切换")],
            [["本地预检", "阻止", reason]],
            "package-preflight.md",
            issues=1,
            canConfirm=False,
        )
    rows = [
        ["登记版本", "通过", version],
        ["文件摘要", "通过", digest],
        ["包类型", "通过", KINDS[record["kind"]]],
        ["活动版本", "通过", current or "尚未发布"],
    ]
    preview = _digest(
        json.dumps(
            dict(project=project, version=version, sha256=digest, action=action, current=current),
            ensure_ascii=False,
            sort_keys=True,
        ).encode()
    )
    if not context.get("confirmed"):
        summary = "工程包预检通过，确认后才会切换活动版本。本次不连接客户库，也不保存口令。"
        return deploy._report(
            summary,
            [("版本", version), ("摘要", digest), ("操作", action)],
            rows,
            "package-preflight.md",
            canConfirm=True,
            previewId=preview,
            artifact=dict(sha256=digest, bytes=len(data), version=version),
        )
    if context.get("preview_id") != preview:
        raise ValueError("预检摘要已变化，请重新预检")
    with service.db() as db:
        init(db)
        now_current, now_previous = _active(db, project)
        if (now_current, now_previous) != (current, previous):
            raise ValueError("活动版本已变化，请重新预检")
        if action == "回滚":
            next_current, next_previous = previous, current
        elif current == version:
            next_current, next_previous = current, previous
        else:
            next_current, next_previous = version, current
    receipt = dict(
        version=next_current,
        sha256=digest,
        previous=next_previous,
        fromCurrent=current,
        fromPrevious=previous,
        status="registered",
        action=action,
    )
    summary = (
        f"已回退到工程包 {next_current}，摘要核对通过。"
        if action == "回滚"
        else f"已登记并启用工程包 {next_current}，摘要核对通过。"
    )
    return deploy._report(
        summary,
        [("版本", next_current), ("摘要", digest), ("上版", next_previous or "无")],
        rows + [["活动版本", "通过", next_current]],
        "package-receipt.md",
        receipt=receipt,
    )


def apply(db, project, receipt):
    init(db)
    current, previous = _active(db, project)
    expected = (receipt.get("fromCurrent", current), receipt.get("fromPrevious", previous) or "")
    if (current, previous) != expected:
        raise ValueError("活动版本已变化，请重新预检")
    db.execute(
        """INSERT INTO package_active(project,current,previous) VALUES(?,?,?)
        ON CONFLICT(project) DO UPDATE SET current=excluded.current, previous=excluded.previous""",
        (project, receipt["version"], receipt.get("previous") or ""),
    )
