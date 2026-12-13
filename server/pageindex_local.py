"""Run the pinned Flash reader out of process using only locally verified distributions."""

from __future__ import annotations
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import threading
from zipfile import ZipFile, BadZipFile

from .pageindex_lock import VERSION, WHEELS

HERE = Path(__file__).resolve().parent
SLOTS = threading.BoundedSemaphore(2)


def abi():
    if sys.implementation.name != "cpython" or "t" in getattr(sys, "abiflags", ""):
        return ""
    machine = platform.machine().lower()
    if machine in ("amd64", "x86_64"):
        arch = "x64"
    elif machine in ("aarch64", "arm64"):
        arch = "arm"
    else:
        return ""
    if sys.platform == "win32" and arch == "x64":
        return "windows"
    if sys.platform == "darwin" and int(platform.mac_ver()[0].partition(".")[0] or 0) >= 13:
        return "mac_" + arch
    if sys.platform.startswith("linux") and platform.libc_ver()[0] == "glibc":
        return "linux_" + arch
    return ""


def wheels():
    target = abi()
    version = target + str(sys.version_info.major) + str(sys.version_info.minor)
    if not target or version not in WHEELS:
        return {}
    expected = WHEELS["base"] | WHEELS[target] | WHEELS[version]
    root = HERE.parent / "index-wheels"
    if not root.is_dir():
        root = HERE.parent / ".data" / "index-wheels"
    paths = {root / name: digest for name, digest in expected.items()}
    return paths if all(p.is_file() and not p.is_symlink() for p in paths) else {}


def status():
    return dict(ready=bool(wheels()), version=VERSION)


def unpack(paths, folder):
    for p, digest in paths.items():
        raw = p.read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("PageIndex 依赖摘要不匹配，请重新校验安装包")
        with ZipFile(io.BytesIO(raw)) as archive:
            for item in archive.infolist():
                if item.is_dir():
                    continue
                dest = folder / item.filename
                if not dest.resolve().is_relative_to(folder.resolve()) or "\\" in item.filename:
                    raise ValueError("PageIndex 依赖路径无效")
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(archive.read(item))


def flash(data):
    if not data.startswith(b"%PDF-") or len(data) > 16 << 20:
        raise ValueError("请上传 16 MiB 以内的有效 PDF 文件")
    paths = wheels()
    if not paths:
        raise ValueError("未安装适配此平台的 PageIndex 离线组件，请在客户端提取页文")
    if not SLOTS.acquire(timeout=2):
        raise ValueError("两份 PDF 正在建索引，请稍后重试")
    try:
        with tempfile.TemporaryDirectory(prefix="regpilot-pageindex-") as d:
            unpack(paths, Path(d) / "deps")
            env = {
                k: os.environ[k] for k in ("SystemRoot", "WINDIR", "COMSPEC", "SYSTEMROOT") if k in os.environ
            }
            env.update(
                HOME=d,
                TEMP=d,
                TMP=d,
                TMPDIR=d,
                USERPROFILE=d,
                LITELLM_LOCAL_MODEL_COST_MAP="True",
                PYTHON_DOTENV_DISABLED="1",
            )
            result = subprocess.run(
                [sys.executable, "-I", "-S", "-B", "-X", "utf8", str(HERE / "pageindex_worker.py")],
                input=data,
                cwd=d,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=125,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if result.returncode != 0 or len(result.stdout) > 20 << 20:
                raise ValueError("本机 PDF 解析失败，请核实文件、取消加密或使用客户端提取页文")
            value = json.loads(result.stdout)
            if "error" in value:
                raise ValueError(value["error"])
            return value
    except subprocess.TimeoutExpired:
        raise ValueError("PDF 建树超时，请将文件按章节分册") from None
    except (OSError, BadZipFile, json.JSONDecodeError):
        raise ValueError("PDF 索引程序无法读取依赖或文档，请检查安装包") from None
    finally:
        SLOTS.release()
