"""Acceptance policy per release. Only counts cross project boundaries."""

from __future__ import annotations

import json
import time
from . import knowledge
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS product_rounds(
 item TEXT REFERENCES knowledge(id),cycle INTEGER,mode TEXT NOT NULL,release TEXT NOT NULL,
 created INTEGER,criteria TEXT NOT NULL,floors TEXT NOT NULL,closed INTEGER NOT NULL DEFAULT 0,
 decision TEXT NOT NULL DEFAULT '',totals TEXT NOT NULL DEFAULT '',
 PRIMARY KEY(item,cycle)
);
CREATE TABLE IF NOT EXISTS product_trials(
 item TEXT,cycle INTEGER,project TEXT,version INTEGER,record TEXT NOT NULL,
 PRIMARY KEY(item,cycle,project,version),
 FOREIGN KEY(item,cycle,project,version) REFERENCES product_feedback(item,cycle,project,version),
 FOREIGN KEY(item,cycle) REFERENCES product_rounds(item,cycle)
);
"""
MODES = {"any": "代表项目回访", "all": "全项目回访", "proof": "全项目逐项实测"}
TABLES = {"extract": "extract_runs", "quality": "quality_runs", "batch": "batch_runs", "pg": "pg_receipts"}
RESULTS = ("通过", "未通过", "未执行")
ENVIRONMENTS = ("集成测试", "用户验收", "预生产", "受控复核")
ARCHIVE_NOTE = "已有项目证据失效，请通知相关项目复测并重新回访"


def start(db, key, cycle, release, body):
    mode = checked(body.get("policy", "any"), 10)
    if mode not in MODES:
        raise ValueError("请选择验收方式")
    criteria, floors = [], {}
    if mode == "proof":
        data = body.get("criteria")
        if not isinstance(data, list) or not 1 <= len(data) <= 12:
            raise ValueError("逐项实测需列出 1 至 12 项验收条件")
        criteria = [checked(item, 400) for item in data]
        if not all(criteria) or len(set(criteria)) != len(criteria):
            raise ValueError("验收条件不能为空或重复")
        row = db.execute("SELECT project FROM knowledge WHERE id=?", (key,)).fetchone()
        knowledge.screen(db, "\n".join(criteria), row["project"] if row else None)
        # The run tables are append-only. Timestamps alone cannot distinguish two
        # operations in the same second. These counters never leave the server.
        floors = {
            kind: db.execute(f"SELECT coalesce(max(rowid),0) FROM {table}").fetchone()[0]
            for kind, table in TABLES.items()
        }
    elif body.get("criteria"):
        raise ValueError("请使用逐项实测登记验收条件")
    db.execute(
        """INSERT INTO product_rounds(item,cycle,mode,release,created,criteria,floors)
          VALUES(?,?,?,?,?,?,?)""",
        (
            key,
            cycle,
            mode,
            release,
            int(time.time()),
            json.dumps(criteria, ensure_ascii=False),
            json.dumps(floors),
        ),
    )


def policy(db, key, cycle):
    row = db.execute("SELECT * FROM product_rounds WHERE item=? AND cycle=?", (key, cycle)).fetchone()
    if row:
        return dict(row) | {k: json.loads(row[k]) for k in ("criteria", "floors")}
    # Released databases prior to 0.27 used representative feedback.
    return dict(mode="any", criteria=[], floors={}, release="", created=0, closed=0, decision="", totals="")


class Evidence:
    """Cache each project's latest revision inventory for one consistent DB read."""

    def __init__(self, db):
        self.db = db
        self.cache = {}

    def _build(self, project):
        from . import dossier_sources as ds, trace_proof

        proof = trace_proof.Proof(self.db, project)
        entries = {}
        for kind, table in TABLES.items():
            ids = {
                r["id"]: r["rowid"]
                for r in self.db.execute(f"SELECT id,rowid FROM {table} WHERE project=?", (project,))
            }
            if not ids:
                continue
            candidates = (
                ds._pg_returns(self.db, project, proof)
                if kind == "pg"
                else ds._runs(self.db, project, kind, proof)
            )
            for row in candidates:
                entries[row["key"]] = (kind, ids[row["id"]], row)
        return entries

    def list(self, project, rule):
        from . import dossier_sources as ds

        if project not in self.cache:
            self.cache[project] = self._build(project)
        items = {}
        for key, (kind, position, row) in self.cache[project].items():
            blocks = []
            if row["sample"]:
                blocks.append("演练数据不能作为正式依据")
            if position <= rule["floors"][kind]:
                blocks.append("早于本轮提验，请重新执行")
            blocks.extend(row["blocks"])
            blocks.extend(row["warnings"])
            items[key] = row | dict(label=ds.TYPES[row["kind"]], blocks=blocks)
        return items

    def matches(self, project, rule, record):
        if not record or len(record.get("results", [])) != len(rule["criteria"]):
            return False
        if record["build"] != rule["release"]:
            return False
        current = self.list(project, rule)
        for r in record["results"]:
            if r["state"] != "通过":
                return False
            ev = current.get(r["key"])
            if not ev or ev["blocks"] or r["id"] != ev["id"] or r["digest"] != ev["digest"]:
                return False
        return True


