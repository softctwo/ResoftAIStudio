"""Assemble the pinned x64 desktop, excluding local data and test inputs."""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import tempfile
import urllib.request
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

ROOT = Path(__file__).resolve().parents[1]
VERSION = "3.14.11"
RUNTIME = f"python-{VERSION}-embed-amd64.zip"
PYTHON_SHA256 = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
BASE = "RegPilot/"
PTH = b"python314.zip\r\n.\r\n../app\r\n"
CHUNK = 1 << 20


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as source:
        for part in iter(lambda: source.read(CHUNK), b""):
            value.update(part)
    return value.hexdigest()


def interpreter():
    folder = ROOT / ".data/runtime"
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / RUNTIME
    if not archive.exists():
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            staging = Path(tmp) / RUNTIME
            with urllib.request.urlopen(
                f"https://www.python.org/ftp/python/{VERSION}/{RUNTIME}", timeout=120
            ) as src:
                if (
                    not src.geturl().startswith("https://www.python.org/")
                    or int(src.headers.get("Content-Length", 0)) > 25 * CHUNK
                ):
                    raise ValueError("无法确认 Python 官方下载地址或文件大小")
                with staging.open("xb") as out:
                    total = 0
                    for part in iter(lambda: src.read(CHUNK), b""):
                        total += len(part)
                        if total > 25 * CHUNK:
                            raise ValueError("Python 运行包超出预期大小")
                        out.write(part)
            if digest(staging) != PYTHON_SHA256:
                raise ValueError("Python 官方运行包摘要不符")
            staging.replace(archive)
    if not archive.is_file() or archive.is_symlink() or digest(archive) != PYTHON_SHA256:
        raise ValueError("Python 运行包摘要不一致，请核实 .data/runtime 下的文件")
    return archive


def unpack(source, target, *, python=False):
    with ZipFile(source) as package:
        for item in package.infolist():
            name = item.filename
            rel = PurePosixPath(name)
            if rel.is_absolute() or ".." in rel.parts or "\\" in name or ":" in name:
                raise ValueError("运行时包含无效路径")
            if item.is_dir() or name == "resources/default_app.asar":
                continue
            if not python and name == "electron.exe":
                rel = PurePosixPath("RegPilot.exe")
            to = target / rel
            to.parent.mkdir(exist_ok=True, parents=True)
            with package.open(item) as src, to.open("xb") as out:
                if python and name == "python314._pth":
                    out.write(PTH)
                else:
                    shutil.copyfileobj(src, out, CHUNK)


def require_x64(exe):
    with exe.open("rb") as f:
        if f.read(2) != b"MZ":
            raise ValueError("Windows 程序头缺失")
        f.seek(60)
        f.seek(int.from_bytes(f.read(4), "little"))
        if f.read(6) != b"PE\x00\x00\x64\x86":
            raise ValueError("程序架构与 Windows x64 不匹配")


def assemble(bundle, electron, electron_checksum, version):
    if digest(electron) != electron_checksum:
        raise ValueError("Electron 官方运行包摘要不符")
    unpack(electron, bundle)
    runtime = bundle / "resources/python"
    unpack(interpreter(), runtime, python=True)
    require_x64(bundle / "RegPilot.exe")
    require_x64(runtime / "python.exe")
    if (bundle / "version").read_text(encoding="ascii").strip() != version:
        raise ValueError("Electron 版本不匹配")
    app = bundle / "resources/app"
    version_info = json.loads((app / "package.json").read_text(encoding="utf-8"))
    model = (bundle / "resources/Qwen3-LICENSE.txt").is_file()
    message = [
        "睿报 RegPilot " + version_info["version"] + "  |  Windows x64",
        "",
        "请先将整个 RegPilot 目录解压到本机普通用户可访问的目录，在目录中双击 RegPilot.exe。",
        "工作台自带 Python " + VERSION + "。首次启动使用本机独立沙箱，账户数据位于 %APPDATA%\\RegPilot。",
        "在“工作空间 → 连接中心”中可添加团队 HTTPS 地址。打开后在团队页面输入个人凭证。",
        "本机和团队使用不同项目库。关闭窗口前请等待任务结束，并保存尚未提交的改动。",
        "本机可提取 PDF 文字层。扫描件请使用已核对文字或 Mac 客户端。SSH 发布请使用授权团队服务器。",
        "使用内置 Qwen3 0.6B 还需要管理员批准的 Ollama。"
        if model
        else "当前为轻量版。可使用内置规则工具，或连接带有模型的团队服务。",
        "此试点包未做企业代码签名，使用前请交由管理员校验并按组织规定分发。",
        "",
        "Electron "
        + version
        + " 的许可见 LICENSE、LICENSES.chromium.html。Python 许可见 resources\\python\\LICENSE.txt。",
    ]
    (bundle / "使用说明.txt").write_text("\r\n".join(message) + "\r\n", encoding="utf-8-sig", newline="")
    index = bundle / "SHA256SUMS.txt"
    with index.open("x", encoding="utf-8", newline="\n") as out:
        for file in sorted(bundle.rglob("*")):
            if file.is_symlink():
                raise ValueError("发行目录中不能包含软链接")
            if file != index and file.is_file():
                out.write(digest(file) + "  " + file.relative_to(bundle).as_posix() + "\n")
    dest = ROOT / "release"
    dest.mkdir(exist_ok=True)
    name = "RegPilot-Windows-x64" + ("" if model else "-Lite") + ".zip"
    with tempfile.TemporaryDirectory(dir=dest) as work:
        archive = Path(work) / name
        with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=3) as z:
            for file in sorted(bundle.rglob("*")):
                if file.is_file():
                    rel = file.relative_to(bundle).as_posix()
                    compress = ZIP_STORED if rel.startswith("resources/models/") else ZIP_DEFLATED
                    z.write(file, BASE + rel, compress_type=compress)
        sha = digest(archive)
        marker = archive.with_suffix(".zip.sha256")
        marker.write_text(f"{sha}  {name}\n", encoding="ascii")
        archive.replace(dest / name)
        marker.replace(dest / marker.name)
        print("Windows x64", name, sha)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("bundle", type=Path)
    parser.add_argument("electron", type=Path)
    parser.add_argument("checksum")
    parser.add_argument("version")
    args = parser.parse_args()
    assemble(args.bundle, args.electron, args.checksum, args.version)
