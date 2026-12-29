"""报文签章和加密密钥只保存在本机，不入库、不入日志。作者：张彦龙。"""

from __future__ import annotations

import hashlib
import json
import os
import re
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

from . import keychain, wire_crypto
from .workbench import checked

_ID = re.compile(r"[A-Za-z0-9._-]{1,40}")


def _account(project, key_id):
    project = checked(project, 50)
    key_id = checked(key_id, 40)
    if not _ID.fullmatch(key_id):
        raise ValueError("密钥编号只能包含字母、数字、点、下划线和短横")
    # 密钥链账户只接受字母数字和下划线，项目号与密钥编号做摘要后再引用。
    digest = hashlib.sha256(f"{project}:{key_id}".encode("utf-8")).hexdigest()[:40]
    return "wire" + digest


def _folder(service):
    folder = Path(service.root) / "wire-keys"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(folder, 0o700)
    return folder


def _index_path(service):
    return _folder(service) / "index.json"


@contextmanager
def _locked(service):
    path = _folder(service) / "index.lock"
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        os.chmod(path, 0o600)
        if os.fstat(fd).st_size < 1:
            os.write(fd, b"0")
        os.lseek(fd, 0, os.SEEK_SET)
        if os.name == "nt":
            if msvcrt is None:
                raise ValueError("当前环境无法锁定本机密钥索引")
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        else:
            if fcntl is None:
                raise ValueError("当前环境无法锁定本机密钥索引")
            fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt" and msvcrt is not None:
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            elif fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def _read_index(service):
    path = _index_path(service)
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _write_index(service, data):
    path = _index_path(service)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)
    os.chmod(path, 0o600)


def _secret_path(service, account):
    return _folder(service) / (account + ".key")


def _store_secret(service, account, secret_hex):
    backend = keychain.available()
    if backend.get("ready"):
        try:
            keychain.put(account, secret_hex)
            return "keychain"
        except keychain.KeychainError:
            pass
    path = _secret_path(service, account)
    path.write_text(secret_hex, encoding="ascii")
    os.chmod(path, 0o600)
    return "file"


def _load_secret(service, account):
    backend = keychain.available()
    if backend.get("ready"):
        try:
            return keychain.get(account)
        except keychain.KeychainError:
            pass
    path = _secret_path(service, account)
    if not path.is_file():
        raise ValueError("本机没有该密钥")
    return path.read_text(encoding="ascii").strip()


def list_keys(service, project):
    project = checked(project, 50)
    items = []
    for item in _read_index(service).get(project, []):
        items.append({k: item[k] for k in ("id", "kind", "alg", "public") if k in item})
    return dict(items=items, backend=keychain.available())


def create_key(service, project, key_id, kind):
    project = checked(project, 50)
    key_id = checked(key_id, 40)
    kind = checked(kind, 16)
    account = _account(project, key_id)
    with _locked(service):
        index = _read_index(service)
        existing = index.setdefault(project, [])
        if any(item["id"] == key_id for item in existing):
            raise ValueError("该密钥编号已存在")
        if kind == "sm2":
            private = wire_crypto.generate_sm2_private()
            public = wire_crypto.sm2_public(private).hex()
            record = dict(id=key_id, kind="sm2", alg="SM2", public=public)
            secret = private.hex()
        elif kind == "sm4":
            secret = os.urandom(16).hex()
            record = dict(id=key_id, kind="sm4", alg="SM4", public="")
        else:
            raise ValueError("只能生成本机 SM2 或 SM4 密钥")
        where = _store_secret(service, account, secret)
        record["store"] = where
        existing.append(record)
        _write_index(service, index)
        return {k: record[k] for k in ("id", "kind", "alg", "public")}


def load_private(service, project, key_id, kind):
    account = _account(project, key_id)
    index = _read_index(service)
    record = next((item for item in index.get(project, []) if item["id"] == key_id), None)
    if not record or record["kind"] != kind:
        raise ValueError("请选择本机已保存的" + ("SM2" if kind == "sm2" else "SM4") + "密钥")
    secret = bytes.fromhex(_load_secret(service, account))
    return secret, record


def public_record(service, project, key_id):
    index = _read_index(service)
    record = next((item for item in index.get(checked(project, 50), []) if item["id"] == key_id), None)
    if not record:
        raise ValueError("请选择本机已保存的密钥")
    return {k: record[k] for k in ("id", "kind", "alg", "public") if k in record}
