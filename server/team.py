"""Optional, project-scoped team access for a dedicated RegPilot sandbox.

Initialize the administrator offline. Only digests of randomly generated credentials and
short-lived browser sessions are stored. The local workspace remains available without enrollment.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import secrets
import sqlite3
import sys
import time
import unicodedata
from dataclasses import dataclass
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from uuid import uuid4

from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS team_settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS team_users(
 id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, normalized TEXT NOT NULL UNIQUE, token TEXT NOT NULL UNIQUE,
 admin INTEGER NOT NULL DEFAULT 0, enabled INTEGER NOT NULL DEFAULT 1, created INTEGER NOT NULL, version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS team_roles(
 member TEXT NOT NULL REFERENCES team_users(id),project TEXT NOT NULL REFERENCES projects(id),
 role TEXT NOT NULL, PRIMARY KEY(member, project)
);
CREATE INDEX IF NOT EXISTS team_project ON team_roles(project);
CREATE TABLE IF NOT EXISTS team_sessions(
 hash TEXT PRIMARY KEY, member TEXT NOT NULL REFERENCES team_users(id), expires INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS team_session_owner ON team_sessions(member);
CREATE TABLE IF NOT EXISTS team_events(
 seq INTEGER PRIMARY KEY AUTOINCREMENT, created INTEGER NOT NULL, member TEXT NOT NULL,
 actor TEXT NOT NULL, project TEXT NOT NULL, action TEXT NOT NULL, subject TEXT NOT NULL, outcome TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS team_event_project ON team_events(project,seq);
CREATE TABLE IF NOT EXISTS team_submission(
 task TEXT PRIMARY KEY, member TEXT NOT NULL, project TEXT NOT NULL
);
"""
SESSION_AGE = 8 * 3600
COOKIE = "regpilot_session"
LABELS = {
    "owner": "项目负责人",
    "engineer": "实施开发",
    "tester": "测试人员",
    "reviewer": "复核人员",
    "operator": "部署人员",
    "reader": "项目只读",
    "product": "产品研发",
}
ACTIONS = {
    "read": "查阅项目",
    "analysis": "分析与文档",
    "schedule": "维护项目计划",
    "mapping": "维护映射",
    "batch": "核对与联调",
    "issue": "处置问题",
    "share": "提交共享",
    "publish": "复核共享",
    "accept": "复核签收",
    "handover": "客户摘要",
    "internal": "内部底稿",
    "deploy": "部署预检",
    "confirm": "确认发布",
    "audit": "查阅审计",
    "product": "公司研发跟进",
}
CAPS = {
    "owner": set(ACTIONS) - {"product"},
    "engineer": {"read", "analysis", "mapping", "batch", "issue", "share", "internal"},
    "tester": {"read", "analysis", "batch", "issue", "share", "internal"},
    "reviewer": {
        "share",
        "read",
        "analysis",
        "issue",
        "publish",
        "accept",
        "handover",
        "internal",
        "confirm",
        "audit",
    },
    "operator": {"read", "deploy"},
    "reader": {"read"},
    "product": {"read", "analysis", "issue", "share", "product"},
}


class Denied(Exception):
    pass


@dataclass(frozen=True)
class Principal:
    id: str
    name: str
    admin: bool
    grants: dict
    session: str = ""

    def role(self, project):
        return "admin" if self.admin else self.grants.get(project, "")

    def rights(self, project):
        return set(ACTIONS) if self.admin else CAPS.get(self.role(project), set())

    def require(self, project, right):
        if right not in self.rights(project):
            raise Denied("没有该项目的操作权限，请联系团队管理员")

    def public(self, project):
        self.require(project, "read")
        return dict(
            team=True,
            admin=self.admin,
            member=self.id,
            name=self.name,
            role=self.role(project),
            label="团队管理员" if self.admin else LABELS[self.role(project)],
            browser=bool(self.session),
            permissions=sorted(self.rights(project)),
        )

    def catalog(self):
        """未选定项目时只返回登录身份，不附带任何项目权限。"""
        return dict(
            team=True,
            admin=self.admin,
            member=self.id,
            name=self.name,
            role="admin" if self.admin else "",
            label="团队管理员" if self.admin else "待选择项目",
            browser=bool(self.session),
            permissions=[],
        )


