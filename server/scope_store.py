"""An immutable scope history per project and report date, separate from evidence revisions."""

from __future__ import annotations
import json
import time
import zlib

from . import scope_plan as plan
from .dossier_sources import signature
from .reconciliation import required
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS scope_plans(
 project TEXT NOT NULL REFERENCES projects(id),period TEXT NOT NULL,version INTEGER NOT NULL,
 created INTEGER NOT NULL,actor TEXT NOT NULL,member TEXT NOT NULL,note TEXT NOT NULL,
 n INTEGER NOT NULL,summary TEXT NOT NULL,digest TEXT NOT NULL,payload BLOB NOT NULL,
 PRIMARY KEY(project,period,version)
);
CREATE TABLE IF NOT EXISTS scope_actions(
 seq INTEGER PRIMARY KEY AUTOINCREMENT,project TEXT NOT NULL,period TEXT NOT NULL,version INTEGER NOT NULL,
 report TEXT NOT NULL,basis TEXT NOT NULL,revision INTEGER NOT NULL,created INTEGER NOT NULL,
 actor TEXT NOT NULL,member TEXT NOT NULL,action TEXT NOT NULL,state TEXT NOT NULL,
 note TEXT NOT NULL,links TEXT NOT NULL,digest TEXT NOT NULL,
 UNIQUE(project,period,report,basis,revision),
 FOREIGN KEY(project,period,version) REFERENCES scope_plans(project,period,version)
);
CREATE INDEX IF NOT EXISTS scope_action_log ON scope_actions(project,period,seq);
"""


def actor(body, person):
    return required(body.get("actor"), 40, "请填写经办人"), person.id if person else ""


def plans(db, project):
    return [
        dict(r)
        for r in db.execute(
            """SELECT period,version,created,actor,n FROM scope_plans b
        WHERE project=? AND version=(SELECT max(version) FROM scope_plans a WHERE a.project=b.project AND a.period=b.period)
        ORDER BY period DESC""",
            (project,),
        )
    ]


def history(db, project, period):
    return [
        dict(r) | dict(summary=json.loads(r["summary"]))
        for r in db.execute(
            """SELECT version,n,created,actor,note,summary,digest FROM scope_plans WHERE project=? AND period=? ORDER BY version DESC""",
            (project, period),
        )
    ]


def head(db, project, period, version=None):
    if version is None:
        r = db.execute(
            "SELECT * FROM scope_plans WHERE project=? AND period=? ORDER BY version DESC LIMIT 1",
            (project, period),
        ).fetchone()
        if not r:
            return dict(date=period, version=0, rows=[], digest="", actor="", member="", created=0, note="")
    else:
        if type(version) is not int or version <= 0:
            raise ValueError("请选择清单版本")
        r = db.execute(
            "SELECT * FROM scope_plans WHERE project=? AND period=? AND version=?", (project, period, version)
        ).fetchone()
        if not r:
            raise ValueError("当前项目没有该期清单版本")
    try:
        rows = json.loads(zlib.decompress(r["payload"]))
    except (zlib.error, ValueError):
        raise ValueError("报表清单损坏，请恢复备份") from None
    data = dict(
        date=period, rows=rows, **{k: r[k] for k in ["version", "actor", "member", "created", "note"]}
    )
    if signature([project, data]) != r["digest"]:
        raise ValueError("报表清单校验不一致，请恢复备份")
    return data | dict(digest=r["digest"])


def publish(db, project, person, body, current, changes):
    if not changes["changes"]:
        raise ValueError("清单内容与当前版本相同")
    if body.get("stamp") != changes["digest"] or body.get("confirmed") is not True:
        raise ValueError("清单或当前版本已变化，请重新预览并确认")
    if changes["summary"].get("移出") and body.get("remove") is not True:
        raise ValueError("清单将移出原有报表，请单独确认")
    author, member = actor(body, person)
    period = current["date"]
    note = required(body.get("note", ""), 400, "请记录清单来源和本次调整依据")
    data = dict(
        date=period,
        rows=changes["rows"],
        version=current["version"] + 1,
        actor=author,
        member=member,
        created=int(time.time()),
        note=note,
    )
    db.execute(
        "INSERT INTO scope_plans VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            project,
            period,
            data["version"],
            data["created"],
            author,
            member,
            note,
            len(data["rows"]),
            json.dumps(changes["summary"], ensure_ascii=False),
            signature([project, data]),
            zlib.compress(json.dumps(changes["rows"], ensure_ascii=False).encode(), 4),
        ),
    )
    return dict(version=data["version"], date=period)


def unpack(row):
    item = dict(row)
    item["links"] = json.loads(item["links"])
    if signature({k: v for k, v in item.items() if k not in ("digest", "seq")}) != item["digest"]:
        raise ValueError("核验事件校验失败，请还原项目备份")
    return item


def last(db, project, period):
    return {
        (r["report"], r["basis"]): unpack(r)
        for r in db.execute(
            """SELECT * FROM scope_actions WHERE seq IN (SELECT max(seq) FROM scope_actions
        WHERE project=? AND period=? GROUP BY report,basis)""",
            (project, period),
        )
    }


def timeline(db, project, period, key):
    rows = db.execute(
        "SELECT * FROM scope_actions WHERE project=? AND period=? AND report=? ORDER BY seq DESC",
        (project, period, key),
    )
    return [{k: v for k, v in unpack(r).items() if k not in ("project", "member", "seq")} for r in rows]


def initial():
    return dict(revision=0, state="待关联", links={}, created=0, actor="", member="", note="", digest="")


def event(db, project, current, row, prior, who, action, state, note, links=None):
    data = dict(
        project=project,
        period=current["date"],
        version=current["version"],
        report=row["id"],
        basis=plan.basis(row),
        revision=prior["revision"] + 1,
        created=int(time.time()),
        actor=who[0],
        member=who[1],
        action=action,
        state=state,
        note=checked(note, 600),
        links=prior["links"] if links is None else links,
    )
    db.execute(
        """INSERT INTO scope_actions(project,period,version,report,basis,revision,created,actor,member,action,state,note,links,digest)
        VALUES(:project,:period,:version,:report,:basis,:revision,:created,:actor,:member,:action,:state,:note,:links,:digest)""",
        data | dict(digest=signature(data), links=json.dumps(data["links"], ensure_ascii=False)),
    )
    return data["revision"]


def independent(db, project, current, row, prior, who):
    def same(actor, member):
        return bool(who[1] and who[1] == member) or plan.keytext(actor) == plan.keytext(who[0])

    if same(prior["actor"], prior["member"]):
        raise ValueError("请由提交人以外的人员独立复核")
    # Verify all contributors whose links are being attested, even after reassignment.
    if any(same(link["actor"], link["member"]) for link in prior["links"].values()):
        raise ValueError("关联依据的经办人不能复核本表")
    owner = db.execute(
        "SELECT actor,member FROM scope_plans WHERE project=? AND period=? AND version=?",
        (project, current["date"], row["since"]),
    ).fetchone()
    if not owner or same(owner["actor"], owner["member"]):
        raise ValueError("请由范围定义人以外的人员复核")
