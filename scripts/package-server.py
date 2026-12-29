"""Build a relocatable service with compiled UI, samples and verified model files."""

from pathlib import Path
import hashlib
import os
import runpy
import re
import json
import zipfile
from tempfile import TemporaryDirectory

root = Path(__file__).resolve().parents[1]
model = Path(".data/models")
manifest = model / "manifests/registry.ollama.ai/library/qwen3/0.6b"
release = root / "release"
release.mkdir(exist_ok=True)
output = release / "RegPilot-Server.zip"
prefix = "RegPilot-Server/"


def check(path, expected):
    digest = hashlib.sha256()
    with (root / path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise ValueError(f"文件校验失败 {path}")


samples = json.loads((root / "scripts/packaged-samples.json").read_text(encoding="utf-8"))
if len(samples) != len(set(samples)) or any(
    not re.fullmatch(r"docs/[A-Za-z0-9-]+\.zip", item) or not (root / item).is_file() for item in samples
):
    raise ValueError("离线演练包清单存在重复、路径不合规或文件缺失")


with TemporaryDirectory(dir=release) as temp:
    staged = Path(temp) / "server.zip"
    with zipfile.ZipFile(staged, "w", compression=zipfile.ZIP_DEFLATED) as out:
        for pattern in (
            "server/*.py",
            "server/cross_packs/*.json",
            "server/wire_specs/*.json",
            "server/samples/*.csv",
            "server/samples/*.md",
            "server/samples/*.txt",
            "dist/index.html",
            "dist/references.html",
            "dist/*.png",
            "dist/*.svg",
            "dist/assets/*.css",
            "dist/assets/*.js",
            "dist/pdfjs/*.*",
            "dist/pdfjs/*/*",
            "docs/*.md",
            "docs/*.xlsx",
            *samples,
            "docs/*.png",
            "README.md",
            "LICENSE",
            "NOTICE",
            "dist/RegPilot-LICENSE.txt",
            "manuals/*.md",
            "manuals/*.docx",
            "manuals/*.pdf",
            "manuals/01-acceptance.xlsx",
            "docs/readme/*.png",
            "manuals/screens/*.png",
            "desktop/README.md",
            "desktop/vault.cjs",
            "scripts/manual-snapshot.json",
            "scripts/fetch-model.py",
            "scripts/fetch-models.py",
            "scripts/fetch-pageindex.py",
            "scripts/verify-delivery.py",
            "scripts/bench-batch.py",
            "scripts/bench-dictionary.py",
            "scripts/bench-quality.py",
            "scripts/bench-cross.py",
            "scripts/bench-issues.py",
            "scripts/loan_scope.py",
            "scripts/mapping_preflight.py",
            "scripts/mapping_lab/*.py",
            "scripts/scenario_lab/*.py",
            "scripts/mapping_lab/review.html",
        ):
            for path in sorted(root.glob(pattern)):
                if path.parent == root / "server" and path.name.startswith("test_"):
                    continue
                if path.is_symlink() or not path.is_file():
                    raise ValueError(f"无效文件 {path.name}")
                out.write(path, prefix + str(path.relative_to(root)))
        if not {
            prefix + "dist/" + name
            for name in (
                "index.html",
                "references.html",
                "RegPilot-LICENSE.txt",
                "pdfjs/pdf.worker.js",
                "pdfjs/cmaps/UniGB-UCS2-H.bcmap",
            )
        } <= set(out.namelist()):
            raise ValueError("请先运行 npm run build")
        stage = runpy.run_path(str(root / "scripts/fetch-pageindex.py"))["stage"]
        for path in stage("all", download=os.getenv("RESOFT_INDEX_OFFLINE") != "1"):
            out.write(path, prefix + "index-wheels/" + path.name, compress_type=zipfile.ZIP_STORED)
        if (root / manifest).is_file():
            check(
                manifest,
                "7df6b6e09427a769808717c0a93cadc4ae99ed4eb8bf5ca557c90846becea435",
            )
            meta = json.loads((root / manifest).read_text())
            for item in [meta["config"], *meta["layers"]]:
                digest = item["digest"].removeprefix("sha256:")
                part = model / "blobs" / ("sha256-" + digest)
                check(part, digest)
                out.write(root / part, prefix + str(part), compress_type=zipfile.ZIP_STORED)
                if item["mediaType"].endswith(".license"):
                    out.write(root / part, prefix + "Qwen3-LICENSE.txt")
            out.write(root / manifest, prefix + str(manifest))
        catalog = runpy.run_path(str(root / "server/model_catalog.py"))["CATALOG"]
        for item in catalog["llm"]:
            gguf = root / ".data/models/llm" / item["file"]
            if gguf.is_file():
                check(gguf.relative_to(root), item["sha256"])
                out.write(gguf, prefix + str(gguf.relative_to(root)), compress_type=zipfile.ZIP_STORED)
        for kind in ("asr", "tts"):
            for item in catalog[kind]:
                folder = root / ".data/models" / kind / item["file"]
                marker = folder / (item.get("model_file") or "model.int8.onnx")
                if marker.is_file():
                    for path in sorted(folder.rglob("*")):
                        if path.is_file():
                            out.write(path, prefix + str(path.relative_to(root)), compress_type=zipfile.ZIP_STORED)
        runtime_root = root / ".data/runtimes"
        if runtime_root.is_dir():
            for path in sorted(runtime_root.rglob("*")):
                if path.is_file() and "downloads" not in path.parts:
                    out.write(path, prefix + str(path.relative_to(root)), compress_type=zipfile.ZIP_STORED)
    staged.replace(output)
print(output)