def enabled(db):
    return bool(db.execute("SELECT 1 FROM team_settings WHERE key='team' AND value='1'").fetchone())


def configured(root):
    path = Path(root).resolve() / "workbench.sqlite3"
    if not path.is_file():
        return False
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        return bool(
            db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='team_settings'").fetchone()
        ) and enabled(db)
    finally:
        db.close()


def digest(secret):
    return hashlib.sha256(("regpilot.access.v1:" + secret).encode()).hexdigest()


def secret():
    return "rp_" + secrets.token_urlsafe(32)


def same_name(a, b):
    return a.strip().casefold() == b.strip().casefold()


def _name(value):
    v = unicodedata.normalize("NFKC", checked(value, 32)).strip()
    if not re.fullmatch(r"[\w· -]{1,32}", v) or not v.strip(" -_·"):
        raise ValueError("成员名需为 1 至 32 位中英文、数字、空格或常用连接符")
    return v, v.casefold()


def _cookie(headers):
    jar = SimpleCookie()
    try:
        jar.load(headers.get("Cookie", ""))
    except CookieError:
        return ""
    return jar[COOKIE].value if COOKIE in jar else ""


def cookie_value(value, secure):
    return (
        f"{COOKIE}={value}; Path=/api/; HttpOnly; SameSite=Strict; Max-Age={SESSION_AGE if value else 0}"
        + ("; Secure" if secure else "")
    )


def _principal(db, credential, session=False):
    if not isinstance(credential, str) or not re.fullmatch(r"rp_[A-Za-z0-9_-]{43}", credential):
        return None
    hashed = digest(credential)
    if session:
        row = db.execute(
            """SELECT u.* FROM team_users u JOIN team_sessions s ON u.id=s.member
            WHERE s.hash=? AND s.expires>? AND u.enabled=1""",
            (hashed, int(time.time())),
        ).fetchone()
    else:
        row = db.execute("SELECT * FROM team_users WHERE token=? AND enabled=1", (hashed,)).fetchone()
    if not row:
        return None
    grants = dict(db.execute("SELECT project,role FROM team_roles WHERE member=?", (row["id"],)))
    return Principal(row["id"], row["name"], bool(row["admin"]), grants, hashed if session else "")


def authenticate(service, headers):
    bearer = headers.get("Authorization", "")
    with service.db() as db:
        if bearer:
            return _principal(db, bearer[7:] if bearer.startswith("Bearer ") else "")
        return _principal(db, _cookie(headers), True)


def audit(db, person, project, action, subject="", outcome="成功"):
    db.execute(
        "INSERT INTO team_events(created,member,actor,project,action,subject,outcome) VALUES(?,?,?,?,?,?,?)",
        (
            int(time.time()),
            person.id if person else "",
            person.name if person else "本地工作区",
            project,
            action,
            subject,
            outcome,
        ),
    )


def login(service, key):
    if not isinstance(key, str):
        raise Denied("成员访问凭证无效或已停用")
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        person = _principal(db, key.strip())
        if not person:
            raise Denied("成员访问凭证无效或已停用")
        if not person.admin and not person.grants:
            raise Denied("已验证身份，但暂未分配项目")
        now = int(time.time())
        value = secret()
        db.execute("DELETE FROM team_sessions WHERE expires<=?", (now,))
        db.execute(
            """DELETE FROM team_sessions WHERE hash IN
          (SELECT hash FROM team_sessions WHERE member=? ORDER BY expires DESC,rowid DESC LIMIT -1 OFFSET 7)""",
            (person.id,),
        )
        db.execute("INSERT INTO team_sessions VALUES(?,?,?)", (digest(value), person.id, now + SESSION_AGE))
        audit(db, person, "", "登录团队沙箱")
        return value


