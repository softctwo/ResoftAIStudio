"""把 API Key 存进操作系统密钥链。配置文件和日志只保留引用，不写明文。"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
from ctypes import wintypes

# 作者：张彦龙

SERVICE = "RegPilot.ModelHub"
_MEMORY: dict[str, str] = {}


class KeychainError(ValueError):
    pass


def available() -> dict:
    kind = _backend()
    return {"backend": kind, "ready": kind != "none"}


def put(account: str, secret: str) -> None:
    _check_account(account)
    if not isinstance(secret, str) or not secret.strip() or len(secret) > 4096:
        raise KeychainError("请提供有效的密钥")
    if any(ch in secret for ch in "\r\n\x00"):
        raise KeychainError("密钥包含无效字符")
    backend = _backend()
    if backend == "memory":
        _MEMORY[account] = secret
        return
    if backend == "macos":
        # 交互模式从标准输入读命令，避免密钥出现在进程参数里。
        command = " ".join(
            [
                "add-generic-password",
                "-U",
                "-s",
                _macos_quote(SERVICE),
                "-a",
                _macos_quote(account),
                "-w",
                _macos_quote(secret),
            ]
        )
        proc = subprocess.run(
            ["security", "-i"],
            input=(command + "\n").encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        if proc.returncode != 0:
            raise KeychainError("系统密钥链操作失败")
        return
    if backend == "linux":
        proc = subprocess.run(
            ["secret-tool", "store", "--label", SERVICE, "service", SERVICE, "account", account],
            input=secret.encode(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            check=False,
        )
        if proc.returncode != 0:
            raise KeychainError("无法写入 Linux Secret Service，请确认已登录桌面密钥环")
        return
    if backend == "windows":
        _windows_put(account, secret)
        return
    raise KeychainError("当前环境没有可用的系统密钥链，拒绝把密钥写成明文")


def get(account: str) -> str:
    _check_account(account)
    backend = _backend()
    if backend == "memory":
        secret = _MEMORY.get(account, "")
        if not secret:
            raise KeychainError("密钥链中没有该密钥")
        return secret
    if backend == "macos":
        out = _run(["security", "find-generic-password", "-s", SERVICE, "-a", account, "-w"])
        return out.strip()
    if backend == "linux":
        proc = subprocess.run(
            ["secret-tool", "lookup", "service", SERVICE, "account", account],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        secret = proc.stdout.decode().strip()
        if proc.returncode != 0 or not secret:
            raise KeychainError("密钥链中没有该密钥")
        return secret
    if backend == "windows":
        return _windows_get(account)
    raise KeychainError("当前环境没有可用的系统密钥链")


def delete(account: str) -> None:
    _check_account(account)
    backend = _backend()
    if backend == "memory":
        _MEMORY.pop(account, None)
        return
    if backend == "macos":
        subprocess.run(
            ["security", "delete-generic-password", "-s", SERVICE, "-a", account],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return
    if backend == "linux":
        subprocess.run(
            ["secret-tool", "clear", "service", SERVICE, "account", account],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return
    if backend == "windows":
        _windows_delete(account)


def redact(text: str) -> str:
    """日志和错误信息里去掉疑似密钥，避免回写明文。"""
    if not text:
        return ""
    cleaned = text
    for secret in list(_MEMORY.values()):
        if secret:
            cleaned = cleaned.replace(secret, "[密钥]")
    return cleaned


def _backend() -> str:
    forced = os.getenv("RESOFT_KEYCHAIN", "").strip().lower()
    if forced in {"memory", "macos", "linux", "windows", "none"}:
        return forced
    if sys.platform == "darwin" and shutil.which("security"):
        return "macos"
    if sys.platform.startswith("linux") and shutil.which("secret-tool"):
        return "linux"
    if os.name == "nt":
        return "windows"
    return "none"


def _check_account(account: str) -> None:
    if not isinstance(account, str) or not account.replace("-", "").replace("_", "").isalnum():
        raise KeychainError("密钥引用无效")
    if len(account) > 80:
        raise KeychainError("密钥引用无效")


def _macos_quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _run(args: list[str]) -> str:
    proc = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if proc.returncode != 0:
        raise KeychainError("系统密钥链操作失败")
    return proc.stdout.decode()


def _windows_put(account: str, secret: str) -> None:
    if not _wincred():
        raise KeychainError("请在 Windows 凭据管理器可用的桌面环境中保存密钥")
    _wincred_write(account, secret)


def _windows_get(account: str) -> str:
    if not _wincred():
        raise KeychainError("无法读取 Windows 凭据管理器")
    return _wincred_read(account)


def _windows_delete(account: str) -> None:
    if _wincred():
        _wincred_delete(account)


def _wincred():
    if os.name != "nt":
        return None
    return ctypes, wintypes


def _wincred_write(account: str, secret: str) -> None:
    loaded = _wincred()
    if not loaded:
        raise KeychainError("请在 Windows 凭据管理器可用的桌面环境中保存密钥")
    ctypes_mod, wintypes_mod = loaded
    advapi = ctypes_mod.WinDLL("advapi32", use_last_error=True)

    class CREDENTIAL(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes_mod.DWORD),
            ("Type", wintypes_mod.DWORD),
            ("TargetName", wintypes_mod.LPWSTR),
            ("Comment", wintypes_mod.LPWSTR),
            ("LastWritten", wintypes_mod.FILETIME),
            ("CredentialBlobSize", wintypes_mod.DWORD),
            ("CredentialBlob", ctypes_mod.POINTER(ctypes_mod.c_char)),
            ("Persist", wintypes_mod.DWORD),
            ("AttributeCount", wintypes_mod.DWORD),
            ("Attributes", ctypes_mod.c_void_p),
            ("TargetAlias", wintypes_mod.LPWSTR),
            ("UserName", wintypes_mod.LPWSTR),
        ]

    blob = secret.encode("utf-16-le")
    cred = CREDENTIAL()
    cred.Type = 1
    cred.TargetName = f"{SERVICE}/{account}"
    cred.CredentialBlobSize = len(blob)
    cred.CredentialBlob = ctypes_mod.cast(ctypes_mod.create_string_buffer(blob), ctypes_mod.POINTER(ctypes_mod.c_char))
    cred.Persist = 2
    cred.UserName = account
    if not advapi.CredWriteW(ctypes.byref(cred), 0):
        raise KeychainError("无法写入 Windows 凭据管理器")


def _wincred_read(account: str) -> str:
    loaded = _wincred()
    if not loaded:
        raise KeychainError("无法读取 Windows 凭据管理器")
    ctypes_mod, wintypes_mod = loaded
    advapi = ctypes_mod.WinDLL("advapi32", use_last_error=True)
    cred_ptr = ctypes_mod.c_void_p()
    if not advapi.CredReadW(f"{SERVICE}/{account}", 1, 0, ctypes.byref(cred_ptr)):
        raise KeychainError("密钥链中没有该密钥")
    try:
        class CREDENTIAL(ctypes.Structure):
            _fields_ = [
                ("Flags", wintypes_mod.DWORD),
                ("Type", wintypes_mod.DWORD),
                ("TargetName", wintypes_mod.LPWSTR),
                ("Comment", wintypes_mod.LPWSTR),
                ("LastWritten", wintypes_mod.FILETIME),
                ("CredentialBlobSize", wintypes_mod.DWORD),
                ("CredentialBlob", ctypes_mod.POINTER(ctypes_mod.c_char)),
                ("Persist", wintypes_mod.DWORD),
                ("AttributeCount", wintypes_mod.DWORD),
                ("Attributes", ctypes_mod.c_void_p),
                ("TargetAlias", wintypes_mod.LPWSTR),
                ("UserName", wintypes_mod.LPWSTR),
            ]

        cred = ctypes_mod.cast(cred_ptr, ctypes_mod.POINTER(CREDENTIAL)).contents
        raw = ctypes_mod.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
        return raw.decode("utf-16-le")
    finally:
        advapi.CredFree(cred_ptr)


def _wincred_delete(account: str) -> None:
    loaded = _wincred()
    if not loaded:
        return
    ctypes_mod, _ = loaded
    advapi = ctypes_mod.WinDLL("advapi32", use_last_error=True)
    advapi.CredDeleteW(f"{SERVICE}/{account}", 1, 0)
