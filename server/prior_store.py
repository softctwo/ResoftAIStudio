"""Two-person release of a small, versioned contract from an accepted Mapping."""

from __future__ import annotations

import json
import time
from uuid import uuid4

from . import agent_review, prior_contract, standard_spec as spec
from .reconciliation import required
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS mapping_precedents (
 id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),version INTEGER NOT NULL,
 scene TEXT NOT NULL,asset TEXT NOT NULL REFERENCES customer_versions(id),
 product TEXT NOT NULL,edition TEXT NOT NULL,topic TEXT NOT NULL,
 creator TEXT NOT NULL,actor TEXT NOT NULL,created INTEGER NOT NULL,state TEXT NOT NULL,
 token TEXT NOT NULL,payload TEXT NOT NULL,
 FOREIGN KEY(project,version) REFERENCES mapping_books(project,version)
);
CREATE INDEX IF NOT EXISTS prior_catalog ON mapping_precedents(state,product,topic,edition);
CREATE INDEX IF NOT EXISTS prior_owner ON mapping_precedents(project,version,scene);
CREATE TABLE IF NOT EXISTS precedent_events (
 item TEXT NOT NULL REFERENCES mapping_precedents(id),step INTEGER NOT NULL,created INTEGER NOT NULL,
 member TEXT NOT NULL,actor TEXT NOT NULL,state TEXT NOT NULL,note TEXT NOT NULL,
 PRIMARY KEY(item,step)
);
"""
RIGHTS = {
    "priorIndex": "share",
    "priorPreview": "share",
    "priorSubmit": "share",
    "priorView": "share",
    "priorDecide": "publish",
    "priorStop": "share",
}
WRITES = {"priorSubmit", "priorDecide", "priorStop"}
PENDING, ACTIVE, RETURNED, STOPPED = "待复核", "已发布", "已退回", "已停用"


def view(row):
    return {
        k: row[k]
        for k in (
            "id",
            "version",
            "scene",
            "asset",
            "product",
            "edition",
            "topic",
            "actor",
            "created",
            "state",
            "token",
        )
    }


def payload(row):
    data = json.loads(row["payload"])
    if row["token"] != spec.digest(data) or any(
        row[k] != data["source"][k]
        for k in ("project", "version", "scene", "asset", "product", "edition", "topic")
    ):
        raise ValueError("验收参考摘要不符，请联系项目管理员")
    return data


def index(db, project, body):
    from . import interviews

    version = body.get("version")
    if type(version) is not int or version < 1:
        raise ValueError("请选取已归档版本")
    book, _ = interviews._load(db, project, version)
    tid = checked(body.get("target", ""), 200)
    from . import prior_composition

    scenes = [
        dict(id=k, label=s[2], owner=s[4], target=s[1], lanes=prior_composition.outline(book, k))
        for k, (_, s) in book.scenes.items()
        if s[1] == tid
    ]
    receipts = [
        dict(r)
        for r in db.execute(
            """SELECT r.id,r.number,c.received,c.reference FROM dossier_records r
        JOIN dossier_receipts c ON c.record=r.id AND c.project=r.project
        WHERE r.project=? AND r.stage='项目验收' AND r.scope='client' AND r.sample=0 AND c.decision='已签收'
        ORDER BY r.number DESC""",
            (project,),
        )
    ]
    assets = [
        dict(r)
        for r in db.execute(
            "SELECT id,system,version FROM customer_versions WHERE project=? ORDER BY system,version DESC",
            (project,),
        )
    ]
    items = [
        view(r)
        for r in db.execute(
            "SELECT id,version,scene,asset,product,edition,topic,actor,created,state,token FROM mapping_precedents WHERE project=? ORDER BY rowid DESC",
            (project,),
        )
    ]
    versions = [
        r[0]
        for r in db.execute(
            "SELECT version FROM mapping_books WHERE project=? ORDER BY version DESC", (project,)
        )
    ]
    return dict(scenes=scenes, assets=assets, receipts=receipts, items=items, versions=versions)


def prepare(db, project, body):
    from . import interviews

    version = body.get("version")
    if type(version) is not int or version < 1:
        raise ValueError("请选取已归档版本")
    book, _ = interviews._load(db, project, version)
    tid = required(body.get("target", ""), 200)
    sid = required(body.get("scene", ""), 200, "请选择一个已验收场景")
    asset = required(body.get("asset", ""), 40, "请指定验收所用字典")
    tags = prior_contract.tags(db, body)
    dependencies = []
    if sid in book.combinations:
        from . import prior_composition

        public, details, dependencies = prior_composition.payload(
            db, project, book, tid, sid, asset, tags, body.get("systems", [])
        )
    else:
        if body.get("systems"):
            raise ValueError("单表参考无需配置其他系统")
        public, details = prior_contract.content(db, project, book, tid, sid, asset)
    proof = prior_contract.evidence(db, project, body, version, asset, sid)
    from . import prior_lab

    if prior_lab.example(proof["sha"]):
        if tags["topic"] != "DEMO.LOAN":
            raise ValueError("合成验收记录仅可在 DEMO.LOAN 演练中使用")
        details["practice"] = True
    if proof["record"]:
        for d in dependencies:
            prior_contract.internal(db, project, proof["record"], version, d["asset"], sid)
    source = dict(
        project=project, version=version, target=tid, scene=sid, asset=asset, book=book.digest, **tags
    )
    if dependencies:
        source["systems"] = dependencies
    return dict(source=source, public=public, details=details, proof=proof)


def log(db, key, person, actor, state, note):
    step = db.execute("SELECT COUNT(*) FROM precedent_events WHERE item=?", (key,)).fetchone()[0] + 1
    db.execute(
        "INSERT INTO precedent_events VALUES (?,?,?,?,?,?,?)",
        (key, step, int(time.time()), person, actor, state, note),
    )


def submit(db, project, body, person, op):
    data = prepare(db, project, body)
    token = spec.digest(data)
    if op == "priorPreview":
        return dict(token=token, details=data["details"], proof=data["proof"], source=data["source"])
    if body.get("authorized") is not True or body.get("accepted") is not True or body.get("token") != token:
        raise ValueError("请先核对预览并确认原件验收范围、脱敏内容和共享授权")
    who, actor = agent_review.identity(person, body)
    note = required(body.get("note", ""), 400, "请填写内部授权依据及验收范围")
    s = data["source"]
    if db.execute(
        """SELECT 1 FROM mapping_precedents WHERE project=? AND version=? AND scene=?
        AND product=? AND edition=? AND topic=? AND state IN (?,?)""",
        (project, s["version"], s["scene"], s["product"], s["edition"], s["topic"], PENDING, ACTIVE),
    ).fetchone():
        raise ValueError("该场景与产品版本已有参考，请先核实或停用原记录")
    key = uuid4().hex
    db.execute(
        "INSERT INTO mapping_precedents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            key,
            project,
            s["version"],
            s["scene"],
            s["asset"],
            s["product"],
            s["edition"],
            s["topic"],
            who,
            actor,
            int(time.time()),
            PENDING,
            token,
            spec.dump(data),
        ),
    )
    log(db, key, who, actor, PENDING, note)
    return dict(id=key, state=PENDING)


def decide(db, project, body, person, op):
    key = required(body.get("id", ""), 40)
    r = db.execute("SELECT * FROM mapping_precedents WHERE project=? AND id=?", (project, key)).fetchone()
    if not r:
        raise ValueError("当前项目找不到此验收参考")
    data = payload(r)
    if op == "priorView":
        events = [
            dict(e)
            for e in db.execute(
                "SELECT actor,state,created,note FROM precedent_events WHERE item=? ORDER BY step", (key,)
            )
        ]
        return view(r) | dict(
            details=data["details"], source=data["source"], proof=data["proof"], events=events
        )
    if body.get("token") != r["token"] or body.get("state") != r["state"]:
        raise ValueError("验收参考状态已变化，请刷新")
    who, actor = agent_review.identity(person, body)
    note = required(body.get("note", ""), 400, "请填写复核或停用原因")
    if op == "priorStop":
        if r["state"] not in (PENDING, ACTIVE) or not (
            who == r["creator"] or person and "publish" in person.rights(project)
        ):
            raise ValueError("仅原提报人或复核岗可停用待复核或已发布的参考")
        state = STOPPED
    else:
        state = checked(body.get("decision", ""), 10)
        if r["state"] != PENDING or state not in (RETURNED, ACTIVE):
            raise ValueError("请检查待复核状态及复核结论")
        if who == r["creator"] or agent_review.ident(actor) == agent_review.ident(r["actor"]):
            raise ValueError("请由另一位复核人核对验收原件和共享授权")
        if state == ACTIVE:
            if body.get("authorized") is not True or body.get("accepted") is not True:
                raise ValueError("请确认已核对验收结论、适用范围及脱敏授权")
            if not data["proof"]["record"] and body.get("sha") != data["proof"]["sha"]:
                raise ValueError("需由复核人重新选取验收原件核对摘要")
            if spec.digest(prepare(db, project, data["source"] | data["proof"])) != r["token"]:
                raise ValueError("验收依据已变化，不能发布")
    db.execute("UPDATE mapping_precedents SET state=? WHERE id=?", (state, key))
    log(db, key, who, actor, state, note)
    return dict(id=key, state=state)


def operate(db, project, op, body, person):
    if person:
        person.require(project, RIGHTS[op])
    if op == "priorIndex":
        return index(db, project, body)
    if op in ("priorPreview", "priorSubmit"):
        return submit(db, project, body, person, op)
    return decide(db, project, body, person, op)


def stop_receipt(db, project, record, member, actor):
    """A withdrawn handover invalidates pending and published material in the same transaction."""
    keys = [
        r[0]
        for r in db.execute(
            """SELECT id FROM mapping_precedents WHERE project=?
        AND json_extract(payload,'$.proof.record')=? AND state IN (?,?)""",
            (project, record, PENDING, ACTIVE),
        )
    ]
    for key in keys:
        db.execute("UPDATE mapping_precedents SET state=? WHERE id=?", (STOPPED, key))
        log(db, key, member, actor, STOPPED, "原项目验收单已作废")