def logout(service, person):
    if not person or not person.session:
        raise Denied("仅支持退出浏览器会话")
    with service.db() as db:
        db.execute("DELETE FROM team_sessions WHERE hash=?", (person.session,))
        audit(db, person, "", "退出团队沙箱")


def _insert(db, name, admin=False):
    display, norm = _name(name)
    value = secret()
    key = uuid4().hex
    if not db.execute(
        """INSERT OR IGNORE INTO team_users(id,name,normalized,token,admin,created)
     VALUES(?,?,?,?,?,?)""",
        (key, display, norm, digest(value), int(admin), int(time.time())),
    ).rowcount:
        raise ValueError("成员名称已存在，请使用新的名称或为现有成员分配项目")
    return key, value


def bootstrap(root, name=None, rotate=False, initial=None):
    """Local CLI only. Never create an administrator through an HTTP request."""
    root = Path(root).resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(root / "workbench.sqlite3", timeout=10)
    try:
        with db:
            db.executescript(SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            if rotate:
                if not enabled(db):
                    raise ValueError("团队模式尚未初始化")
                key, display = db.execute("SELECT id,name FROM team_users WHERE admin=1").fetchone()
                value = secret()
                db.execute("UPDATE team_users SET token=?,version=version+1 WHERE id=?", (digest(value), key))
                db.execute("DELETE FROM team_sessions WHERE member=?", (key,))
                action = "更新管理员凭证"
            else:
                if enabled(db):
                    raise ValueError("已启用团队模式，无需再次初始化")
                display, _ = _name(name)
                key, value = _insert(db, display, True)
                db.execute("INSERT INTO team_settings VALUES('team','1')")
                if initial is not None:
                    initial = checked(initial, 50)
                    if not initial or "\n" in initial or "\r" in initial:
                        raise ValueError("请指定有效的首个项目名称")
                    db.execute("INSERT INTO team_settings VALUES('initial_project',?)", (initial,))
                action = "启用团队模式"
            audit(db, Principal(key, display, True, {}), "", action)
            return value
    finally:
        db.close()


def _grants(db, value):
    if not isinstance(value, dict) or len(value) > 500:
        raise ValueError("请按项目分配角色")
    projects = {r[0] for r in db.execute("SELECT id FROM projects")}
    roles = {}
    for key, role in value.items():
        if key not in projects or not isinstance(role, str) or role not in CAPS:
            raise ValueError("项目或角色不存在")
        roles[key] = role
    return roles


def _members(db):
    items = []
    for r in db.execute(
        "SELECT id,name,enabled,admin,created,version FROM team_users ORDER BY admin DESC,created,name"
    ):
        items.append(
            dict(r)
            | dict(grants=dict(db.execute("SELECT project,role FROM team_roles WHERE member=?", (r["id"],))))
        )
    return items


def _change(db, person, op, body):
    if not person or not person.admin:
        raise Denied("仅团队管理员可管理成员与授权")
    db.execute("BEGIN IMMEDIATE")
    result = {}
    if op == "add":
        roles = _grants(db, body.get("grants"))
        if not roles:
            raise ValueError("新成员至少需要一个项目角色")
        key, token = _insert(db, body.get("name"))
        result.update(id=key, token=token)
        audit(db, person, "", "创建成员", key)
    else:
        key = checked(body.get("id"), 40)
        old = db.execute("SELECT version,enabled,admin FROM team_users WHERE id=?", (key,)).fetchone()
        if not old or old["admin"]:
            raise ValueError("不能通过此入口修改管理员")
        if type(body.get("version")) is not int or old["version"] != body["version"]:
            raise ValueError("成员资料已更新，请刷新后再操作")
        if op == "grants":
            roles = _grants(db, body.get("grants"))
        elif op == "rotate":
            if not old["enabled"]:
                raise ValueError("请先启用该成员")
            token = secret()
            db.execute("UPDATE team_users SET token=? WHERE id=?", (digest(token), key))
            result.update(id=key, token=token)
            audit(db, person, "", "重置成员凭证", key)
        elif op in ("disable", "enable"):
            # Disabling permanently invalidates the old credential. Re-enabling issues a new one.
            token = secret()
            db.execute(
                "UPDATE team_users SET enabled=?,token=? WHERE id=?",
                (int(op == "enable"), digest(token), key),
            )
            if op == "enable":
                result.update(id=key, token=token)
            audit(db, person, "", "启用成员" if op == "enable" else "停用成员", key)
        else:
            raise ValueError("未知管理动作")
        db.execute("UPDATE team_users SET version=version+1 WHERE id=?", (key,))
        if op != "grants":
            db.execute("DELETE FROM team_sessions WHERE member=?", (key,))
    if op in ("add", "grants"):
        prev = dict(db.execute("SELECT project,role FROM team_roles WHERE member=?", (key,)))
        db.execute("DELETE FROM team_roles WHERE member=?", (key,))
        db.executemany("INSERT INTO team_roles VALUES(?,?,?)", [(key, p, r) for p, r in roles.items()])
        for project in sorted(set(prev) | set(roles)):
            if roles.get(project) != prev.get(project):
                audit(
                    db,
                    person,
                    project,
                    "授予" + LABELS[roles[project]] if project in roles else "移除项目访问",
                    key,
                )
    return result | dict(members=_members(db))


def manage(service, person, body):
    op = checked(body.get("op", "status"), 24)
    project = checked(body.get("project", ""), 50)
    if person:
        person.require(project, "read")
    with service.db() as db:
        if op == "status":
            can_audit = not person or "audit" in person.rights(project)
            return dict(
                team=bool(person),
                roles=LABELS,
                actions=ACTIONS,
                rights={k: sorted(v) for k, v in CAPS.items()},
                members=_members(db) if person and person.admin else [],
                audit=can_audit,
            )
        if op == "events":
            if person:
                person.require(project, "audit")
            full = bool(body.get("all") is True and person and person.admin)
            where, params = ("1", []) if full else ("project=?", [project])
            page = body.get("page", 1)
            if type(page) is not int or not 1 <= page <= 100000:
                raise ValueError("页码无效")
            q = checked(body.get("q", ""), 100)
            if q:
                where += " AND (instr(actor,?) OR instr(action,?) OR instr(subject,?))"
                params.extend([q, q, q])
            total = db.execute("SELECT count(*) FROM team_events WHERE " + where, params).fetchone()[0]
            rows = db.execute(
                "SELECT * FROM team_events WHERE " + where + " ORDER BY seq DESC LIMIT 50 OFFSET ?",
                params + [50 * (page - 1)],
            )
            return dict(total=total, items=[dict(r) for r in rows])
        return _change(db, person, op, body)


def main():
    parser = argparse.ArgumentParser(description="在专用数据目录初始化团队访问控制，或离线更新管理员凭证。")
    parser.add_argument("action", choices=["init", "rotate"])
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--name", help="首位管理员的唯一署名")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--project", default="首个监管报送项目", help="空工作区的首个项目名")
    target.add_argument("--demo", action="store_true", help="为独立演练沙箱装入样例")
    args = parser.parse_args()
    os.umask(0o077)
    if args.action == "init" and not args.name:
        parser.error("初始化时需要 --name")
    try:
        token = bootstrap(args.data, args.name, args.action == "rotate", None if args.demo else args.project)
    except (ValueError, sqlite3.Error, OSError) as exc:
        print("无法更新团队配置", str(exc), file=sys.stderr)
        return 1
    print("请安全保存管理员个人访问凭证，本次只显示一次。")
    print(token)
    return 0


if __name__ == "__main__":
    sys.exit(main())
