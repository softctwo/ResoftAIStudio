"""Check a RegPilot ZIP offline without extracting or executing any member."""

from __future__ import annotations
import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path, PurePosixPath


def verify(path):
    with zipfile.ZipFile(path) as bundle:
        names = bundle.namelist()
        if (
            len(names) != len(set(names))
            or len(names) > 220
            or "manifest.json" not in names
            or bundle.getinfo("manifest.json").file_size > 1000000
        ):
            raise ValueError("文件列表或校验清单异常")
        manifest = json.loads(bundle.read("manifest.json"))
        if manifest["format"] not in ("regpilot.handover.v1", "regpilot.dossier.v1") or manifest[
            "scope"
        ] not in ("client", "internal"):
            raise ValueError("不支持的交付包格式")
        required = {"01_核对报告.docx", "02_验收清单.xlsx", "manifest.json"}
        if manifest["format"] == "regpilot.dossier.v1":
            required = {"01_项目交接单.docx", "02_交接范围.xlsx", "manifest.json"}
            if manifest["scope"] == "internal":
                required.update({"底稿/清单快照.json", "底稿/复核日志.json"})
        if not required.issubset(names) or (manifest["scope"] == "client" and set(names) != required):
            raise ValueError("文件范围与交付类型不符")
        if len(manifest["files"]) != len(names) - 1:
            raise ValueError("清单与包内文件数不符")
        listed = set()
        for entry in manifest["files"]:
            name = entry["name"]
            if (
                name in listed
                or name == "manifest.json"
                or name not in names
                or "\\" in name
                or PurePosixPath(name).is_absolute()
                or ".." in PurePosixPath(name).parts
            ):
                raise ValueError("成员名无效或重复")
            listed.add(name)
            if bundle.getinfo(name).file_size != entry["bytes"] or entry["bytes"] > 20 * 1024**3:
                raise ValueError("文件大小与清单不符或超过校验上限")
            digest = hashlib.sha256()
            with bundle.open(name) as member:
                for chunk in iter(lambda: member.read(1 << 20), b""):
                    digest.update(chunk)
            if digest.hexdigest() != entry["sha256"]:
                raise ValueError("成员摘要与清单不符")
    return manifest


def main():
    parser = argparse.ArgumentParser(description="核对交付包文件完整性。摘要不代替可信签名。")
    parser.add_argument("package", type=Path)
    try:
        m = verify(parser.parse_args().package)
    except (OSError, RuntimeError, KeyError, TypeError, ValueError, zipfile.BadZipFile, EOFError) as exc:
        print("交付包校验失败", type(exc).__name__, file=sys.stderr)
        return 1
    print(
        "校验一致 ·", len(m["files"]), "个文件 ·", {"client": "客户摘要", "internal": "内部底稿"}[m["scope"]]
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