def candidates(db, project, key, cycle, status):
    rule = policy(db, key, cycle)
    if status != "待验收" or rule["mode"] != "proof" or rule["closed"]:
        raise ValueError("仅在逐项实测期间选择成果")
    if not db.execute("SELECT 1 FROM product_signals WHERE item=? AND project=?", (key, project)).fetchone():
        raise ValueError("请先登记本项目受影响范围")
    items = list(Evidence(db).list(project, rule).values())
    items.sort(key=lambda i: (bool(i["blocks"]), -i["updated"], i["id"]))
    return dict(items=items, environments=ENVIRONMENTS)


def _verify(service, db, project, proofs):
    from . import dossier_sources

    try:
        dossier_sources.check_files(service, db, project, proofs)
    except (ValueError, OSError, KeyError) as exc:
        raise ValueError("验证成果或材料校验失败，请复核原件或重新执行") from exc


def trial(service, db, project, key, cycle, version, state, body):
    rule = policy(db, key, cycle)
    data = body.get("trial")
    if rule["mode"] != "proof":
        if data is not None:
            raise ValueError("本轮使用项目回访，无需提交实测清单")
        return
    if not isinstance(data, dict) or body.get("ref") or body.get("kind"):
        raise ValueError("逐项实测需为每个验收条件登记结论")
    build = checked(data.get("build", ""), 60)
    if build != rule["release"] or data.get("verified") is not True:
        raise ValueError("请核对实测版本与本轮目标版本一致并确认")
    environment = checked(data.get("environment", ""), 20)
    if environment not in ENVIRONMENTS:
        raise ValueError("请选择实际验证环境")
    results = data.get("results")
    if not isinstance(results, list) or len(results) != len(rule["criteria"]):
        raise ValueError("请补齐每项验收条件的实测结论")
    evidence = Evidence(db).list(project, rule)
    selected = {}
    snapshot = []
    for index, (entry, criterion) in enumerate(zip(results, rule["criteria"]), 1):
        if not isinstance(entry, dict) or entry.get("state") not in RESULTS:
            raise ValueError("请选择逐项验收结果")
        result = entry["state"]
        item = dict(criterion=criterion, state=result)
        if result == "通过":
            e = evidence.get(checked(entry.get("key", ""), 152))
            if not e or e["digest"] != entry.get("digest") or e["blocks"]:
                raise ValueError(f"第 {index} 项需关联本项目本轮有效成果，请核对最新版本")
            selected[e["key"]] = e
            item.update(
                {
                    k: e[k]
                    for k in (
                        "key",
                        "id",
                        "kind",
                        "digest",
                        "title",
                        "label",
                        "summary",
                        "revision",
                        "updated",
                    )
                }
            )
        elif entry.get("key") or entry.get("digest"):
            raise ValueError("请在回访说明中记录未通过原因")
        snapshot.append(item)
    verdicts = {x["state"] for x in snapshot}
    if (state == "通过" and verdicts != {"通过"}) or (state == "未通过" and "未通过" not in verdicts):
        raise ValueError("逐项验收结论与本轮结果不一致")
    _verify(service, db, project, selected.values())
    record = dict(build=build, environment=environment, results=snapshot)
    db.execute(
        "INSERT INTO product_trials VALUES(?,?,?,?,?)",
        (key, cycle, project, version, json.dumps(record, ensure_ascii=False)),
    )


# The counts below are the only output consumed outside the source project.
def latest(db, key, cycle):
    return list(
        db.execute(
            """SELECT f.*, t.record FROM product_feedback f
        LEFT JOIN product_trials t USING(item,cycle,project,version)
        WHERE f.item=? AND f.cycle=? AND f.version=(
          SELECT max(v.version) FROM product_feedback v
          WHERE v.item=f.item AND v.cycle=f.cycle AND v.project=f.project
        )""",
            (key, cycle),
        )
    )


def count_projects(db, key):
    return db.execute("SELECT count(DISTINCT project) FROM product_signals WHERE item=?", (key,)).fetchone()[
        0
    ]


