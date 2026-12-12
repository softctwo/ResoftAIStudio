"""Controlled movement of curated know-how between disconnected RegPilot instances."""

from __future__ import annotations

from collections import Counter
import io
import json
import time
import unicodedata
from uuid import uuid4

from . import knowledge, operations, handover, library_packet as packet
from .reconciliation import required
from .workbench import checked


SCHEMA = """
CREATE TABLE IF NOT EXISTS library_moves (
 id TEXT PRIMARY KEY, project TEXT REFERENCES projects(id), actor TEXT NOT NULL, created INTEGER NOT NULL,
 direction TEXT NOT NULL, fingerprint TEXT NOT NULL, verified INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS library_moves_project ON library_moves(project,created);
CREATE TABLE IF NOT EXISTS library_records (
 move TEXT REFERENCES library_moves(id), origin TEXT, rev INTEGER, kind TEXT, title TEXT, digest TEXT,
 inbox TEXT REFERENCES knowledge_inbox(id), item TEXT REFERENCES knowledge(id), edition INTEGER,
 PRIMARY KEY(move,origin), UNIQUE(inbox));
CREATE INDEX IF NOT EXISTS library_incoming ON library_records(origin,rev);
CREATE INDEX IF NOT EXISTS library_by_item ON library_records(item,edition);
"""


def _title(value):
    return "".join(unicodedata.normalize("NFKC", value).casefold().split())


def history(db, project):
    moves = []
    for r in db.execute(
        "SELECT * FROM library_moves WHERE project=? ORDER BY created DESC,rowid DESC LIMIT 150", (project,)
    ):
        items = [
            dict(
                origin=v["origin"],
                revision=v["rev"],
                title=v["title"],
                kind=v["kind"],
                state=v["state"] or ("已接收" if r["direction"] == "导入" else "已导出"),
                version=v["edition"],
                item=v["item"],
            )
            for v in db.execute(
                """SELECT l.*,i.state FROM library_records l LEFT JOIN knowledge_inbox i ON i.id=l.inbox
            WHERE move=? ORDER BY l.rowid""",
                (r["id"],),
            )
        ]
        moves.append(
            dict(
                id=r["id"],
                actor=r["actor"],
                created=r["created"],
                direction=r["direction"],
                digest=r["fingerprint"],
                authenticated=bool(r["verified"]),
                items=items,
            )
        )
    return moves


def _log(db, project, body, direction, checksum, authenticated):
    actor = required(body.get("actor"), 40, "请输入经办人")
    key = uuid4().hex
    db.execute(
        "INSERT INTO library_moves VALUES(?,?,?,?,?,?,?)",
        (key, project, actor, int(time.time()), direction, checksum, int(authenticated)),
    )
    return key


def _record(db, move, v, item, edition, inbox=None):
    data = v["entry"]
    db.execute(
        "INSERT INTO library_records VALUES(?,?,?,?,?,?,?,?,?)",
        (
            move,
            v["origin"],
            v["revision"],
            data["kind"],
            data["title"],
            packet.digest(data),
            inbox,
            item,
            edition,
        ),
    )


def _outbound(db, project, body, export):
    refs = body.get("selected")
    if (
        not isinstance(refs, list)
        or not 1 <= len(refs) <= packet.MAX_ITEMS
        or not all(isinstance(r, dict) for r in refs)
    ):
        raise ValueError("请选择 1 到 32 条已发布的知识")
    items = []
    seen = set()
    titles = set()
    for ref in refs:
        r = knowledge.original(db, ref)
        if not r or r["id"] in seen:
            raise ValueError("请选择不同的已发布条目")
        seen.add(r["id"])
        if (
            r["project"] != project
            and not db.execute(
                "SELECT 1 FROM adoption WHERE project=? AND item=? AND version=?",
                (project, r["id"], r["version"]),
            ).fetchone()
        ):
            raise ValueError("仅可转出本项目发布或已引用的最新版本")
        data = packet.fields(json.loads(r["content"]))
        packet.draft(db, project, data)
        title = _title(data["title"])
        if title in titles:
            raise ValueError("同名条目请核实后分开处理")
        titles.add(title)
        # Preserve the origin of unchanged imports. An edited copy is an independent branch.
        prev = db.execute(
            """SELECT e.origin,e.rev FROM library_records e JOIN library_moves m ON m.id=e.move
          WHERE e.item=? AND e.edition=? AND m.direction='导入' AND e.digest=? ORDER BY e.rowid DESC LIMIT 1""",
            (r["id"], r["version"], packet.digest(data)),
        ).fetchone()
        items.append(
            dict(
                origin=prev["origin"] if prev else packet.identity(r["id"]),
                revision=prev["rev"] if prev else r["version"],
                entry=data,
            )
        )
    if len({v["origin"] for v in items}) != len(items):
        raise ValueError("同一条目的多个版本不可重复转出")
    blob, checksum, auth = packet.pack(items)
    token = packet.digest([project, checksum, auth, [(r["id"], r["version"]) for r in refs]])
    if not export:
        return dict(items=items, digest=checksum, authenticated=auth, token=token, size=len(blob))
    _confirmed(body, token)
    move = _log(db, project, body, "导出", checksum, auth)
    for v, r in zip(items, refs, strict=True):
        _record(db, move, v, r["id"], r["version"])
    return handover.Download(
        io.BytesIO(blob), len(blob), "RegPilot-Library-" + checksum[:12] + ".json", "application/json"
    )


