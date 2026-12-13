"""Persistent responsibility units below a stable quality-rule ticket."""

from __future__ import annotations
from collections import Counter
from datetime import date
import json
import time
from . import govern_evidence as proof, interview_form, interviews
from .etl_runtime import dump
from . import rule_conditions
from .workbench import checked
from .reconciliation import required

SCHEMA = """
CREATE TABLE IF NOT EXISTS govern_boards(
 family TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id),
 dimension TEXT NOT NULL, run TEXT NOT NULL REFERENCES quality_runs(id),
 creator TEXT NOT NULL, created INTEGER NOT NULL, updated INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS govern_project ON govern_boards(project,updated);
CREATE TABLE IF NOT EXISTS govern_rounds(
 run TEXT PRIMARY KEY REFERENCES quality_runs(id),family TEXT NOT NULL REFERENCES govern_boards(family),
 applied INTEGER NOT NULL, actor TEXT NOT NULL,member TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS govern_applied ON govern_rounds(family,applied);
CREATE TABLE IF NOT EXISTS govern_tasks(
 family TEXT NOT NULL REFERENCES govern_boards(family),
 code TEXT NOT NULL, ticket TEXT NOT NULL REFERENCES cases(id),
 version INTEGER NOT NULL, status TEXT NOT NULL, due TEXT NOT NULL,
 owner TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(family,code)
);
CREATE INDEX IF NOT EXISTS govern_parent ON govern_tasks(ticket,status);
CREATE TABLE IF NOT EXISTS govern_events(
 family TEXT NOT NULL,code TEXT NOT NULL,version INTEGER NOT NULL,
 at INTEGER NOT NULL,member TEXT NOT NULL,actor TEXT NOT NULL,event TEXT NOT NULL,
 note TEXT NOT NULL,run TEXT NOT NULL REFERENCES quality_runs(id),snapshot TEXT NOT NULL,
 PRIMARY KEY(family,code,version),FOREIGN KEY(family,code) REFERENCES govern_tasks(family,code)
);
CREATE INDEX IF NOT EXISTS govern_history_run ON govern_events(run,at);
"""
CAUSES = [
    "源数据问题",
    "取数映射问题",
    "产品问题",
    "口径理解差异",
    "校验规则问题",
    "历史报送差错",
    "手工台账缺失",
    "人工调整待核",
    "其他",
]
PHASES = ["待分派", "整改中", "待复测", "已核验"]
DEFAULT = dict(
    owner="",
    due="",
    cause="",
    analysis="",
    measure="",
    reference="",
    submitted="",
    author="",
    reviewer="",
    verified="",
    signed="",
    fileSha="",
    packet="",
    sender="",
    status=PHASES[0],
)


def read_board(db, r):
    return db.execute(
        "SELECT * FROM govern_boards WHERE family=? AND project=?", (r["family"], r["project"])
    ).fetchone()


def actor(body, person):
    return (person.name, person.id) if person else (required(body.get("actor"), 40, "请填写经办人"), "")


def text(value, n, label):
    v = required(value, n, "请填写" + label)
    if not v.isprintable():
        raise ValueError(label + "请使用单行纯文本")
    return v


def date_value(value):
    raw = text(value, 10, "计划完成日")
    try:
        if date.fromisoformat(raw).isoformat() == raw:
            return raw
    except ValueError:
        pass
    raise ValueError("计划完成日需为有效日期")


def read_task(db, r, key):
    board = read_board(db, r)
    row = db.execute(
        "SELECT data FROM govern_tasks WHERE family=? AND code=?", (r["family"], checked(key, 30))
    ).fetchone()
    if not row or not board:
        raise ValueError("本轮没有该分组整改记录")
    return json.loads(row[0])


def require_active(db, r):
    b = read_board(db, r)
    if not b or b["run"] != r["id"]:
        raise ValueError("请先同步本轮整改范围")
    return b


def write(db, r, item, who, event, note, at):
    action, member = who
    new = item["version"] == 0
    item.update(version=item["version"] + 1, updated=at)
    payload = dump(item)
    if new:
        db.execute(
            "INSERT INTO govern_tasks VALUES(?,?,?,?,?,?,?,?)",
            (
                r["family"],
                item["code"],
                item["ticket"],
                item["version"],
                item["status"],
                item["due"],
                item["owner"],
                payload,
            ),
        )
    elif (
        db.execute(
            """UPDATE govern_tasks SET version=?,status=?,due=?,owner=?,data=?
        WHERE family=? AND code=? AND version=?""",
            (
                item["version"],
                item["status"],
                item["due"],
                item["owner"],
                payload,
                r["family"],
                item["code"],
                item["version"] - 1,
            ),
        ).rowcount
        != 1
    ):
        raise ValueError("整改记录已更新，请刷新")
    db.execute(
        "INSERT INTO govern_events VALUES(?,?,?,?,?,?,?,?,?,?)",
        (r["family"], item["code"], item["version"], at, member, action, event, note, r["id"], payload),
    )


