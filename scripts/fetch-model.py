"""Install the pinned offline model into the dedicated application store."""

import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1] / ".data"
PRESETS = {
    "default": (
        "qwen3",
        "0.6b",
        "models",
        "7df6b6e09427a769808717c0a93cadc4ae99ed4eb8bf5ca557c90846becea435",
        "7f4030143c1c477224c5434f8272c662a8b042079a0a584f0a27a1684fe2e1fa",
    ),
    "analysis": (
        "qwen3.5",
        "4b",
        "analysis-models",
        "d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04",
        "a9d0a3e1d8c91732a3812becd31f8d4a8ff57414903f226306069f0437e2ac50",
    ),
}
CURL = [
    "curl",
    "--fail",
    "--location",
    "--proto",
    "=https",
    "--silent",
    "--show-error",
    "--retry",
    "3",
    "--connect-timeout",
    "15",
    "--max-time",
    "600",
]


def sha256(path):
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
        return digest.hexdigest()


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--analysis", action="store_true", help="安装独立的本地 qwen3.5:4b 推理模型")
    args = parser.parse_args()
    family, tag, directory, pin, expected = PRESETS["analysis" if args.analysis else "default"]
    root = ROOT / directory
    registry = f"https://registry.ollama.ai/v2/library/{family}"
    path = root / "manifests/registry.ollama.ai/library" / family / tag
    if path.is_file() and sha256(path) == pin:
        manifest = path.read_bytes()
    else:
        manifest = subprocess.check_output([*CURL, f"{registry}/manifests/{tag}"])
    if hashlib.sha256(manifest).hexdigest() != pin:
        raise ValueError("上游模型清单已变更，请先核实版本和许可")
    meta = json.loads(manifest)
    if not any(
        layer["digest"] == "sha256:" + expected and layer["mediaType"].endswith(".model")
        for layer in meta["layers"]
    ):
        raise ValueError("模型版本变化，请先复核清单")
    (root / "blobs").mkdir(exist_ok=True, parents=True)
    for entry in meta["layers"] + [meta["config"]]:
        checksum = entry["digest"].removeprefix("sha256:")
        if len(checksum) != 64 or not all(c in "0123456789abcdef" for c in checksum):
            raise ValueError("模型清单无效")
        part = root / "blobs" / ("sha256-" + checksum)
        if part.is_file() and sha256(part) == checksum:
            continue
        print("正在拉取并校验", entry["mediaType"], entry["size"], flush=True)
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            dest = Path(tmp) / "blob"
            subprocess.run([*CURL, "-o", str(dest), f"{registry}/blobs/sha256:{checksum}"], check=True)
            if dest.stat().st_size != entry["size"] or sha256(dest) != checksum:
                raise ValueError("模型文件校验失败")
            dest.replace(part)
    path.parent.mkdir(exist_ok=True, parents=True)
    if not path.is_file() or sha256(path) != pin:
        with tempfile.TemporaryDirectory(dir=root) as temp:
            staged = Path(temp) / "manifest"
            staged.write_bytes(manifest)
            staged.replace(path)
    print(f"{family}:{tag} 已就绪。")


if __name__ == "__main__":
    main()
