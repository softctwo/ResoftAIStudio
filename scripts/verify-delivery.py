"""Check a RegPilot ZIP offline without extracting or executing any member."""

from __future__ import annotations
import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path, PurePosixPath


VOLUMES = {
    "summary": "01_实施交付报告",
    "business": "02_业务需求与取数确认书",
    "quality": "03_数据质量规则覆盖报告",
    "extract": "04_数据加工与联调报告",
    "test": "05_报送数据测试与回归报告",
    "remedy": "06_数据差异与整改跟踪报告",
    "issue": "07_遗留问题与处置计划",
    "release": "08_上线与运维移交单",
}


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
        if manifest["format"] not in (
            "regpilot.handover.v1",
            "regpilot.dossier.v1",
            "regpilot.dossier.v2",
        ) or manifest["scope"] not in ("client", "internal"):
            raise ValueError("不支持的交付包格式")
        required = {"01_核对报告.docx", "02_验收清单.xlsx", "manifest.json"}
        if manifest["format"] in ("regpilot.dossier.v1", "regpilot.dossier.v2"):
            required = {"01_项目交接单.docx", "02_交接范围.xlsx", "manifest.json"}
            if manifest["scope"] == "internal":
                required.update({"底稿/清单快照.json", "底稿/复核日志.json"})
            if manifest["format"] == "regpilot.dossier.v2":
                selected = manifest.get("volumes")
                if (
                    not isinstance(selected, list)
                    or not 1 <= len(selected) <= len(VOLUMES)
                    or any(not isinstance(k, str) or k not in VOLUMES for k in selected)
                    or len(set(selected)) != len(selected)
                ):
                    raise ValueError("交付文档列表异常")
                volumes = {f"交付文档/{VOLUMES[k]}.docx" for k in selected}
                if {f for f in names if f.startswith("交付文档/")} != volumes:
                    raise ValueError("交付文档与声明范围不符")
                required.update(volumes)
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
