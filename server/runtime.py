"""Start a dedicated local inference service only when its model is installed."""

import os
import re
import socket
import subprocess
import shutil
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def installed_label(models):
    """Select one explicitly configured local library model. Never pull or follow a remote label."""
    name = os.getenv("RESOFT_LOCAL_MODEL", "qwen3:0.6b").strip()
    if "cloud" in name.casefold() or not re.fullmatch(
        r"[A-Za-z0-9_][A-Za-z0-9_.+-]{0,79}:[A-Za-z0-9_][A-Za-z0-9_.+-]{0,39}", name
    ):
        return None
    tag = models / "manifests" / "registry.ollama.ai" / "library" / Path(*name.split(":"))
    return name if tag.is_file() else None


def start():
    from . import local_runtime

    if os.getenv("RESOFT_MODEL_HUB", "1") != "0":
        builtin = local_runtime.start()
        if builtin:
            return builtin
    if os.getenv("RESOFT_MODEL") or os.getenv("RESOFT_OLLAMA_PORT"):
        return None
    if os.name == "nt":
        # Do not resolve the executable relative to an unpacked working directory.
        home = os.environ.get("LOCALAPPDATA")
        if not home:
            return None
        ollama = str(Path(home) / "Programs/Ollama/ollama.exe")
    else:
        ollama = shutil.which("ollama") or "/usr/local/bin/ollama"
    models = Path(os.getenv("RESOFT_MODELS_DIR") or ROOT / ".data/models")
    label = installed_label(models)
    if not label or not Path(ollama).is_file():
        return None
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {k: os.environ[k] for k in ["PATH", "HOME", "TMPDIR", "USER", "LANG"] if k in os.environ}
    if os.name == "nt":
        for key in ("SystemRoot", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "ProgramData"):
            if key in os.environ:
                env[key] = os.environ[key]
    env.update(
        OLLAMA_HOST=f"127.0.0.1:{port}",
        OLLAMA_NO_CLOUD="1",
        OLLAMA_NOPRUNE="1",
        OLLAMA_MODELS=str(models),
        OLLAMA_KEEP_ALIVE="2m",
        OLLAMA_NUM_PARALLEL="1",
    )
    try:
        proc = subprocess.Popen(
            [ollama, "serve"],
            env=env,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return None
    os.environ.update(RESOFT_MODEL=label, RESOFT_OLLAMA_PORT=str(port))
    # A process can listen before Ollama finishes reading the model registry.
    # Wait for the pinned tag, keeping the desktop's 20s startup deadline bounded.
    from .local_model import status

    deadline = time.monotonic() + 10
    while proc.poll() is None and time.monotonic() < deadline:
        if status()["available"]:
            break
        time.sleep(0.2)
    return proc
