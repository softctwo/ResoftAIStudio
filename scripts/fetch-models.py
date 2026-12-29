"""按清单下载或导入内置模型与 CPU 运行时。不把权重写入 git。"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys
import tarfile
import zipfile
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server.model_catalog import CATALOG, find  # noqa: E402

# 作者：张彦龙

STORE = Path(os.getenv("RESOFT_MODELS_DIR") or ROOT / ".data/models")
RUNTIME = Path(os.getenv("RESOFT_RUNTIME_DIR") or ROOT / ".data/runtimes")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = Request(url, headers={"User-Agent": "RegPilot-model-fetch"})
    with urlopen(req, timeout=120) as response, tmp.open("wb") as out:
        shutil.copyfileobj(response, out)
    tmp.replace(dest)


def verify(path: Path, expected: str, label: str) -> str:
    actual = sha256(path)
    if expected and actual != expected:
        raise SystemExit(f"{label} 校验失败")
    return actual


def extract(archive: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(dest)
        return
    mode = "r:bz2" if archive.name.endswith(".bz2") else "r:gz"
    with tarfile.open(archive, mode) as tf:
        tf.extractall(dest)


def fetch_llm(item: dict) -> None:
    dest = STORE / "llm" / item["file"]
    if dest.is_file() and (not item["sha256"] or sha256(dest) == item["sha256"]):
        print("已存在", item["id"])
        return
    print("下载", item["id"])
    download(item["url"], dest)
    digest = verify(dest, item["sha256"], item["id"])
    print(item["id"], digest, dest.stat().st_size)


def fetch_archive_model(kind: str, item: dict) -> None:
    folder = STORE / kind / item["file"]
    marker = folder / (item.get("model_file") or "model.int8.onnx")
    if marker.is_file():
        print("已存在", item["id"])
        return
    archive = STORE / "downloads" / Path(item["url"]).name
    print("下载", item["id"])
    download(item["url"], archive)
    digest = verify(archive, item["sha256"], item["id"])
    print(item["id"], "archive", digest, archive.stat().st_size)
    extract(archive, STORE / kind)
    if not marker.is_file():
        # 部分压缩包多一层目录
        nested = STORE / kind / item["file"] / item["file"]
        if nested.is_dir() and not folder.exists():
            nested.rename(folder)
    if not marker.is_file():
        raise SystemExit(item["id"] + " 解压后缺少模型文件")


def fetch_runtime(item: dict) -> None:
    dest_dir = RUNTIME / ("llama" if item["kind"] == "llama" else "sherpa")
    binary = item["binary"]
    if dest_dir.exists() and any(dest_dir.rglob(binary)):
        print("已存在", item["id"])
        return
    archive = RUNTIME / "downloads" / Path(item["url"]).name
    print("下载", item["id"])
    download(item["url"], archive)
    digest = verify(archive, item["sha256"], item["id"])
    print(item["id"], "archive", digest, archive.stat().st_size)
    extract(archive, dest_dir)


def import_pack(pack: Path) -> None:
    if not pack.exists():
        raise SystemExit("模型包不存在")
    if pack.is_file():
        extract(pack, STORE / "import-staging")
        root = STORE / "import-staging"
    else:
        root = pack
    copied = 0
    for item in CATALOG["llm"]:
        src = next(root.rglob(item["file"]), None)
        if src and src.is_file():
            dest = STORE / "llm" / item["file"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            verify(dest, item["sha256"], item["id"])
            copied += 1
    for kind in ("asr", "tts"):
        for item in CATALOG[kind]:
            src = next((p for p in root.rglob(item.get("model_file") or "model.int8.onnx") if item["file"] in str(p)), None)
            if src:
                dest = STORE / kind / item["file"]
                if src.parent != dest:
                    shutil.copytree(src.parent, dest, dirs_exist_ok=True)
                copied += 1
    if not copied:
        raise SystemExit("模型包中没有可识别的清单文件")
    print("已导入", copied, "项")


def platform_id() -> str:
    if os.name == "nt":
        return "win-x64"
    if sys.platform == "darwin":
        return "macos-arm64"
    return "linux-x64"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llm", action="store_true", help="下载内置对话模型")
    parser.add_argument("--speech", action="store_true", help="下载 FunASR 与离线 TTS")
    parser.add_argument("--runtime", action="store_true", help="下载 llama.cpp 与 sherpa-onnx")
    parser.add_argument("--all", action="store_true", help="下载当前平台所需的模型和运行时")
    parser.add_argument("--id", help="只处理清单中的一项")
    parser.add_argument("--import-pack", dest="pack", help="从离线模型包导入")
    parser.add_argument("--print-hash", help="计算本地文件 SHA-256")
    args = parser.parse_args()
    if args.print_hash:
        print(sha256(Path(args.print_hash)))
        return
    if args.pack:
        import_pack(Path(args.pack))
        return
    selected = []
    if args.id:
        item = find(args.id)
        if not item:
            raise SystemExit("清单中没有该模型")
        selected = [item]
    elif args.all or not any([args.llm, args.speech, args.runtime]):
        selected = CATALOG["llm"][:1] + CATALOG["asr"][:1] + CATALOG["tts"] + [
            item for item in CATALOG["runtimes"] if item["platform"] == platform_id()
        ]
    else:
        if args.llm:
            selected.extend(CATALOG["llm"])
        if args.speech:
            selected.extend(CATALOG["asr"][:1] + CATALOG["tts"])
        if args.runtime:
            selected.extend(item for item in CATALOG["runtimes"] if item["platform"] == platform_id())
    for item in selected:
        if item in CATALOG["llm"] or item.get("family") == "Qwen3":
            fetch_llm(item)
        elif item.get("kind") in {"llama", "sherpa", "sherpa-tts"}:
            fetch_runtime(item)
        elif item in CATALOG["asr"] or item.get("engine") == "funasr-sherpa":
            fetch_archive_model("asr", item)
        else:
            fetch_archive_model("tts", item)


if __name__ == "__main__":
    main()
