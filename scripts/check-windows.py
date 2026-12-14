"""Validate both archives anywhere. On Windows also exercise the real packaged app."""

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile
from index_check import exercise_index, verify_wheels

ROOT = Path(__file__).resolve().parents[1]
CHUNK = 1 << 20


def sha(stream):
    value = hashlib.sha256()
    for part in iter(lambda: stream.read(CHUNK), b""):
        value.update(part)
    return value.hexdigest()


def check(path, with_model):
    second = path.with_suffix(".zip.sha256").read_text(encoding="ascii").strip()
    with path.open("rb") as archive:
        if second != sha(archive) + "  " + path.name:
            raise ValueError("压缩包摘要不一致")
    with ZipFile(path) as z:
        index = z.read("RegPilot/SHA256SUMS.txt").decode("utf-8").splitlines()
        entries = {}
        for line in index:
            digest, rel = line.split("  ", 1)
            if not re.fullmatch("[0-9a-f]{64}", digest) or rel in entries:
                raise ValueError("清单格式有误")
            entries[rel] = digest
        names = z.namelist()
        if set(names) != {"RegPilot/SHA256SUMS.txt", *("RegPilot/" + p for p in entries)} or len(
            set(n.casefold() for n in names)
        ) != len(names):
            raise ValueError("目录与清单不一致")
        for rel, digest in entries.items():
            components = rel.split("/")
            if (
                "\\" in rel
                or ":" in rel
                or PurePosixPath(rel).is_absolute()
                or any(s in ("", ".", "..") or s.rstrip(" .") != s for s in components)
            ):
                raise ValueError("压缩包路径不安全")
            if (
                any(s in components for s in (".env", ".git", ".data", "node_modules", "__pycache__"))
                or rel.endswith((".sqlite3", ".rpvault", ".pyc", "default_app.asar", "test.cjs"))
                or rel.startswith("resources/app/server/test_")
            ):
                raise ValueError("压缩包包含非发行文件")
            with z.open("RegPilot/" + rel) as source:
                if sha(source) != digest:
                    raise ValueError("文件摘要不一致 " + rel)
        required = {
            "RegPilot.exe",
            "LICENSE",
            "LICENSES.chromium.html",
            "使用说明.txt",
            "locales/zh-CN.pak",
            "resources/python/python.exe",
            "resources/python/python314.zip",
            "resources/python/LICENSE.txt",
            "resources/python/python314._pth",
            "resources/python/_sqlite3.pyd",
            "resources/python/sqlite3.dll",
            "resources/app/desktop/hub.html",
            "resources/app/desktop/main.cjs",
            "resources/app/desktop/vault.cjs",
            "resources/app/LICENSE",
            "resources/app/NOTICE",
            "resources/app/dist/RegPilot-LICENSE.txt",
            "resources/app/dist/index.html",
            "resources/app/dist/references.html",
            "resources/app/desktop/reference-preload.cjs",
            "resources/app/desktop/reference-window.cjs",
            "resources/app/dist/pdfjs/pdf.worker.js",
            "resources/app/server/app.py",
            "resources/app/server/samples/test.csv",
            "resources/app/server/deploy.py",
        }
        verify_wheels(entries, "windows")
        if not required <= entries.keys():
            raise ValueError("缺少关键文件 " + str(required - entries.keys()))
        if z.read("RegPilot/resources/python/python314._pth").decode("ascii").splitlines() != [
            "python314.zip",
            ".",
            "../app",
        ]:
            raise ValueError("嵌入式模块搜索路径不符合预期")
        package = json.loads(z.read("RegPilot/resources/app/package.json"))
        if package["version"] != json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]:
            raise ValueError("产品版本不匹配")
        if with_model:
            base = "resources/models/"
            manifest = base + "manifests/registry.ollama.ai/library/qwen3/0.6b"
            if entries[manifest] != "7df6b6e09427a769808717c0a93cadc4ae99ed4eb8bf5ca557c90846becea435":
                raise ValueError("内置模型清单不符")
            meta = json.loads(z.read("RegPilot/" + manifest))
            for item in [meta["config"], *meta["layers"]]:
                digest = item["digest"].removeprefix("sha256:")
                if entries[base + "blobs/sha256-" + digest] != digest:
                    raise ValueError("模型文件摘要不符")
                if (
                    item["mediaType"].endswith(".license")
                    and entries["resources/Qwen3-LICENSE.txt"] != digest
                ):
                    raise ValueError("内置模型许可不符")
        elif any(p.startswith("resources/models/") for p in entries):
            raise ValueError("轻量版包含非必要模型")
        print("Windows x64", package["version"], len(entries), "verified files", path.name, flush=True)


def exercise(path):
    if sys.platform != "win32":
        raise SystemExit("Windows is required for --launch")
    with tempfile.TemporaryDirectory(prefix="RegPilot 本机 ") as scratch:
        with ZipFile(path) as z:
            z.extractall(scratch)
        folder = Path(scratch) / "RegPilot"
        env = {k: v for k, v in os.environ.items() if not k.startswith(("RESOFT_", "OPENAI_", "REGPILOT_"))}
        env["REGPILOT_WINDOWS_EXE"] = str(folder / "RegPilot.exe")
        env["PYTHONUTF8"] = "1"
        code = """
import sys,sqlite3,ssl,tempfile
from pathlib import Path
from server import app,deploy,vault_io,workbench
assert sys.flags.isolated and sys.flags.utf8_mode
assert Path(app.__file__).resolve().is_relative_to(Path(sys.executable).resolve().parents[1]/'app')
assert sqlite3.connect(':memory:').execute("select json_valid('{}')").fetchone()[0]==1
with tempfile.TemporaryDirectory() as d:
    ctx={'workdir':d}
    for version in ['1.0.0','1.0.1']:
        deploy.run('deploy',{'version':version},ctx)
    deploy.run('deploy',{'action':'回滚'},ctx)
    assert deploy.preview(Path(d))['version']=='1.0.0'
    assert not deploy.run('ssh',{'target':'uat'},ctx)['canConfirm']
print('Embedded runtime, JSON, deployment, rollback and SSH boundary passed',sys.version,flush=True)
with tempfile.TemporaryDirectory() as d:
    root=Path(d)/'projects'
    w=workbench.Workbench(root)
    w.workers.shutdown()
    file=Path(d)/'fixture.zip'
    with file.open('wb') as out:
        result=vault_io.backup(root,vault_io._Pipe(out))
    assert vault_io.restore(file)['counts']==result['counts']
    assert vault_io.restore(file,Path(d)/'restored')['counts']==result['counts']
print('Native database inventory and restoration passed',flush=True)
"""
        subprocess.run(
            [folder / "resources/python/python.exe", "-B", "-Es", "-X", "utf8", "-c", code],
            check=True,
            env=env,
            cwd=scratch,
            timeout=50,
        )
        exercise_index(folder / "resources/app", folder / "resources/python/python.exe")
        node = shutil.which("node")
        for script in ["desktop/restart-smoke.cjs", "scripts/smoke-vault.cjs", "scripts/smoke-hub.cjs"]:
            subprocess.run([node, script, "--packaged"], check=True, env=env, cwd=ROOT, timeout=210)
        print("Native Windows desktop passed", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--lite", action="store_true")
    p.add_argument("--launch", action="store_true")
    args = p.parse_args()
    name = "RegPilot-Windows-x64" + ("-Lite" if args.lite else "") + ".zip"
    archive = ROOT / "release" / name
    check(archive, not args.lite)
    if args.launch:
        exercise(archive)
