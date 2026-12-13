"""Acquire and verify the exact PageIndex Flash wheel set. No document or project state is read."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time
import urllib.request
from urllib.error import URLError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from server.pageindex_lock import WHEELS, VERSION  # noqa: E402

CACHE = ROOT / ".data" / "index-wheels"


def expected(target):
    groups = {"mac": ("mac_",), "windows": ("windows",), "all": ("",), "linux": ("linux_",)}[target]
    return {k: v for g, ws in WHEELS.items() if g == "base" or g.startswith(groups) for k, v in ws.items()}


def read(url, limit):
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=45) as response:
                data = response.read(limit + 1)
                if len(data) > limit:
                    raise ValueError("依赖文件过大")
                return data
        except (URLError, TimeoutError, OSError):
            if attempt == 2:
                raise
            time.sleep(0.4)


def fetch(item):
    name, digest = item
    archive = CACHE / name
    if (
        archive.is_file()
        and not archive.is_symlink()
        and hashlib.sha256(archive.read_bytes()).hexdigest() == digest
    ):
        return
    package, version = name.split("-")[:2]
    info = json.loads(read(f"https://pypi.org/pypi/{package}/{version}/json", 8 << 20))
    item = next(
        (
            i
            for i in info["urls"]
            if i["filename"] == name and i["digests"]["sha256"] == digest and not i["yanked"]
        ),
        None,
    )
    if not item or not item["url"].startswith("https://files.pythonhosted.org/packages/"):
        raise ValueError("PyPI 未提供已锁定的发行文件 " + name)
    raw = read(item["url"], 16 << 20)
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("依赖文件摘要不符 " + name)
    with tempfile.TemporaryDirectory(dir=CACHE) as d:
        p = Path(d) / name
        p.write_bytes(raw)
        p.replace(archive)


def stage(target, destination=None, download=False):
    needed = expected(target)
    if download:
        CACHE.mkdir(parents=True, exist_ok=True)
        with ThreadPoolExecutor(5) as pool:
            list(pool.map(fetch, needed.items()))
    paths = []
    for name, digest in needed.items():
        archive = CACHE / name
        if (
            archive.is_symlink()
            or not archive.is_file()
            or hashlib.sha256(archive.read_bytes()).hexdigest() != digest
        ):
            raise ValueError("请先运行 scripts/fetch-pageindex.py，请勿修改已校验依赖 " + name)
        paths.append(archive)
    if destination:
        destination.mkdir(parents=True, exist_ok=True)
        for p in paths:
            shutil.copyfile(p, destination / p.name)
    return paths


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", choices=["mac", "windows", "linux", "all"], default="all")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--stage", type=Path)
    args = parser.parse_args()
    files = stage(args.target, args.stage, not args.offline)
    print(f"PageIndex Flash {VERSION} · {args.target} · 已校验 {len(files)} 个离线依赖文件")
