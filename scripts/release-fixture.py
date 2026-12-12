"""Local-only Playwright fixture. No transport, no customer configuration and no system services."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import app, deploy  # noqa: E402


def simulate(command, stdin, **kwargs):
    # In-memory receipt, never subprocess.run, never a network connection.
    assert command[-5:-2] == deploy.RECEIVER
    assert command[-6] == "simulated.invalid"
    assert hashlib.sha256(stdin.read()).hexdigest() == command[-1]
    return subprocess.CompletedProcess(
        [], 0, stdout=json.dumps(dict(status="healthy", version=command[-2], sha256=command[-1])).encode()
    )


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        jar = root / "fixture.jar"
        jar.write_bytes(b"synthetic dry-run bytes")
        known = root / "hosts"
        known.write_text("not a real ssh host key")
        target = dict(
            host="simulated.invalid",
            project="huadong",
            knownHosts=str(known),
            user="fixture",
            artifacts={"1.0.2": dict(file=str(jar), sha256=hashlib.sha256(jar.read_bytes()).hexdigest())},
        )
        config = root / "release.json"
        config.write_text(json.dumps(dict(targets={"simulated-uat": target})))
        for path in (config, jar, known):
            path.chmod(0o600)
        deploy.SSH = "/unused/not-a-transport"
        deploy.subprocess = SimpleNamespace(
            run=simulate,
            PIPE=subprocess.PIPE,
            DEVNULL=subprocess.DEVNULL,
            TimeoutExpired=subprocess.TimeoutExpired,
        )
        os.environ.update(
            RESOFT_DEPLOY_CONFIG=str(config),
            RESOFT_DATA_DIR=str(root / "workspace"),
            RESOFT_OLLAMA_PORT="0",
            RESOFT_TOKEN="",
        )
        sys.argv = ["test-sandbox", "--host", "127.0.0.1", "--port", "0"]
        app.main()


if __name__ == "__main__":
    main()
