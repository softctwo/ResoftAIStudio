"""团队现场最低安全基线的只读核对。

作者：张彦龙
本模块只检查已初始化的团队工作区，不改登录模型，不加密数据库，也不连接外部身份源。
核对通过只说明当前基线仍在，不代表生产级安全验收已经完成。
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

from . import access, team

DIGEST = re.compile(r"[0-9a-f]{64}")
CREDENTIAL = re.compile(r"rp_[A-Za-z0-9_-]{43}")
SQLITE_HEADER = b"SQLite format 3\x00"
GAPS = (
    {
        "id": "static-encryption",
        "title": "数据库静态加密",
        "status": "未实现",
        "next": "另开 L 项。需改存储模型，并先由负责人确认。",
    },
    {
        "id": "tamper-proof-audit",
        "title": "审计日志防篡改",
        "status": "未实现",
        "next": "另开 L 项。当前审计表可被持有数据目录的人改写。",
    },
    {
        "id": "enterprise-identity",
        "title": "企业身份源",
        "status": "未实现",
        "next": "另开 L 项。需改登录模型，并先由负责人确认。",
    },
)


def origin_matrix():
    """回环允许 HTTP 同源；非回环只接受 HTTPS 同源。跨站请求一律拒绝。"""
    cases = (
        ({"Host": "127.0.0.1:8875", "Origin": "http://127.0.0.1:8875"}, True, True),
        ({"Host": "localhost:8875", "Origin": "http://localhost:8875"}, True, True),
        ({"Host": "team.example.invalid", "Origin": "https://team.example.invalid"}, True, True),
        ({"Host": "team.example.invalid", "Origin": "http://team.example.invalid"}, False, False),
        ({"Host": "team.example.invalid", "Origin": "https://other.example.invalid"}, False, False),
        (
            {
                "Host": "team.example.invalid",
                "Origin": "https://team.example.invalid",
                "Sec-Fetch-Site": "cross-site",
            },
            False,
            False,
        ),
        ({"Host": "team.example.invalid"}, False, True),
    )
    rows = []
    for headers, login_ok, api_ok in cases:
        login = access.origin_allowed(headers, True)
        api = access.origin_allowed(headers, False)
        rows.append(
            dict(
                host=headers.get("Host", ""),
                origin=headers.get("Origin", ""),
                fetch=headers.get("Sec-Fetch-Site", ""),
                login=login,
                api=api,
                expectedLogin=login_ok,
                expectedApi=api_ok,
                ok=login is login_ok and api is api_ok,
            )
        )
    return rows


def _open(root):
    path = Path(root).resolve() / "workbench.sqlite3"
    if not path.is_file():
        raise ValueError("数据目录中没有工作区主库")
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return path, db


def stored_token(row):
    token = row["token"]
    if DIGEST.fullmatch(token):
        return True
    return (not row["enabled"]) and token == "disabled:" + row["id"]


def inspect(root):
    path, db = _open(root)
    try:
        with path.open("rb") as source:
            header = source.read(16)
        team_on = team.configured(root)
        members = (
            [dict(row) for row in db.execute("SELECT id,token,enabled FROM team_users")] if team_on else []
        )
        sessions = (
            [row["hash"] for row in db.execute("SELECT hash FROM team_sessions")] if team_on else []
        )
        events = (
            [dict(row) for row in db.execute("SELECT actor,action,subject,outcome FROM team_events")]
            if team_on
            else []
        )
        tables = {
            row[0]
            for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    finally:
        db.close()
    revoked = any(row["enabled"] and row["token"] == "disabled:" + row["id"] for row in members)
    checks = [
        dict(name="团队模式已启用", ok=team_on),
        dict(name="恢复后的凭证已全部重新签发", ok=team_on and not revoked),
        dict(name="成员凭证只保存摘要", ok=bool(members) and all(stored_token(row) for row in members)),
        dict(
            name="会话只保存摘要",
            ok=all(DIGEST.fullmatch(value) for value in sessions),
        ),
        dict(
            name="审计字段不含访问凭证",
            ok=all(CREDENTIAL.search(json.dumps(row, ensure_ascii=False)) is None for row in events),
        ),
        dict(
            name="HTTPS 登录 Cookie 带 Secure",
            ok="; Secure" in team.cookie_value("session", True)
            and "; Secure" not in team.cookie_value("session", False),
        ),
        dict(name="来源核对矩阵", ok=all(row["ok"] for row in origin_matrix())),
    ]
    observations = [
        dict(name="主库仍是未加密 SQLite", observed=header == SQLITE_HEADER),
        dict(name="尚无企业身份表", observed="sso_providers" not in tables and "oidc_clients" not in tables),
        dict(name="审计表尚无防篡改链", observed="team_event_seals" not in tables),
    ]
    return dict(
        team=team_on,
        checks=checks,
        observations=observations,
        origins=origin_matrix(),
        gaps=list(GAPS),
        passed=all(item["ok"] for item in checks),
    )


def main():
    parser = argparse.ArgumentParser(description="只读核对团队工作区的最低安全基线，并列出尚未实现的缺口。")
    parser.add_argument("--data", required=True, type=Path)
    args = parser.parse_args()
    try:
        report = inspect(args.data)
    except (ValueError, sqlite3.Error, OSError) as exc:
        print("无法核对团队加固基线", str(exc), file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
