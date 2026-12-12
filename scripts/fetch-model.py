"""Install the pinned offline model into the dedicated application store."""

import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

REGISTRY = "https://registry.ollama.ai/v2/library/qwen3"
MODEL_HASH = "7f4030143c1c477224c5434f8272c662a8b042079a0a584f0a27a1684fe2e1fa"
ROOT = Path(__file__).resolve().parents[1] / ".data" / "models"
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
    manifest = subprocess.check_output([*CURL, f"{REGISTRY}/manifests/0.6b"])
    if (
        hashlib.sha256(manifest).hexdigest()
        != "7df6b6e09427a769808717c0a93cadc4ae99ed4eb8bf5ca557c90846becea435"
    ):
        raise ValueError("上游模型清单已变更，请先核实版本和许可")
    meta = json.loads(manifest)
    if meta["layers"][0]["digest"] != "sha256:" + MODEL_HASH:
        raise ValueError("模型版本变化，请先复核清单")
    (ROOT / "blobs").mkdir(exist_ok=True, parents=True)
    for entry in meta["layers"] + [meta["config"]]:
        checksum = entry["digest"].removeprefix("sha256:")
        if len(checksum) != 64 or not all(c in "0123456789abcdef" for c in checksum):
            raise ValueError("模型清单无效")
        path = ROOT / "blobs" / ("sha256-" + checksum)
        if path.exists() and sha256(path) == checksum:
            continue
        print("正在拉取并校验", entry["mediaType"], entry["size"], flush=True)
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            dest = Path(tmp) / "blob"
            subprocess.run([*CURL, "-o", str(dest), f"{REGISTRY}/blobs/sha256:{checksum}"], check=True)
            if dest.stat().st_size != entry["size"] or sha256(dest) != checksum:
                raise ValueError("模型文件校验失败")
            dest.replace(path)
    path = ROOT / "manifests/registry.ollama.ai/library/qwen3/0.6b"
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(manifest)
    print("qwen3:0.6b 已就绪。")


if __name__ == "__main__":
    main()
