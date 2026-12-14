"""Seal predictions in a fresh process. This command never reads the answer key."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

WORKER = Path(__file__).resolve().with_name("worker.py")


def encode(doc):
    return json.dumps(doc, ensure_ascii=False, sort_keys=True).encode()


def run(doc, mode="agent", worker=WORKER):
    payload = encode(doc)
    env = {"LC_ALL": "C", "LANG": "C", "TZ": "UTC"}
    if os.name == "nt":
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    if mode in ("peer", "full_model"):
        env.update(
            RESOFT_OLLAMA_PORT=os.getenv("RESOFT_OLLAMA_PORT", "11434"),
            RESOFT_MODEL=os.environ["RESOFT_MODEL"],
        )
    with tempfile.TemporaryDirectory(prefix="regpilot-predict-") as cwd:
        p = subprocess.run(
            [sys.executable, "-I", "-B", str(worker), mode],
            input=payload,
            stdout=subprocess.PIPE,
            cwd=cwd,
            env=env,
            check=True,
            timeout=7200 if mode == "full_model" else 1800,
        )
    out = json.loads(p.stdout)
    if (
        out["input"] != hashlib.sha256(payload).hexdigest()
        or out["mode"] != mode
        or set(out["results"]) != {v["id"] for v in doc["targets"]}
    ):
        raise ValueError("预测与输入不一致")
    return out


def write(path, data):
    with path.open("xb") as f:
        if hasattr(os, "fchmod"):
            os.fchmod(f.fileno(), 0o600)
        f.write(encode(data))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("metadata", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--mode", choices=["baseline", "agent", "peer", "full_model"], default="agent")
    args = parser.parse_args()
    doc = json.loads(args.metadata.read_bytes())
    results = run(doc, args.mode)
    write(args.output, results)
    print(len(results["results"]), "张表，输入 SHA-256", results["input"])


if __name__ == "__main__":
    main()