def _confirmed(body, token):
    if body.get("confirmed") is not True:
        raise ValueError("请核实共享授权、文件来源及全部选中内容的脱敏结果")
    if body.get("token") != token:
        raise ValueError("口径、来源版本或本地知识已变化，请重新预检")


class Catalog:
    """Snapshot of published records and reserved identifiers inside the current transaction."""

    def __init__(self, db, ignore=""):
        self.origins = {}
        self.titles = {}
        self.hashes = {}
        self.pending = set()
        self.receipts = {}
        self.busy = set()
        for row in db.execute("SELECT * FROM knowledge"):
            key = row["id"]
            data = json.loads(row["content"])
            record = dict(
                id=key,
                project=row["project"],
                version=row["version"],
                status=data["status"],
                entry={k: data.get(k, "") for k in packet.FIELDS},
                hash="",
            )
            try:
                record["hash"] = packet.digest(packet.fields(data))
                self.hashes[record["hash"]] = record
            except ValueError:
                # Legacy rules with private extra columns cannot be exchanged, even by identity.
                pass
            self.origins[packet.identity(key)] = record
            self.titles.setdefault(_title(data["title"]), []).append(record)
        for row in db.execute("""SELECT l.*,m.project,i.state FROM library_records l JOIN library_moves m ON m.id=l.move
            LEFT JOIN knowledge_inbox i ON i.id=l.inbox WHERE m.direction='导入' ORDER BY l.rev DESC,l.rowid DESC"""):
            if row["item"]:
                self.receipts.setdefault(row["origin"], row)
            elif row["state"] == "待复核" and row["inbox"] != ignore:
                self.busy.add(row["origin"])
        for row in db.execute(
            "SELECT project,content FROM knowledge_inbox WHERE id<>? AND state='待复核'", (ignore,)
        ):
            data = json.loads(row["content"])
            self.pending.add((row["project"], _title(data["title"])))

    def assess(self, project, v):
        key = v["origin"]
        entry = v["entry"]
        title = _title(entry["title"])
        fingerprint = packet.digest(entry)
        prev = self.receipts.get(key)
        local = self.origins.get(packet.identity(prev["item"]) if prev else key)
        same = self.hashes.get(fingerprint)
        matches = [x for x in self.titles.get(title, []) if not local or local["id"] != x["id"]]

        def state(status, message, other=None):
            base = other or local
            return dict(
                status=status,
                message=message,
                eligible=status in ("可新增", "可更新"),
                base=base["id"] if base else "",
                version=base["version"] if base else 0,
                current=base["entry"] if base else None,
            )

        if key in self.busy or (project, title) in self.pending:
            return state("待复核", "已有相同来源或同标题的待审内容")
        if prev and v["revision"] < prev["rev"]:
            return state("旧版本", "已有更新的来源版本")
        if prev and v["revision"] == prev["rev"] and fingerprint != prev["digest"]:
            return state("版本冲突", "相同来源版本出现不同内容，须回查发送方")
        if same:
            return state("已收录", "已发布内容相同，不重复建档", same)
        if local and not prev:
            return state("本地原件", "来自本机的知识不能通过回传替换")
        if prev:
            if not local or prev["project"] != project or local["project"] != project:
                return state("归属冲突", "须在原接收项目中核实版本")
            if local["version"] != prev["edition"] or local["hash"] != prev["digest"]:
                return state("本地已修改", "已调整内容或研发进度，请人工比较并保留本地版本")
            if local["entry"]["kind"] != entry["kind"]:
                return state("类型冲突", "来源类别发生变化，请新建提案")
            if entry["kind"] == "产品需求" and local["status"] != "待评估":
                return state("研发已排期", "通过本机需求池跟进后续变动")
        if matches:
            return state("同名冲突", "存在同名但内容不同的条目，请人工合并", matches[0])
        if local:
            return state("可更新", "将新增一个知识版本，既有项目引用快照不变")
        return state(
            "可新增",
            "产品需求从待评估开始，不继承研发进度" if entry["kind"] == "产品需求" else "作为新条目接收",
        )


