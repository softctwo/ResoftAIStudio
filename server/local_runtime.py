"""发现并启动本机 llama.cpp，加载已校验的内置 GGUF 模型。"""

from __future__ import annotations

import hashlib
import os
import socket
import subprocess
import time
from pathlib import Path

from . import model_catalog, runtime

# 作者：张彦龙

_PROC = None
_PORT = None
_MODEL = None
_HASH = {}


def models_dir() -> Path:
    return Path(os.getenv("RESOFT_MODELS_DIR") or runtime.ROOT / ".data/models")


def runtime_dir() -> Path:
    return Path(os.getenv("RESOFT_RUNTIME_DIR") or runtime.ROOT / ".data/runtimes")


def installed_llm() -> dict | None:
    preferred = os.getenv("RESOFT_BUILTIN_MODEL", "").strip()
    catalog = model_catalog.items("llm")
    order = catalog
    if preferred:
        order = [item for item in catalog if item["id"] == preferred] + [
            item for item in catalog if item["id"] != preferred
        ]
    for item in order:
        path = models_dir() / "llm" / item["file"]
        if path.is_file() and _matches(path, item):
            return item | {"path": str(path)}
    return None


def llama_binary() -> Path | None:
    env = os.getenv("RESOFT_LLAMA_SERVER")
    if env and Path(env).is_file():
        return Path(env)
    names = ["llama-server.exe", "llama-server"]
    roots = [runtime_dir() / "llama", runtime_dir()]
    for root in roots:
        if not root.exists():
            continue
        for name in names:
            direct = root / name
            if direct.is_file():
                return direct
            for found in root.rglob(name):
                if found.is_file():
                    return found
    which = __import__("shutil").which("llama-server")
    return Path(which) if which else None


def status() -> dict:
    model = installed_llm()
    binary = llama_binary()
    if model and binary:
        return {
            "available": True,
            "model": model["id"],
            "reason": "",
            "engine": "llama.cpp",
            "binary": True,
        }
    if model and not binary:
        return {
            "available": False,
            "model": model["id"],
            "reason": "已安装模型文件，但未找到 llama.cpp 运行时",
            "engine": "llama.cpp",
            "binary": False,
        }
    return {
        "available": False,
        "model": "",
        "reason": "未安装内置 GGUF 模型",
        "engine": "llama.cpp",
        "binary": bool(binary),
    }


def as_provider() -> dict | None:
    start()
    if not _PORT or not _MODEL:
        return None
    return {
        "id": "builtin-llama",
        "label": _MODEL["name"] + " · 本机 llama.cpp",
        "protocol": "openai",
        "base_url": f"http://127.0.0.1:{_PORT}/v1",
        "model": _MODEL["id"],
        "local": True,
        "external": False,
        "headers": {},
    }


def start():
    global _PROC, _PORT, _MODEL
    if _PROC and _PROC.poll() is None and _PORT:
        return _PROC
    model = installed_llm()
    binary = llama_binary()
    if not model or not binary:
        return None
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = os.environ.copy()
    lib = str(binary.parent)
    for key in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
        env[key] = lib + (os.pathsep + env[key] if env.get(key) else "")
    proc = subprocess.Popen(
        [
            str(binary),
            "-m",
            model["path"],
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "-c",
            "4096",
            "-ngl",
            "0",
            "--no-webui",
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
    )
    deadline = time.monotonic() + 20
    while proc.poll() is None and time.monotonic() < deadline:
        if _healthy(port):
            _PROC, _PORT, _MODEL = proc, port, model
            return proc
        time.sleep(0.2)
    proc.kill()
    return None


def stop() -> None:
    global _PROC, _PORT, _MODEL
    if _PROC and _PROC.poll() is None:
        _PROC.terminate()
    _PROC = _PORT = _MODEL = None


def _healthy(port: int) -> bool:
    import http.client

    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=0.4)
    try:
        conn.request("GET", "/health")
        return conn.getresponse().status == 200
    except OSError:
        return False
    finally:
        conn.close()


def _matches(path: Path, item: dict) -> bool:
    expected = item.get("sha256") or ""
    stat = path.stat()
    if not expected:
        return stat.st_size > 0
    key = (str(path), stat.st_mtime, stat.st_size, expected)
    cached = _HASH.get(key)
    if cached is not None:
        return cached
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    ok = digest.hexdigest() == expected
    _HASH.clear()
    _HASH[key] = ok
    return ok