def history(db, r, key):
    entries = db.execute(
        """SELECT e.at,e.actor,e.version,e.event,e.note,q.revision,e.snapshot
        FROM govern_events e JOIN quality_runs q ON e.run=q.id WHERE e.family=? AND e.code=?
        AND q.project=? ORDER BY e.version DESC LIMIT 150""",
        (r["family"], key, r["project"]),
    )
    return [
        dict(
            at=e[0],
            actor=e[1],
            version=e[2],
            event=e[3],
            note=e[4],
            round=e[5],
            item=public(json.loads(e[6])),
        )
        for e in entries
    ]


def public(item):
    return {k: v for k, v in item.items() if k != "author"}


def items(db, r):
    return {
        v[0]: json.loads(v[1])
        for v in db.execute("SELECT code,data FROM govern_tasks WHERE family=?", (r["family"],))
    }


def next_run(db, latest, b):
    if not b:
        return latest
    return db.execute(
        """SELECT * FROM quality_runs WHERE family=? AND project=? AND state='ready'
      AND revision>(SELECT revision FROM quality_runs WHERE id=?) ORDER BY revision LIMIT 1""",
        (latest["family"], latest["project"], b["run"]),
    ).fetchone()


def counts(rows):
    total = Counter()
    today = interviews._today()
    for t in rows:
        total[t["status"]] += 1
        total["current"] += t["current"]
        total["alerts"] += t["current"] if t["level"] == "阻断" else 0
        total["overdue"] += int(bool(t["due"]) and t["due"] < today and t["status"] != "已核验")
    return dict(total)


def overview(db, r):
    b = read_board(db, r)
    target = next_run(db, r, b)
    rows = items(db, r) if b else {}
    compact = [
        {
            k: v
            for k, v in item.items()
            if k
            in (
                "code",
                "rule",
                "unit",
                "ticket",
                "field",
                "level",
                "current",
                "status",
                "owner",
                "due",
                "initial",
                "version",
                "sequence",
                "cause",
                "reopened",
                "unknown",
            )
        }
        for item in rows.values()
    ]
    compact.sort(
        key=lambda t: (t["status"] == "已核验", t["level"] != "阻断", -t["current"], t["unit"], t["rule"])
    )
    cfg = json.loads(r["config"])
    scope = proof.dimensions(cfg)
    summary = json.loads(r["summary"])
    return dict(
        board=dict(b) if b else None,
        latest=r["id"],
        revision=r["revision"],
        next=target["revision"] if target else 0,
        allowed=scope,
        suggested=next((k for k in scope if proof.SCOPE.search(k)), ""),
        chain=summary["coverage"]["chain"] and not rule_conditions.legacy(cfg["plan"], summary),
        causes=CAUSES,
        phases=PHASES,
        today=interviews._today(),
        rows=compact,
        counts=counts(rows.values()),
    )