def _inspect(db, project, body):
    items, digest, auth = packet.parse(body.get("encoded"))
    catalog = Catalog(db)
    duplicates = Counter(_title(v["entry"]["title"]) for v in items)
    rows = []
    for v in items:
        try:
            packet.draft(db, project, v["entry"])
            if duplicates[_title(v["entry"]["title"])] > 1:
                raise ValueError("同一文件包含多条同名知识，请发送方先核实")
            rows.append(v | catalog.assess(project, v))
        except ValueError as exc:
            rows.append(
                dict(
                    origin=v["origin"],
                    revision=v["revision"],
                    entry=None,
                    eligible=False,
                    status="已阻止",
                    message=str(exc),
                )
            )
    token = packet.digest([project, digest, auth, rows])
    return dict(items=rows, digest=digest, authenticated=auth, token=token)


def _receive(db, project, body, person, team):
    from . import collaboration

    info = _inspect(db, project, body)
    _confirmed(body, info["token"])
    chosen = body.get("origins")
    options = {r["origin"]: r for r in info["items"] if r["eligible"]}
    if (
        not isinstance(chosen, list)
        or not chosen
        or not all(isinstance(k, str) and k in options for k in chosen)
        or len(chosen) != len(set(chosen))
    ):
        raise ValueError("只能选择预检通过的新增和更新项")
    if team and person is None:
        raise ValueError("请登录后提交知识复核")
    move = _log(db, project, body, "导入", info["digest"], info["authenticated"])
    for key in chosen:
        v = options[key]
        payload = packet.draft(db, project, v["entry"]) | dict(
            id=v["base"], version=v["version"], actor=body.get("actor")
        )
        if team:
            inbox = collaboration._submit(db, project, payload, person)["id"]
            _record(db, move, v, None, None, inbox)
        else:
            item = knowledge.publish(db, project, payload)
            _record(db, move, v, item, v["version"] + 1)
    return dict(id=move, count=len(chosen), pending=team)


def check_review(db, project, inbox, payload):
    """Re-evaluate an import at the point of actual publication, excluding its own reservation."""
    row = db.execute(
        """SELECT l.* FROM library_records l JOIN library_moves m ON m.id=l.move
        WHERE l.inbox=? AND m.project=? AND m.direction='导入'""",
        (inbox, project),
    ).fetchone()
    if not row:
        return
    entry = packet.fields(payload)
    v = dict(origin=row["origin"], revision=row["rev"], entry=entry)
    current = Catalog(db, ignore=inbox).assess(project, v)
    if (
        not current["eligible"]
        or current["base"] != payload["id"]
        or current["version"] != payload["version"]
        or packet.digest(entry) != row["digest"]
    ):
        raise ValueError("离线知识来源或本地版本发生变化，请退回重新预检")


def finish_review(db, inbox, item):
    db.execute(
        """UPDATE library_records SET item=?,edition=(SELECT version FROM knowledge WHERE id=?)
                  WHERE inbox=? AND item IS NULL""",
        (item, item, inbox),
    )


def handle(service, body, person=None):
    op = checked(body.get("op"), 20)
    project = checked(body.get("project"), 50)
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE" if op in ("export", "receive") else "BEGIN")
        operations._require_project(db, project)
        if op == "history":
            return history(db, project)
        if op in ("preview", "export"):
            return _outbound(db, project, body, op == "export")
        if op == "inspect":
            return _inspect(db, project, body)
        if op == "receive":
            return _receive(db, project, body, person, service.team_enabled)
        raise ValueError("未知知识交换操作")
