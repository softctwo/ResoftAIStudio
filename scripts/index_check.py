"""Exercise a staged distribution with a public, generated PDF and no external resources."""

from pathlib import Path
import subprocess
import sys
import os
import runpy
import shutil

ROOT = Path(__file__).resolve().parents[1]


def verify_wheels(entries, target):
    prefix = "resources/app/index-wheels/"
    received = {k.removeprefix(prefix): v for k, v in entries.items() if k.startswith(prefix)}
    lock = runpy.run_path(str(ROOT / "scripts/fetch-pageindex.py"))["expected"](target)
    if received != lock:
        raise ValueError("离线 PDF 依赖未按锁定清单打包")


def document():
    code = """const {notice,pages}=require('./scripts/notice-fixture.cjs')
process.stdout.write(notice(pages))"""
    return subprocess.check_output([shutil.which("node"), "-e", code], cwd=ROOT, timeout=10)


def exercise_index(package, python=sys.executable, required=True):
    code = """
from server import pageindex_local as pi
import sys
if not pi.status()["ready"]:
    sys.exit(5)
result=pi.flash(sys.stdin.buffer.read())
assert len(result['pages'])==3 and not result['pages'][2]
assert '机构代码不能为空' in result['pages'][1] and result['tree'], result
print('Offline PageIndex, Chinese text layer and empty page passed', pi.VERSION, result['source'],flush=True)
"""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("RESOFT_", "PYTHON", "NODE_"))}
    run = subprocess.run(
        [python, "-B", "-Es", "-X", "utf8", "-c", code], input=document(), cwd=package, env=env, timeout=150
    )
    if run.returncode == 5 and not required:
        print("Offline reader unavailable on this platform")
    else:
        run.check_returncode()


if __name__ == "__main__":
    exercise_index(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT)
