"""同一目标指纹的跨实例发布锁。

作者：张彦龙
锁文件只保存作业编号、项目、别名、变更编号和目标指纹，不写入主机地址或口令。
多实例须共用同一锁目录；默认使用部署配置文件所在目录下的 release-locks。
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

try:
    import fcntl
except ImportError:
    fcntl = None
try:
    import msvcrt
except ImportError:
    msvcrt = None

from . import deploy

BUSY = "同一目标已有进行中的发布，请等待该变更结束或完成核实"


def folder():
    override = os.environ.get("RESOFT_DEPLOY_LOCK_DIR", "").strip()
    if override:
        return Path(override)
    config = os.environ.get("RESOFT_DEPLOY_CONFIG", "").strip()
    if config:
        return Path(config).expanduser().resolve().parent / "release-locks"
    data = os.environ.get("RESOFT_DATA_DIR", "").strip()
    if data:
        return Path(data) / "release-locks"
    return None


def fingerprint(alias):
    config = os.environ.get("RESOFT_DEPLOY_CONFIG", "").strip()
    if not config:
        raise ValueError("尚未设置 RESOFT_DEPLOY_CONFIG，请联系管理员配置受信任目标")
    target = json.loads(deploy._trusted_file(config).read_text("utf-8"))["targets"][alias]
    host = str(target["host"]).strip().lower()
    user = str(target["user"]).strip()
    port = target.get("port", 22)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("SSH 端口无效")
    return hashlib.sha256(json.dumps([host, port, user], separators=(",", ":")).encode()).hexdigest()


def _path(alias):
    root = folder()
    if root is None:
        raise ValueError("尚未配置发布锁目录，无法确认同一目标是否已有进行中的发布")
    return root, root / (fingerprint(alias) + ".lock")


@contextmanager
def _guard(path):
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        os.chmod(path, 0o600)
        if os.fstat(fd).st_size < 1:
            os.write(fd, b"{}")
        os.lseek(fd, 0, os.SEEK_SET)
        if os.name == "nt":
            if msvcrt is None:
                raise ValueError("当前环境无法锁定发布目标")
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        else:
            if fcntl is None:
                raise ValueError("当前环境无法锁定发布目标")
            fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            yield fd
        finally:
            if os.name == "nt" and msvcrt is not None:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            elif fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def _read(fd):
    os.lseek(fd, 0, os.SEEK_SET)
    raw = os.read(fd, 4096).decode("utf-8", "replace").strip() or "{}"
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _write(fd, payload):
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    os.lseek(fd, 0, os.SEEK_SET)
    os.ftruncate(fd, 0)
    os.write(fd, raw)
    os.fsync(fd)


def holder(alias):
    root = folder()
    if root is None:
        return {}
    path = root / (fingerprint(alias) + ".lock")
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8") or "{}")
    except (OSError, json.JSONDecodeError):
        return {"job": "unknown"}
    return data if isinstance(data, dict) and data.get("job") else {}


def acquire(alias, job, project, change):
    root, path = _path(alias)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    mark = fingerprint(alias)
    with _guard(path) as fd:
        current = _read(fd)
        held = current.get("job")
        if held and held != job:
            raise ValueError(BUSY)
        _write(
            fd,
            dict(
                job=job,
                project=project,
                alias=alias,
                change=change or "",
                fingerprint=mark,
                started=int(time.time()),
                pid=os.getpid(),
            ),
        )
    return mark


def release(alias, job):
    root = folder()
    if root is None:
        return
    try:
        path = root / (fingerprint(alias) + ".lock")
    except (KeyError, ValueError, OSError):
        return
    if not path.is_file():
        return
    with _guard(path) as fd:
        current = _read(fd)
        if current.get("job") in ("", None, job):
            _write(fd, {})


def require_holder(alias, job):
    current = holder(alias)
    if current.get("job") != job:
        raise ValueError(BUSY)
