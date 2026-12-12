"""Canonical, allowlisted, non-executable knowledge exchange packets. No project files or records."""

from __future__ import annotations

import base64
import binascii
import csv
import hashlib
import hmac
import io
import json
import os
from pathlib import Path
import re
import stat
import unicodedata

from . import knowledge
from .analysis_tools import _table
from .workbench import checked

FORMAT = "regpilot.library.v1"
MAX_BYTES = 2 * 1024 * 1024
MAX_ITEMS = 32
FIELDS = ("kind", "title", "area", "context", "solution", "acceptance", "rules")
TEST_COLUMNS = ("id", "field", "check", "arg", "message", "severity", "reference")
HASH = re.compile("[0-9a-f]{64}")


def _canonical(data):
    return json.dumps(
        data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def digest(data):
    return hashlib.sha256(_canonical(data)).hexdigest()


def identity(local_id):
    # A stable, opaque identifier for comparing versions. Never a project, task or ticket ID.
    return digest(["knowledge", local_id])


def _key():
    location = os.environ.get("RESOFT_LIBRARY_KEY_FILE", "").strip()
    if not location:
        return None
    path = Path(location)
    try:
        mode = path.lstat().st_mode
        if not path.is_absolute() or not stat.S_ISREG(mode) or (os.name == "posix" and mode & 0o077):
            raise ValueError("交换密钥须使用绝对路径下仅服务账号可读的普通文件")
        with path.open("rb") as f:
            data = f.read(33)
    except OSError:
        raise ValueError("无法读取交换密钥文件，请联系管理员") from None
    if len(data) != 32:
        raise ValueError("交换密钥文件必须是 32 字节随机二进制数据")
    return data


def _rules(text):
    rows = _table(text, "测试规则", TEST_COLUMNS[:5], 48)
    unknown = set(rows[0]) - set(TEST_COLUMNS)
    if unknown:
        raise ValueError("规则含不允许交换的扩展列。请在来源项目清理后重新复核")
    keys = [k for k in TEST_COLUMNS if k in rows[0]]
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(keys)
    for row in rows:
        writer.writerow(row[k] for k in keys)
    return out.getvalue().strip()


def _safe_text(s):
    # Prevent invisible overrides and controls from concealing text in the review view.
    return not any(unicodedata.category(c) in {"Cf", "Cc", "Cs"} and c not in "\t\r\n" for c in s)


def fields(data):
    out = {k: checked(data.get(k, ""), knowledge.LIMITS[k]) for k in FIELDS}
    if not all(_safe_text(v) for v in out.values()):
        raise ValueError("知识正文含隐藏的控制字符，请清理后重试")
    out["rules"] = _rules(out["rules"]) if out["kind"] == "测试规则" else ""
    return out


def draft(db, project, entry):
    data = fields(entry)
    record = data | dict(
        confirmed=True,
        status="待评估" if data["kind"] == "产品需求" else "已发布",
        release="",
    )
    knowledge.validate(db, project, record)
    return record


def pack(items):
    if not 1 <= len(items) <= MAX_ITEMS:
        raise ValueError("一次请选择 1 到 32 条知识")
    key = _key()
    root = dict(format=FORMAT, items=items)
    raw = _canonical(root)
    checksum = hashlib.sha256(raw).hexdigest()
    mac = hmac.new(key, raw, hashlib.sha256).hexdigest() if key else ""
    packet = _canonical(root | dict(digest=checksum, mac=mac))
    if len(packet) > MAX_BYTES:
        raise ValueError("知识包超过 2 MiB，请减少条目后分批导出")
    return packet, checksum, bool(key)


def _unique(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError("交换文件字段重复")
        obj[k] = v
    return obj


def parse(encoded):
    try:
        blob = base64.b64decode(checked(encoded, MAX_BYTES * 2), validate=True)
        if len(blob) > MAX_BYTES:
            raise ValueError("知识包超过 2 MiB")
        packet = json.loads(blob.decode("utf8"), object_pairs_hook=_unique)
        if (
            not isinstance(packet, dict)
            or packet.keys() != {"format", "items", "digest", "mac"}
            or packet["format"] != FORMAT
        ):
            raise ValueError("非本系统支持的知识包格式")
        if blob != _canonical(packet):
            raise ValueError("知识包编码已改变，请使用未修改的原始文件")
    except (binascii.Error, UnicodeError, RecursionError, json.JSONDecodeError):
        raise ValueError("文件损坏或格式错误，请重新选择知识包") from None
    items = packet["items"]
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_ITEMS:
        raise ValueError("知识包应包含 1 到 32 条知识")
    checksum = checked(packet["digest"], 64)
    mac = checked(packet["mac"], 64)
    raw = _canonical(dict(format=FORMAT, items=items))
    if not HASH.fullmatch(checksum) or not hmac.compare_digest(checksum, hashlib.sha256(raw).hexdigest()):
        raise ValueError("内容摘要不一致，请重新获取知识包")
    key = _key()
    if key:
        if not HASH.fullmatch(mac) or not hmac.compare_digest(
            mac, hmac.new(key, raw, hashlib.sha256).hexdigest()
        ):
            raise ValueError("组织校验未通过，当前服务只接收同一密钥认证的知识包")
    elif mac:
        raise ValueError("知识包带有组织校验，当前服务尚未配置对应的共享密钥")
    seen = set()
    for v in items:
        if not isinstance(v, dict) or v.keys() != {"origin", "revision", "entry"}:
            raise ValueError("知识包条目字段不符合格式")
        origin = checked(v["origin"], 64)
        if not HASH.fullmatch(origin) or origin in seen:
            raise ValueError("条目标识无效或重复")
        seen.add(origin)
        rev = v["revision"]
        if type(rev) is not int or not 1 <= rev <= 2147483647:
            raise ValueError("来源版本无效")
        incoming = v["entry"]
        if not isinstance(incoming, dict) or incoming.keys() != set(FIELDS) or fields(incoming) != incoming:
            raise ValueError("发现额外字段或未规范的知识正文，已拒绝整个知识包")
    return items, checksum, bool(key)