def tally(db, key, cycle, rule, feedback, inventory, project="", *, verify=None):
    """Re-read evidence at acceptance. Never disclose other projects' names or evidence details."""
    from .dossier_sources import signature

    total = count_projects(db, key)
    local = next((f for f in feedback if f["project"] == project), None)
    local_version = local["version"] if local else 0
    own = local["state"] if local else ""
    if rule["closed"]:
        fixed = json.loads(rule["totals"])
        return fixed | dict(
            response=own, feedbackVersion=local_version, newProjects=max(0, total - fixed["scope"])
        )
    pending = total - len(feedback)
    criteria = [dict(title=s, passed=0, failed=0, untested=pending, stale=0) for s in rule["criteria"]]
    passed = failed = stale = 0
    for f in feedback:
        who = f["project"]
        trial = json.loads(f["record"]) if f["record"] else None
        if f["state"] != "通过":
            failed += 1
        elif rule["mode"] == "proof" and not inventory.matches(who, rule, trial):
            stale += 1
            if project == who:
                own = "待重验"
        else:
            if verify is not None and rule["mode"] == "proof":
                current = inventory.list(who, rule)
                proofs = {r["key"]: current[r["key"]] for r in trial["results"]}
                try:
                    _verify(verify, db, who, proofs.values())
                except ValueError:
                    raise ValueError(ARCHIVE_NOTE) from None
            passed += 1
        if criteria:
            items = trial["results"] if trial else []
            current = inventory.list(who, rule)
            for i, c in enumerate(criteria):
                entry = items[i] if i < len(items) else {}
                if entry.get("state") == "通过":
                    ev = current.get(entry["key"])
                    valid = ev and ev["digest"] == entry["digest"] and not ev["blocks"]
                    c["passed" if valid else "stale"] += 1
                elif entry.get("state") == "未通过":
                    c["failed"] += 1
                else:
                    c["untested"] += 1
    ready = bool(passed and not failed and not stale and (rule["mode"] == "any" or pending == 0))
    counts = dict(
        scope=total,
        passed=passed,
        failed=failed,
        pending=pending,
        stale=stale,
        ready=ready,
        criteria=criteria,
    )
    # Concurrent replies and new signals do not increment knowledge.version.
    token = signature([key, cycle, counts, sum(f["version"] for f in feedback)])
    return counts | dict(response=own, feedbackVersion=local_version, stamp=token, newProjects=0)


def public(rule, counts):
    return dict(
        policy=rule["mode"],
        label=MODES[rule["mode"]],
        started=rule["created"],
        closed=rule["closed"],
        decision=rule["decision"],
        **counts,
    )


def finish(service, db, key, cycle, accepted, body):
    rule = policy(db, key, cycle)
    counts = tally(
        db, key, cycle, rule, latest(db, key, cycle), Evidence(db), verify=service if accepted else None
    )
    if accepted:
        if counts["stale"]:
            raise ValueError(ARCHIVE_NOTE)
        if not counts["ready"]:
            if rule["mode"] != "any" and counts["pending"]:
                raise ValueError("本轮须全部涉及项目回访通过，当前仍有项目未提交")
            raise ValueError("当前轮次需要项目回访通过，存在失败项时请退回研发")
        if (rule["mode"] != "any" or "roundStamp" in body) and counts["stamp"] != body.get("roundStamp"):
            raise ValueError("验收范围或回访记录已更新，请刷新并核对后再验收")
    fixed = {k: v for k, v in counts.items() if k not in {"response", "feedbackVersion", "newProjects"}}
    db.execute(
        """UPDATE product_rounds SET closed=?,decision=?,totals=? WHERE item=? AND cycle=? AND closed=0""",
        (
            int(time.time()),
            "已验收" if accepted else "退回研发",
            json.dumps(fixed, ensure_ascii=False),
            key,
            cycle,
        ),
    )


def waiting(db, project, search, limit):
    inventory = Evidence(db)
    pending = 0
    for r in db.execute(
        """SELECT k.id,k.updated,json_extract(k.content,'$.title') title,json_extract(k.content,'$.release') rel,
       p.cycle,f.state,t.record,b.mode
       FROM knowledge k JOIN product_plans p ON p.item=k.id
       LEFT JOIN product_rounds b ON b.item=k.id AND b.cycle=p.cycle
       LEFT JOIN product_feedback f ON f.item=k.id AND f.cycle=p.cycle AND f.project=? AND
          f.version=(SELECT max(v.version) FROM product_feedback v WHERE v.item=k.id AND v.project=? AND v.cycle=p.cycle)
       LEFT JOIN product_trials t ON t.item=k.id AND t.cycle=p.cycle AND t.project=f.project AND t.version=f.version
       WHERE json_extract(k.content,'$.status')='待验收'
       AND EXISTS (SELECT 1 FROM product_signals s WHERE s.item=k.id AND s.project=?)
       AND (coalesce(f.state,'')!='通过' OR b.mode='proof')
       AND (?='' OR instr(lower(json_extract(k.content,'$.title')||' '||k.id||' '||json_extract(k.content,'$.release')),?)>0)
       ORDER BY k.updated DESC,k.id""",
        (project, project, project, search, search),
    ):
        current = r["state"]
        if current == "通过":
            rule = policy(db, r["id"], r["cycle"])
            if inventory.matches(project, rule, json.loads(r["record"]) if r["record"] else None):
                continue
            action = "成果待重验"
        else:
            action = "回访未通过" if current else ("逐项实测" if r["mode"] == "proof" else "项目回访")
        yield r, action
        pending += 1
        if pending >= limit:
            break
