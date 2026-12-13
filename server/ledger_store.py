"""One project register per code and reporting date. Immutable revisions versus active releases."""

from __future__ import annotations

import time
from uuid import uuid4
from . import materials, requirements, standard_spec as spec, standards, team
from .reconciliation import required
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS ledger_books(
 id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),code TEXT NOT NULL,day TEXT NOT NULL,
 current INTEGER NOT NULL,live INTEGER NOT NULL,state TEXT NOT NULL,updated INTEGER NOT NULL,
 name TEXT NOT NULL,owner TEXT NOT NULL,expires TEXT NOT NULL,editor TEXT NOT NULL,
 inquiry TEXT NOT NULL,size INTEGER NOT NULL,blocked INTEGER NOT NULL,added INTEGER NOT NULL,
 demo INTEGER NOT NULL,merged INTEGER NOT NULL,UNIQUE(project,code,day)
);
CREATE INDEX IF NOT EXISTS ledger_project ON ledger_books(project,updated);
CREATE TABLE IF NOT EXISTS ledger_events(
 ledger TEXT NOT NULL REFERENCES ledger_books(id),revision INTEGER NOT NULL,created INTEGER NOT NULL,
 actor TEXT NOT NULL,member TEXT NOT NULL,op TEXT NOT NULL,state TEXT NOT NULL,note TEXT NOT NULL,
 receipt TEXT NOT NULL,prior TEXT NOT NULL,digest TEXT NOT NULL,payload BLOB NOT NULL,
 PRIMARY KEY(ledger,revision)
);
CREATE TABLE IF NOT EXISTS ledger_releases(
 ledger TEXT NOT NULL,revision INTEGER NOT NULL,material TEXT NOT NULL REFERENCES materials(id),
 expires TEXT NOT NULL,sha TEXT NOT NULL,
 FOREIGN KEY(ledger,revision) REFERENCES ledger_events(ledger,revision),PRIMARY KEY(ledger,revision)
);
CREATE INDEX IF NOT EXISTS ledger_material ON ledger_releases(material);
CREATE INDEX IF NOT EXISTS ledger_sha ON ledger_releases(sha);
"""
STATES = {
    "save": "草稿",
    "submit": "待复核",
    "approve": "已发布",
    "reject": "已退回",
    "withdraw": "已撤回",
    "stop": "已停用",
}
HEAD = """SELECT b.*,e.actor,e.digest,r.material,r.expires AS deadline,
 (b.inquiry!='' AND NOT EXISTS(SELECT 1 FROM delta_reports d WHERE d.project=b.project AND d.id=b.inquiry AND d.state IN ('待验证','已验证') AND instr(d.causes,'手工台账缺口'))) AS held,
 (SELECT max(revision) FROM ledger_events p WHERE p.ledger=b.id AND p.op='approve') AS published
 FROM ledger_books b JOIN ledger_events e ON b.id=e.ledger AND b.current=e.revision
 LEFT JOIN ledger_releases r ON r.ledger=b.id AND r.revision=b.live WHERE b.project=? """
EVENT = "ledger,revision,created,actor,member,op,state,note,receipt,prior"


def get(db, project, key):
    row = db.execute(HEAD + "AND b.id=?", (project, required(key, 40, "请指定台账"))).fetchone()
    if not row:
        raise ValueError("当前项目没有该台账")
    return row


def current(db, project, body):
    if not body.get("id"):
        if body.get("digest") or body.get("version"):
            raise ValueError("请核实台账编号和版次")
        return None
    row = get(db, project, body["id"])
    v = body.get("version")
    if type(v) is not int or row["current"] != v or row["digest"] != body.get("digest"):
        raise ValueError("台账已被更新，请重新打开最新版本核查")
    return row


def packet(db, row, revision):
    if type(revision) is not int or not 1 <= revision <= row["current"]:
        raise ValueError("无效的台账版本")
    event = db.execute(
        "SELECT * FROM ledger_events WHERE ledger=? AND revision=?", (row["id"], revision)
    ).fetchone()
    if event is None:
        raise ValueError("台账缺少相应历史版本")
    try:
        data = standards.unpack(event["payload"])
    except Exception as e:
        raise ValueError("台账存档已损坏，请核查备份") from e
    expected = spec.digest([row["project"], *[event[k] for k in EVENT.split(",")], data])
    if expected != event["digest"] or revision == row["current"] and row["digest"] != expected:
        raise ValueError("台账版本摘要校验失败，请核对项目备份")
    return data


def independent(db, key, person):
    return (
        not person
        or not db.execute(
            """SELECT 1 FROM ledger_events
     WHERE ledger=? AND member=? AND op IN ('save','submit')""",
            (key, person.id),
        ).fetchone()
    )


def author(row, person):
    return not person or row["editor"] == person.id or person.role(row["project"]) in ("owner", "admin")


def header(row, person):
    d = {k: row[k] for k in row.keys() if k != "editor"}
    d["date"] = d.pop("day")
    d.update(
        mine=bool(author(row, person)),
        valid=bool(
            not d["held"]
            and d["live"]
            and d["material"]
            and d["state"] != "已停用"
            and d["deadline"] > requirements.today()
        ),
    )
    return d


def index(db, project, body, person):
    q = checked(body.get("q", ""), 120).casefold()
    state = checked(body.get("state", ""), 20)
    link = checked(body.get("inquiry", ""), 40)
    page = body.get("page", 1)
    if type(page) is not int or not 1 <= page <= 1000000:
        raise ValueError("请输入有效页码")
    rows = db.execute(HEAD + " ORDER BY b.state='待复核' DESC,b.updated DESC,b.rowid DESC", (project,))
    items = []
    total = pending = active = expired = 0
    for r in rows:
        v = header(r, person)
        pending += v["state"] == "待复核"
        active += v["valid"]
        overdue = bool(v["live"] and v["deadline"] <= requirements.today() and v["state"] != "已停用")
        expired += overdue
        if link and v["inquiry"] != link:
            continue
        if q and q not in " ".join(v[k] for k in ("id", "code", "date", "name", "owner", "actor")).casefold():
            continue
        if (
            state
            and state != v["state"]
            and not (state == "已到期" and overdue or state == "可用" and v["valid"])
        ):
            continue
        if (page - 1) * 30 <= total < page * 30:
            items.append(v)
        total += 1
    return dict(items=items, total=total, pending=pending, active=active, expired=expired, page=page)


def detail(db, project, row, person, revision):
    data = packet(db, row, revision)
    history = [
        dict(v)
        for v in db.execute(
            """SELECT revision,created,actor,op,state,note,receipt,prior,digest
      FROM ledger_events WHERE ledger=? ORDER BY revision DESC""",
            (row["id"],),
        )
    ]
    event = history[row["current"] - revision]
    out = data.get("material")
    if out:
        original = materials.get(db, project, out["id"])
        if out["sha"] != original["sha"]:
            raise ValueError("已发布材料的摘要与台账版本不符")
    return data | dict(
        record=header(row, person),
        history=history,
        event=event,
        revision=revision,
        independent=bool(independent(db, row["id"], person)),
    )


def write(db, project, row, body, person, packet):
    op = body["op"]
    state = STATES[op]
    now = int(time.time())
    user = person.id if person else ""
    actor = person.name if person else standards.actor(body)
    note = checked(body.get("note", ""), 1200)
    receipt = checked(body.get("receipt", ""), 240)
    if op != "save" and not note:
        raise ValueError("请填写本次经办或复核意见")
    if op in ("approve", "stop") and not receipt:
        raise ValueError("请填写复核或停用凭据的编号或位置")
    version = row["current"] + 1 if row else 1
    key = row["id"] if row else uuid4().hex
    f = packet["form"]
    proof = packet["proof"]
    link = f["inquiry"]["id"] if f["inquiry"] else ""
    editor = user if op in ("save", "submit") else row["editor"]
    live = (
        (version if packet.get("material") else 0)
        if op == "approve"
        else 0
        if not row or op == "stop"
        else row["live"]
    )
    status = (
        version,
        live,
        state,
        now,
        f["name"],
        f["owner"],
        f["expires"],
        editor,
        link,
        len(packet["rows"]),
        proof["blocked"],
        proof["add"],
        int(f["demo"]),
        int(bool(f["source"])),
    )
    if row:
        db.execute(
            """UPDATE ledger_books SET current=?,live=?,state=?,updated=?,name=?,owner=?,expires=?,editor=?,
         inquiry=?,size=?,blocked=?,added=?,demo=?,merged=? WHERE id=?""",
            (*status, key),
        )
    else:
        db.execute(
            "INSERT INTO ledger_books VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (key, project, f["code"], f["date"], *status),
        )
    record = [key, version, now, actor, user, op, state, note, receipt, row["digest"] if row else ""]
    db.execute(
        "INSERT INTO ledger_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (*record, spec.digest([project, *record, packet]), standards.pack(packet)),
    )
    if f["source"]:
        db.execute(
            "INSERT INTO material_uses VALUES(?,?,?)", (f["source"]["id"], key, "base-" + str(version))
        )
    if op == "approve" and packet.get("material"):
        out = packet["material"]
        db.execute("INSERT INTO material_uses VALUES(?,?,?)", (out["id"], key, "ledger-" + str(version)))
        db.execute(
            "INSERT INTO ledger_releases VALUES(?,?,?,?,?)",
            (key, version, out["id"], f["expires"], out["sha"]),
        )
    return header(get(db, project, key), person)


def edit_check(row, person):
    if not row:
        return
    if row["state"] in ("已停用", "待复核"):
        raise ValueError("台账" + row["state"] + "，当前不允许编制")
    if row["state"] != "已发布" and not author(row, person):
        raise team.Denied("请由经办人或项目负责人继续编制")
