"""Rehearse a team vault recovery in an extracted server bundle. No uploads or real data."""

import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile


def check():
    root = Path(__file__).resolve().parents[1]
    archive = root / "release" / "RegPilot-Server.zip"
    with TemporaryDirectory() as temp:
        home = Path(temp)
        package = home / "RegPilot-Server"
        with ZipFile(archive) as z:
            if z.testzip():
                raise ValueError("服务压缩包损坏")
            for name in z.namelist():
                p = Path(name)
                if (
                    not name.startswith("RegPilot-Server/")
                    or ".." in p.parts
                    or name.startswith("RegPilot-Server/server/test_")
                    or p.suffix in (".rpvault", ".sqlite3", ".pem", ".env")
                    or "\\" in name
                ):
                    raise ValueError("发布包包含意外内容")
                if "/.data/" not in name:
                    z.extract(name, home)
        if (package / "dist" / "index.html").read_bytes() != (root / "dist" / "index.html").read_bytes():
            raise ValueError("发布包与当前页面不一致")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("RESOFT_", "PYTHON", "NODE_"))}

        def run(*args):
            return subprocess.run(
                [sys.executable, "-B", "-Es", *args], cwd=package, check=True, capture_output=True, env=env
            ).stdout

        data = home / "test-only"
        new = home / "restored"
        keyfile = home / "secret"
        keyfile.write_text(secrets.token_urlsafe(32))
        keyfile.chmod(0o600)
        params = ["--file", home / "check.rpvault", "--key-file", keyfile]
        run(
            "-c",
            """import sys
from server import team,workbench
team.bootstrap(sys.argv[1],"模拟管理员",initial="隔离恢复测试")
w=workbench.Workbench(sys.argv[1])
assert w.team_enabled and len(w.projects())==1
w.workers.shutdown()""",
            data,
        )
        summaries = []
        for op, extra in (
            ("check", ["--data", data]),
            ("create", ["--data", data, *params]),
            ("verify", params),
            ("restore", [*params, "--to", new]),
        ):
            summaries.append(json.loads(run("-m", "server.vault", op, *extra))["counts"])
        if not all(s == summaries[0] and s["team"] and s["projects"] == 1 for s in summaries):
            raise ValueError("恢复后清单与备份不一致")
        run(
            "-c",
            """import sys
from server import team,workbench
data=sys.argv[1]
token=team.bootstrap(data,rotate=True)
w=workbench.Workbench(data)
assert w.team_enabled and team.login(w,token) and w.projects()[0]["name"]=="隔离恢复测试"
w.workers.shutdown()""",
            new,
        )
        print("服务安装包通过独立解压、团队初始化、加密备份、校验和新目录恢复测试")


if __name__ == "__main__":
    check()
