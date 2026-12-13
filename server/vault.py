"""Administrator CLI. The HTTP service cannot create, read, or restore backup files."""

from __future__ import annotations

import argparse
import getpass
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import subprocess
import sys

from .vault_inventory import Invalid


def _phrase(args):
    if args.key_file:
        path = Path(args.key_file)
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_size > 1100
                or (os.name == "posix" and info.st_mode & 0o077)
            ):
                raise Invalid("口令文件须为限本人读取的普通文件，建议权限 0600")
            return source.read(1101).decode("utf-8").removesuffix("\n").removesuffix("\r")
    if not sys.stdin.isatty():
        raise Invalid("请从终端输入口令，或用 --key-file 指定受保护文件")
    password = getpass.getpass("工作区备份口令（至少 12 个字符）　")
    if args.op == "create" and password != getpass.getpass("再次输入口令　"):
        raise Invalid("两次口令不一致，未创建备份")
    return password


def _run(args):
    data = Path(args.data).resolve() if hasattr(args, "data") else None
    if args.op == "check":
        from .vault_io import backup

        return backup(data)
    node = shutil.which("node")
    worker = Path(__file__).resolve().parents[1] / "desktop" / "vault.cjs"
    if not node or not worker.is_file():
        raise Invalid("加密备份需安装 Node.js 22.13+ 并使用包含 desktop/vault.cjs 的完整软件包")
    archive = Path(args.file).absolute()
    destination = Path(args.to).absolute() if args.op == "restore" else None
    if args.op == "create" and (
        archive.is_symlink() or archive.exists() or archive.resolve().is_relative_to(data)
    ):
        raise Invalid("请在工作区之外指定从未使用过的备份文件名")
    request = dict(
        op=args.op,
        archive=str(archive),
        destination=str(destination) if destination else None,
        data=str(data) if data else None,
        python=sys.executable,
        password=_phrase(args),
    )
    run = subprocess.run([node, str(worker)], input=json.dumps(request).encode(), capture_output=True)
    if run.returncode:
        raise Invalid(run.stderr.decode("utf-8", "replace").strip()[:180] or "加密备份未完成")
    return json.loads(run.stdout)


def main():
    arg = argparse.ArgumentParser(description="本地工作区完整性检查、加密备份和独立恢复")
    commands = arg.add_subparsers(dest="op", required=True)
    for op, help_text in (
        ("check", "检查当前数据"),
        ("create", "创建加密备份"),
        ("verify", "验证加密备份"),
        ("restore", "恢复到新目录"),
    ):
        cmd = commands.add_parser(op, help=help_text)
        if op in ("check", "create"):
            cmd.add_argument("--data", required=True, help="工作区数据目录")
        if op != "check":
            cmd.add_argument("--file", required=True, help="加密文件 .rpvault")
            cmd.add_argument("--key-file", help="可选，存放单行口令的独立受保护文件")
        if op == "restore":
            cmd.add_argument("--to", required=True, help="不存在的新目录")
    args = arg.parse_args()
    try:
        summary = _run(args)
        print(json.dumps(summary, ensure_ascii=False))
        if args.op == "restore" and summary["counts"]["team"]:
            print(
                "团队凭证已失效。请先用 python3 -m server.team rotate --data 指定恢复目录，再重新签发成员凭证。",
                file=sys.stderr,
            )
    except Invalid as exc:
        arg.error(str(exc))
    except (OSError, ValueError, sqlite3.Error):
        arg.error("操作失败，请检查文件权限、格式和可用空间")


if __name__ == "__main__":
    main()
