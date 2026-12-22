"""脱敏的服务运行日志。作者：张彦龙

只记录错误类型、代码位置和对象编号。异常文字可能带有客户数据，因此从不写入日志。
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import re
import secrets
import sqlite3
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path

MAX_BYTES = 5 * 1024**2
BACKUPS = 5
ROOT = Path(__file__).resolve().parent.parent
_ID = re.compile(r"[\w-]{1,64}", re.ASCII)
_PATH = re.compile(r"/api/[A-Za-z/-]{1,60}")

_logger = logging.getLogger("regpilot.service")
_logger.setLevel(logging.INFO)
_logger.propagate = False
_logger.addHandler(logging.NullHandler())


def start(directory):
    """仅由服务入口调用。测试和离线脚本不会在数据目录中留下日志。"""
    folder = Path(directory).resolve() / "logs"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "service.log"
    path.touch(mode=0o600, exist_ok=True)
    handler = RotatingFileHandler(path, maxBytes=MAX_BYTES, backupCount=BACKUPS, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(message)s"))
    _logger.addHandler(handler)
    return handler


def stop(handler):
    _logger.removeHandler(handler)
    handler.close()


def _write(level, entry):
    now = datetime.datetime.now().astimezone().isoformat(timespec="milliseconds")
    _logger.log(level, json.dumps(dict(time=now) | entry, ensure_ascii=False))


def _frames(exc):
    result = []
    for frame in traceback.extract_tb(exc.__traceback__):
        path = Path(frame.filename)
        name = path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.name
        result.append(f"{name}:{frame.lineno} {frame.name}")
    return result[-24:]


def _describe(exc):
    entry = dict(type=type(exc).__name__, trace=_frames(exc))
    if isinstance(exc, sqlite3.Error) and getattr(exc, "sqlite_errorname", None):
        entry["reason"] = exc.sqlite_errorname
    elif isinstance(exc, OSError) and exc.errno is not None:
        entry["reason"] = os.strerror(exc.errno)
    return entry


def failure(exc, place, subject=""):
    """记录一次未预期的异常，返回可以展示给使用者的错误编号。"""
    code = "E" + secrets.token_hex(4).upper()
    chain = []
    current = exc
    while current is not None and len(chain) < 5:
        chain.append(_describe(current))
        current = current.__cause__ or current.__context__
    entry = dict(level="error", code=code, place=place, errors=chain)
    if isinstance(subject, str) and _ID.fullmatch(subject):
        entry["subject"] = subject
    _write(logging.ERROR, entry)
    return code


def explain(exc, message, place, subject=""):
    return f"{message}（错误编号 {failure(exc, place, subject)}）"


def access(method, path, status, elapsed, member=""):
    _write(
        logging.INFO,
        dict(
            level="access",
            method=method if method in ("GET", "POST") else "",
            path=path if _PATH.fullmatch(path) else "",
            status=status,
            ms=round(elapsed * 1000),
            member=member,
        ),
    )