def preview(service, db, latest, body):
    b = read_board(db, latest)
    target = next_run(db, latest, b)
    if not target:
        raise ValueError("已同步至最新一轮")
    if b and body.get("dimension", b["dimension"]) != b["dimension"]:
        raise ValueError("本组复测按首轮分派口径追踪，不能更换分组字段")
    field = b["dimension"] if b else checked(body.get("dimension", ""), 128)
    groups = proof.groups(service, target, field)
    if not b and not groups:
        raise ValueError("本轮没有待分派的异常")
    old = items(db, latest)
    if len(old.keys() | groups.keys()) > proof.LIMIT:
        raise ValueError("分组总数超限，请拆分计划")
    total = Counter()
    rows = []
    rules = {v["id"]: v for v in json.loads(target["config"])["plan"]["rules"]}
    for code, data in groups.items():
        action = "新增" if code not in old else "重新打开" if old[code]["status"] == "已核验" else "继续整改"
        if code in old and old[code]["status"] == "待复测":
            action = "退回整改"
        rule = rules[data["rule"]]
        rows.append(
            data
            | dict(
                code=code,
                action=action,
                prior=old[code]["current"] if code in old else 0,
                field=rule["field"],
                level=rule["level"],
            )
        )
        total[action] += 1
    for key, item in old.items():
        if key not in groups and item["current"]:
            rows.append(
                {k: item[k] for k in ("code", "rule", "unit", "field", "level")}
                | dict(
                    action="本轮无异常",
                    count=0,
                    prior=item["current"],
                    first=0,
                    unknown=0,
                    added=0,
                    recurrence=0,
                )
            )
            total["本轮无异常"] += 1
    token = interview_form.digest(
        [
            latest["project"],
            latest["id"],
            target["id"],
            target["sha"],
            field,
            groups,
            b["run"] if b else "",
            sorted((k, v["version"]) for k, v in old.items()),
        ]
    )
    return dict(
        state=state_digest(db, latest),
        run=target["id"],
        latest=latest["id"],
        revision=target["revision"],
        dimension=field,
        digest=token,
        counts=dict(total),
        rows=rows,
        issues=sum(x["count"] for x in rows),
        units=len({x["unit"] for x in rows}),
    )


def state_digest(db, run):
    b = read_board(db, run)
    target = next_run(db, run, b)
    versions = [
        list(row)
        for row in db.execute(
            "SELECT code,version FROM govern_tasks WHERE family=? ORDER BY code", (run["family"],)
        )
    ]
    return interview_form.digest(
        [b["run"] if b else None, [target["id"], target["sha"]] if target else None, versions]
    )


def validate_proposal(db, run, proposal):
    if state_digest(db, run) != proposal["state"]:
        raise ValueError("分组清单已变更，请重新研判")


def sync(db, latest, proposal, body, person):
    """Apply only the next edition. A skipped test could otherwise hide an intervening recurrence."""
    if body.get("confirmed") is not True or body.get("digest") != proposal["digest"]:
        raise ValueError("本轮分组、版本或派单已变化，请重新确认")
    b = read_board(db, latest)
    run = next_run(db, latest, b)
    if not run or run["id"] != proposal["run"]:
        raise ValueError("测试轮次已变化，请重新核对")
    at = int(time.time())
    who = actor(body, person)
    args = (run["family"], run["project"])
    if not b:
        db.execute(
            "INSERT INTO govern_boards VALUES(?,?,?,?,?,?,?)",
            (*args, proposal["dimension"], run["id"], who[0], at, at),
        )
    else:
        db.execute(
            "UPDATE govern_boards SET run=?,updated=? WHERE family=? AND project=?", (run["id"], at, *args)
        )
    db.execute("INSERT INTO govern_rounds VALUES(?,?,?,?,?)", (run["id"], run["family"], at, *who))
    tickets = dict(db.execute("SELECT rule,ticket FROM quality_hits WHERE run=?", (run["id"],)))
    old = items(db, run)
    live = {t["code"]: t for t in proposal["rows"] if t["count"]}
    for code in sorted(live.keys() | old.keys()):
        found = live.get(code)
        previous = old.get(code)
        n = found["count"] if found else 0
        if not previous:
            item = DEFAULT | dict(
                code=code,
                rule=found["rule"],
                unit=found["unit"],
                ticket=tickets[found["rule"]],
                field=found["field"],
                level=found["level"],
                anchor=run["id"],
                sequence=run["revision"],
                initial=n,
                version=0,
                reopened=0,
            )
            event = "建立分组"
        else:
            item = previous.copy()
            if n and (item["rule"], item["unit"]) != (found["rule"], found["unit"]):
                raise ValueError("分组标识冲突，请核实作者和来源")
            if n and item["status"] == "已核验":
                item.update(
                    DEFAULT
                    | dict(
                        owner=previous["owner"],
                        due=previous["due"],
                        status="整改中",
                        anchor=run["id"],
                        sequence=run["revision"],
                        initial=n,
                        reopened=previous["reopened"] + 1,
                    )
                )
                event = "复发重开"
            elif n and item["status"] == "待复测":
                item.update(status="整改中", submitted="", author="")
                event = "复测仍异常"
            elif not n and not item["current"]:
                continue
            else:
                event = "同步复测"
        item.update(current=n, unknown=found["unknown"] if found else 0)
        note = f"第 {run['revision']} 轮 · 同组 {n} 项异常"
        write(db, run, item, who, event, note, at)
    return overview(db, latest)
