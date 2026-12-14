"""Rehearse a team vault recovery in an extracted server bundle. No uploads or real data."""

import hashlib
import json
import os
import re
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from index_check import exercise_index


def check_manuals(package):
    """A disconnected team must have every referenced local sample and manual."""
    manifest = json.loads((package / "scripts/manual-snapshot.json").read_text(encoding="utf-8"))
    for name, expected in manifest["sha256"].items():
        path = (package / name).resolve()
        if not path.is_relative_to((package / "manuals").resolve()) or not path.is_file():
            raise ValueError(f"安装包未包含手册资料 {name}")
        data = path.read_bytes()
        if name.endswith(".md"):
            data = data.replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"安装包内手册资料与基线不符 {name}")
    pages = [package / "README.md", package / "desktop/README.md", *(package / "docs").glob("*.md")]
    pages.extend((package / "manuals").glob("*.md"))
    for page in pages:
        for target in re.findall(r"\]\(([^)\n]+)\)", page.read_text(encoding="utf-8")):
            path = target.partition("#")[0]
            if not path or path.startswith(("http://", "https://")):
                continue
            linked = (page.parent / path).resolve()
            if not linked.is_relative_to(package.resolve()) or not linked.is_file():
                raise ValueError(f"{page.name} 的离线引用无效 {target}")
            if linked.suffix == ".zip":
                with ZipFile(linked) as sample:
                    if sample.testzip():
                        raise ValueError(f"演练包损坏 {linked.name}")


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
        for rel in ("LICENSE", "NOTICE", "dist/RegPilot-LICENSE.txt", "scripts/manual-snapshot.json"):
            if (root / rel).read_bytes() != (package / rel).read_bytes():
                raise ValueError(f"随包声明不符 {rel}")
        check_manuals(package)
        exercise_index(package, required=False)
        if any(
            (package / "dist" / page).read_bytes() != (root / "dist" / page).read_bytes()
            for page in ("index.html", "references.html")
        ):
            raise ValueError("发布包与当前页面不一致")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("RESOFT_", "PYTHON", "NODE_"))}

        def run(*args):
            return subprocess.run(
                [sys.executable, "-B", "-Es", *args], cwd=package, check=True, capture_output=True, env=env
            ).stdout

        # The offline benchmark must run from the extracted service alone.
        sample = home / "合成借据.csv"
        sample.write_text(
            "字段名称,中文名称,类型,主键,是否可空,使用位置,备注,过滤条件,源系统,表中文名称,表英文名称,字段中文名称,字段英文名称,加工逻辑,访谈纪要\n"
            "loan_no,借据编号,VARCHAR(32),Y,F,,,,合成贷款,借据表,LOAN,借据编号,loan_no,直取,\n"
            "amount,本金,DECIMAL,Y,F,,,,合成贷款,借据表,LOAN,本金,amount,直取,\n",
            encoding="utf-8-sig",
        )
        scenarios = home / "scenario-lab"
        run("-m", "scripts.scenario_lab", "loans", "--out", scenarios)
        if not (scenarios / "合成演练.md").is_file():
            raise ValueError("服务端缺少场景访谈评测")
        audit = home / "input-review"
        run("-m", "scripts.mapping_preflight", sample, "--out", audit)
        if not (audit / "Mapping-输入预检.xlsx").is_file():
            raise ValueError("服务包未能清点原始 Mapping 宽表")
        report = home / "blind"
        run("-m", "scripts.mapping_lab", sample, "--out", report, "--expand-sources")
        stats = json.loads((report / "metrics.json").read_text(encoding="utf-8"))
        if stats["agent"]["all_single"]["direct_hit"] != 2 or not all(
            (report / name).is_file() for name in ("Mapping-盲测分析.html", "Mapping-逐字段盲测.xlsx")
        ):
            raise ValueError("服务包离线 Mapping 评测失败")

        if any(stats[key]["all_single"]["direct"] != 2 for key in ("plus180", "plus900", "plus4500")):
            raise ValueError("扩库实验改变了计分分母")
        rebuilt = home / "rechecked"
        run("-m", "scripts.mapping_lab.reexport", sample, "--previous", report, "--out", rebuilt)
        if (
            not (rebuilt / "reexport.json").is_file()
            or not (rebuilt / "Mapping-逐字段盲测.xlsx").is_file()
            or any(
                (report / name).read_bytes() != (rebuilt / name).read_bytes()
                for name in ("metrics.json", "sealed.json", "agent.json", "Mapping-盲测分析.html")
            )
        ):
            raise ValueError("服务包未能使用封存预测复算 Mapping")

        exercise = home / "loan-exercise"
        run("-m", "scripts.loan_scope", "--out", exercise)
        if (
            not (exercise / "演练说明.md").is_file()
            or len(list(exercise.glob("*/盲测结果/metrics.json"))) != 6
        ):
            raise ValueError("服务包未能完成独立字典的六种贷款范围演练")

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
