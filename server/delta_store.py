"""Append-only investigation history. Only the pointer, inbox fields and current controls change."""

from __future__ import annotations
import json
import time
from uuid import uuid4
from . import batches, delta_facts, standard_spec, standards
from .reconciliation import required
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS delta_reports(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id),run TEXT NOT NULL REFERENCES batch_runs(id),
 family TEXT NOT NULL,view TEXT NOT NULL,current INTEGER NOT NULL,created INTEGER NOT NULL,updated INTEGER NOT NULL,
 state TEXT NOT NULL,title TEXT NOT NULL,owner TEXT NOT NULL,due TEXT NOT NULL,causes TEXT NOT NULL,
 size INTEGER NOT NULL,control INTEGER NOT NULL,high INTEGER NOT NULL,author TEXT NOT NULL,editor TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS delta_project ON delta_reports(project,updated DESC);
CREATE INDEX IF NOT EXISTS delta_controls ON delta_reports(family,control);
CREATE TABLE IF NOT EXISTS delta_versions(
 report TEXT NOT NULL REFERENCES delta_reports(id),revision INTEGER NOT NULL,created INTEGER NOT NULL,
 actor TEXT NOT NULL,member TEXT NOT NULL,op TEXT NOT NULL,state TEXT NOT NULL,note TEXT NOT NULL,receipt TEXT NOT NULL,
 digest TEXT NOT NULL,payload BLOB NOT NULL,PRIMARY KEY(report,revision)
);
CREATE TABLE IF NOT EXISTS delta_items(
 report TEXT NOT NULL REFERENCES delta_reports(id),run TEXT NOT NULL REFERENCES batch_runs(id),
 token TEXT NOT NULL,PRIMARY KEY(report,token)
);
CREATE INDEX IF NOT EXISTS delta_token ON delta_items(run,token);
CREATE TABLE IF NOT EXISTS delta_issues(
 report TEXT NOT NULL REFERENCES delta_reports(id),ticket TEXT NOT NULL REFERENCES cases(id),
 PRIMARY KEY(report,ticket)
);
CREATE INDEX IF NOT EXISTS delta_ticket ON delta_issues(ticket);
CREATE TABLE IF NOT EXISTS delta_publications(
 report TEXT NOT NULL,revision INTEGER NOT NULL,cause TEXT NOT NULL,kind TEXT NOT NULL,
 item TEXT NOT NULL REFERENCES knowledge(id),edition INTEGER NOT NULL,created INTEGER NOT NULL,
 method TEXT NOT NULL,preset TEXT NOT NULL,PRIMARY KEY(report,revision,cause,kind),
 FOREIGN KEY(report,revision) REFERENCES delta_versions(report,revision)
);
CREATE INDEX IF NOT EXISTS delta_published ON delta_publications(item);
CREATE TABLE IF NOT EXISTS trial_adoptions(
 project TEXT NOT NULL, report TEXT NOT NULL, revision INTEGER NOT NULL, version INTEGER NOT NULL,
 run TEXT NOT NULL UNIQUE REFERENCES extract_runs(id),payload TEXT NOT NULL, stamp TEXT NOT NULL,
 PRIMARY KEY(report,revision), UNIQUE(project,version),
 FOREIGN KEY(report,revision) REFERENCES delta_versions(report,revision),
 FOREIGN KEY(project,version) REFERENCES mapping_books(project,version)
);
CREATE TABLE IF NOT EXISTS trial_retests(
 project TEXT NOT NULL, report TEXT NOT NULL, revision INTEGER NOT NULL,
 batch TEXT PRIMARY KEY REFERENCES batch_runs(id),payload TEXT NOT NULL,stamp TEXT NOT NULL,
 FOREIGN KEY(report,revision) REFERENCES trial_adoptions(report,revision)
);
CREATE INDEX IF NOT EXISTS trial_checkups ON trial_retests(report,revision);
"""
HEAD = """SELECT d.*,v.digest,v.actor,json_extract(r.config,'$.name') batch,r.revision batchRevision,r.demo
 FROM delta_reports d JOIN delta_versions v ON d.id=v.report AND v.revision=d.current
 JOIN batch_runs r ON d.run=r.id AND d.project=r.project WHERE d.project=? """
EVENTS = "report,revision,created,actor,op,state,note,receipt,digest"
PENDING = {"待复核", "待专项核查"}
CLOSED = {"已验证", "已作废"}
STATES = ("草稿", "待复核", "待专项核查", "已退回", "已撤回", "待验证", "已验证", "已作废")


def get(db, project, key):
    row = db.execute(HEAD + "AND d.id=?", (project, required(key, 40, "请选择差异调查"))).fetchone()
    if not row:
        raise ValueError("当前项目找不到该差异调查")
    return row


def control(db, project, *, ticket="", family=""):
    if ticket:
        return db.execute(
            """SELECT count(*) FROM delta_reports d JOIN delta_issues i ON i.report=d.id
        WHERE d.project=? AND d.control=1 AND i.ticket=?""",
            (project, ticket),
        ).fetchone()[0]
    return db.execute(
        """SELECT count(*) FROM delta_reports d WHERE d.project=? AND d.control=1 AND
             (d.family=? OR EXISTS(SELECT 1 FROM trial_retests t JOIN batch_runs b ON b.id=t.batch
                 WHERE t.report=d.id AND t.project=d.project AND b.family=? AND b.state='ready'))""",
        (project, family, family),
    ).fetchone()[0]


def require_clear(db, project, *, ticket="", family=""):
    count = control(db, project, ticket=ticket, family=family)
    if count:
        raise ValueError(f"尚有 {count} 份差异调查未完成复核或验证，请到差异调查核实")


def gate(db, run, checks):
    if not json.loads(run["review"]):
        n = control(db, run["project"], family=run["family"])
        if n:
            checks.append(dict(label="差异调查", status="block", note=f"{n} 份已提报调查尚未完成复核与验证"))
    return checks


def actor(body, person):
    return person.name if person else standards.actor(body)


def head(row, person):
    out = {k: row[k] for k in row.keys() if k not in ("editor", "causes")}
    out.update(causes=json.loads(row["causes"]), mine=not person or row["editor"] == person.id)
    return out


def inbox(db, project, body, person):
    q = checked(body.get("q", ""), 96).casefold()
    state = checked(body.get("state", ""), 24)
    source = checked(body.get("family", ""), 44)
    ticket = checked(body.get("ticket", ""), 44)
    items = []
    total = active = high = reviews = 0
    sql = HEAD
    args = [project]
    if source:
        sql += " AND d.family=?"
        args.append(source)
    if ticket:
        sql += " AND EXISTS(SELECT 1 FROM delta_issues i WHERE i.report=d.id AND i.ticket=?)"
        args.append(ticket)
    for row in db.execute(sql + " ORDER BY d.control DESC,d.high DESC,d.updated DESC,d.rowid DESC", args):
        high += int(row["control"] and row["high"])
        active += row["control"]
        reviews += int(row["state"] in PENDING)
        if state and not (state == row["state"] or state == "待办理" and row["control"]):
            continue
        if (
            q
            and q
            not in " ".join(row[k] for k in ("id", "title", "owner", "author", "batch", "causes")).casefold()
        ):
            continue
        total += 1
        if len(items) < 200:
            items.append(head(row, person))
    return dict(total=total, items=items, active=active, high=high, reviews=reviews)


def packet(db, report, revision):
    r = db.execute(
        "SELECT * FROM delta_versions WHERE report=? AND revision=?", (report, revision)
    ).fetchone()
    if not r:
        raise ValueError("调查版本不存在")
    data = standards.unpack(r["payload"])
    if r["digest"] != standard_spec.digest([*[r[s] for s in EVENTS.split(",")[:-1]], r["member"], data]):
        raise ValueError("调查记录校验失败，请核对项目备份")
    return data


def independent(db, key, person):
    return (
        not person
        or not db.execute(
            """SELECT 1 FROM delta_versions WHERE report=?
        AND member=? AND op IN ('save','submit')""",
            (key, person.id),
        ).fetchone()
    )


def detail(service, db, project, row, person, body):
    key = row["id"]
    revision = body.get("revision", row["current"])
    if type(revision) is not int or not 1 <= revision <= row["current"]:
        raise ValueError("调查版本不存在")
    d = packet(db, key, revision)
    facts = d["facts"]
    if facts["run"]["id"] != row["run"]:
        raise ValueError("调查批次与调查版本不一致")
    history = [
        dict(r)
        for r in db.execute(
            f"SELECT {EVENTS} FROM delta_versions WHERE report=? ORDER BY revision DESC", (key,)
        )
    ]
    warning = ""
    try:
        later = delta_facts.compare_later(service, db, project, facts, proof=d["proof"])
    except ValueError as e:
        later = None
        warning = str(e)
    from . import delta_mapping, trial_transfer, trial_retest

    receipts = trial_retest.receipts(db, key, revision)
    corrected = None
    if receipts and not d.get("verification") and revision == row["current"]:
        active = trial_retest.active(receipts, revision)
        if len(active) == 2 and active[1]["state"] == "ready":
            try:
                corrected = delta_facts.compare_later(
                    service, db, project, facts, replacement=active[1]["batch"], proof=d["proof"]
                )
            except ValueError as e:
                warning = str(e)
    return dict(
        **d,
        trialCorrection=corrected,
        trialEligible=trial_transfer.eligible(d["proof"]),
        trialEdition=trial_transfer.receipt(db, key, revision),
        trialRetests=receipts,
        liveMapping=delta_mapping.latest_changes(db, project, facts, d["proof"]),
        record=head(row, person),
        revision=revision,
        history=history,
        independent=independent(db, key, person),
        later=later,
        warning=warning,
        corrections=delta_facts.replacements(db, project, facts)
        if d["proof"]["form"]["route"] == "更正基准复测"
        else [],
        tickets=delta_facts.live_issues(db, project, facts),
    )


def unique(db, project, facts):
    for f in facts["items"]:
        prior = db.execute(
            """SELECT d.id FROM delta_items i JOIN delta_reports d ON d.id=i.report WHERE
          d.project=? AND i.run=? AND i.token=? AND d.state<>'已作废'""",
            (project, facts["run"]["id"], f["ref"]),
        ).fetchone()
        if prior:
            raise ValueError(
                f"本版本已有调查 {prior['id'][:8].upper()} 包含这行，请从调查记录继续或移除重复项"
            )


def available(db, project, run):
    latest = db.execute(
        """SELECT * FROM batch_runs WHERE family=? AND project=? AND state NOT IN ('failed','cancelled')
        ORDER BY revision DESC LIMIT 1""",
        (run["family"], project),
    ).fetchone()
    if not latest or latest["state"] != "ready":
        raise ValueError("请待本批次正在进行的复测结束后继续")
    if json.loads(latest["review"]):
        raise ValueError("已签收的批次只读。需补充调查时，请另起核对批次保留原签收依据")
    return latest


def old_version(db, project, body):
    key = checked(body.get("id", ""), 40)
    if not key:
        return None
    row = get(db, project, key)
    if (
        type(body.get("version")) is not int
        or body["version"] != row["current"]
        or body.get("digest") != row["digest"]
    ):
        raise ValueError("调查版本已更新，请刷新后核对")
    return row


def write(db, project, row, data, body, person, state, op):
    who = actor(body, person)
    member = person.id if person else ""
    now = int(time.time())
    facts, proof = data["facts"], data["proof"]
    run = facts["run"]
    note = checked(body.get("note", ""), 1200)
    receipt = checked(body.get("receipt", ""), 240)
    form = proof["form"]
    if not form["title"]:
        raise ValueError("请填写调查标题")
    high = bool(proof["high"] or row and row["high"])
    needs_control = state not in CLOSED and bool(op == "submit" or row and row["control"])
    editing = op in ("submit", "save")
    if row is None:
        key = uuid4().hex
        revision = 1
        unique(db, project, facts)
        db.execute(
            """INSERT INTO delta_reports VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                key,
                project,
                run["id"],
                run["family"],
                run["view"],
                revision,
                now,
                now,
                state,
                form["title"],
                form["owner"],
                form["due"],
                standard_spec.dump(form["causes"]),
                len(facts["items"]),
                needs_control,
                high,
                who,
                member,
            ),
        )
        db.executemany(
            "INSERT INTO delta_items VALUES(?,?,?)", [(key, run["id"], d["ref"]) for d in facts["items"]]
        )
        db.executemany("INSERT INTO delta_issues VALUES(?,?)", [(key, v["id"]) for v in facts["links"]])
    else:
        key = row["id"]
        revision = row["current"] + 1
        db.execute(
            """UPDATE delta_reports SET current=?,updated=?,state=?,title=?,owner=?,due=?,causes=?,
        control=?,high=?,author=?,editor=? WHERE id=?""",
            (
                revision,
                now,
                state,
                form["title"],
                form["owner"],
                form["due"],
                standard_spec.dump(form["causes"]),
                needs_control,
                high,
                who if editing else row["author"],
                member if editing else row["editor"],
                key,
            ),
        )
    values = [key, revision, now, who, op, state, note, receipt]
    digest = standard_spec.digest([*values, member, data])
    db.execute(
        "INSERT INTO delta_versions VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (key, revision, now, who, member, op, state, note, receipt, digest, standards.pack(data)),
    )
    if editing:
        if "trialReply" in form:
            db.execute(
                "INSERT INTO material_uses VALUES(?,?,?)",
                (form["trialReply"]["id"], key + ":" + str(revision), "取数补访答复"),
            )
        db.executemany(
            "INSERT INTO material_uses VALUES(?,?,?)",
            [
                (s["source"]["id"], key + ":" + str(revision), "回放源表 · " + str(i))
                for i, s in enumerate(form.get("replayRef", {}).get("bindings", []))
            ],
        )
        db.executemany(
            "INSERT INTO material_uses VALUES(?,?,?)",
            [
                (s["id"], key + ":" + str(revision), "试算源表 · " + str(i))
                for i, s in enumerate(proof.get("trialTrace", {}).get("sources", []))
            ],
        )
        db.executemany(
            "INSERT INTO material_uses VALUES(?,?,?)",
            [
                (s["material"], key + ":" + str(revision), "字段核对 · " + s["stage"])
                for s in proof.get("fieldTrace", {}).get("sources", [])
            ],
        )
        db.executemany(
            "INSERT INTO material_uses VALUES(?,?,?)",
            [
                (t["material"], key + ":" + str(revision), "调查" + str(i))
                for i, t in enumerate(form["references"])
                if t["material"]
            ],
        )
    batches.log(
        db, run["id"], who, "差异调查 · " + state, key[:8].upper() + " · " + str(len(facts["items"])) + " 项"
    )
    return head(get(db, project, key), person)
