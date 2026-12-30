"""Deployment inventory, project issue ledger and append-only activity log."""

import datetime
import json
import os
import time
from uuid import uuid4
from . import deploy, issue_closure, team
from .workbench import checked


def _ticket(row):
    return {k: row[k] for k in ("id", "version", "created", "updated")} | json.loads(row["content"])


def _items(db, rows):
    items = [_ticket(r) for r in rows]
    for item in items:
        returned = db.execute(
            """SELECT p.id,json_extract(p.summary,'$.scene') scene FROM pg_cases k
             JOIN pg_receipts p ON p.id=k.receipt JOIN cases c ON k.ticket=c.id AND p.project=c.project
             WHERE k.ticket=? ORDER BY p.created DESC,p.rowid DESC LIMIT 1""",
            (item["id"],),
        ).fetchone()
        if returned:
            item["pgRef"] = dict(returned)
        if item["task"] or returned:
            continue
        from . import trial_cases, scope_returns

        returned_scope = scope_returns.link(db, item["id"])
        if returned_scope:
            item["scopeRef"] = returned_scope
            continue

        trial = trial_cases.link(db, item["id"])
        if trial:
            item["trialRef"] = trial
            continue
        link = db.execute(
            """SELECT k.external,i.label tracker,s.line,json_extract(k.base,'$.area') area,
                        json_extract(k.base,'$.round') round,json_extract(k.base,'$.opened') opened
                        FROM issue_keys k JOIN issue_imports i ON k.last_import=i.id AND k.project=i.project
                        JOIN issue_snapshots s ON s.run=i.id AND s.ticket=k.ticket WHERE k.ticket=?""",
            (item["id"],),
        ).fetchone()
        if link:
            item["externalRef"] = dict(link)
            continue
        comparison = db.execute(
            """SELECT d.baseline,d.current,d.item AS 'group',a.version source,b.version target
           FROM policy_comparison_events d JOIN cases c ON d.ticket=c.id AND c.project=d.project
           JOIN catalog_assets a ON a.id=d.baseline AND a.project=d.project
           JOIN catalog_assets b ON b.id=d.current AND b.project=d.project
           WHERE d.ticket=? ORDER BY d.seq DESC LIMIT 1""",
            (item["id"],),
        ).fetchone()
        if comparison:
            item["policyRef"] = dict(comparison)
            continue
        definition = db.execute(
            """SELECT h.asset id,f.address term,v.version,f.status FROM customer_cases h
           JOIN customer_versions v ON v.id=h.asset JOIN customer_fields f ON f.asset=v.id AND f.address=h.address
           JOIN cases c ON c.id=h.ticket AND c.project=v.project WHERE h.ticket=?""",
            (item["id"],),
        ).fetchone()
        if definition:
            item["customerRef"] = dict(definition)
            continue
        receipt = db.execute(
            """SELECT r.id collection, json_extract(r.reply,'$.asset') id, json_extract(r.reply,'$.version') version
            FROM collection_cases k JOIN customer_collections r ON r.id=k.source
            JOIN cases c ON c.id=k.ticket AND c.project=r.project WHERE k.ticket=?""",
            (item["id"],),
        ).fetchone()
        if receipt:
            item["customerRef"] = dict(receipt) | dict(term="", status="采集缺口")
            continue
        batch = db.execute(
            """SELECT b.id, b.revision FROM batch_hits h JOIN batch_runs b ON h.run=b.id
               WHERE h.ticket=? ORDER BY b.revision DESC LIMIT 1""",
            (item["id"],),
        ).fetchone()
        if batch:
            item["batchRun"] = dict(batch)
            studies = db.execute(
                """SELECT d.id,d.state,d.title,d.control FROM delta_issues i JOIN delta_reports d
               ON d.id=i.report JOIN cases c ON c.id=i.ticket AND d.project=c.project WHERE i.ticket=? AND d.state<>'已作废'
               ORDER BY d.control DESC,d.updated DESC""",
                (item["id"],),
            ).fetchall()
            if studies:
                item["deltaRefs"] = [dict(d) for d in studies]
    return items


def write_ticket(db, key, d, now, create=False, project=None, *, trial_review=None, scope_review=None):
    if not create and d["status"] == "已关闭":
        from . import delta_store

        owner = db.execute("SELECT project FROM cases WHERE id=?", (key,)).fetchone()
        if owner:
            delta_store.require_clear(db, owner[0], ticket=key)
            from . import trial_cases

            trial_cases.guard(db, key, trial_review)
            from . import scope_returns

            scope_returns.guard(db, key, scope_review)
    if d["status"] != "已关闭":
        d.pop("closure", None)
    log = {
        k: d[k]
        for k in ("actor", "owner", "status", "note", "priority", "due", "retest", "title", "category")
    }
    d["history"].append(log | {"time": now})
    if create:
        db.execute(
            "INSERT INTO cases VALUES(?,?,1,?,?,?)",
            (key, project, now, now, json.dumps(d, ensure_ascii=False)),
        )
    else:
        db.execute(
            "UPDATE cases SET version=version+1,updated=?,content=? WHERE id=?",
            (now, json.dumps(d, ensure_ascii=False), key),
        )


def capture(db, project, task, kind, result, now, *, reused=()):
    from .findings import collect

    findings = collect(kind, result)
    result.pop("_findingData", None)

    def rows():
        for idx, f in enumerate(findings):
            if idx in reused:
                continue
            d = (
                dict(
                    actor="检测智能体",
                    owner="待分派",
                    task=task,
                    status="待处理",
                    due="",
                    note="",
                    retest="",
                    history=[],
                )
                | f
            )
            d["title"] = d["title"].strip()[:140]
            d["evidence"] = d["evidence"].strip()[:4000]
            d["history"] = [
                {
                    k: d[k]
                    for k in (
                        "actor",
                        "owner",
                        "status",
                        "note",
                        "priority",
                        "due",
                        "retest",
                        "title",
                        "category",
                    )
                }
                | {"time": now}
            ]
            yield f"{task}-{idx}", project, now, now, json.dumps(d, ensure_ascii=False)

    db.executemany("INSERT OR IGNORE INTO cases VALUES (?,?,1,?,?,?)", rows())
    db.execute("INSERT OR IGNORE INTO indexed_tasks VALUES (?)", (task,))


def backfill(db):
    for row in db.execute(
        "SELECT project,id,kind,result,created FROM tasks WHERE status in ('waiting','done') AND id NOT IN (SELECT id FROM indexed_tasks)"
    ):
        capture(db, row["project"], row["id"], row["kind"], json.loads(row["result"]), row["created"])


def _require_project(db, project):
    if not db.execute("SELECT 1 FROM projects WHERE id=?", (project,)).fetchone():
        raise ValueError("项目不存在")


def filters(project, body):
    from .report import CST

    cond = ["c.project=?"]
    params = [project]
    for k in ["status", "category", "task", "owner", "priority"]:
        value = checked(body.get(k, ""), 60)
        if value:
            cond.append(f"json_extract(content,'$.{k}')=?")
            params.append(value)
    q = checked(body.get("q", ""), 200)
    if q:
        # A short external reference such as 001 must not match a random UUID
        # or the Unix seconds embedded in the activity log. Search values, not JSON keys.
        cond.append(
            """(
             lower(c.id)=lower(?) OR lower(substr(c.id,1,8)||substr(c.id,33))=lower(?) OR
             (? AND instr(lower(c.id),lower(?))>0) OR
             instr(lower(i.label),lower(?))>0 OR
             EXISTS (SELECT 1 FROM json_tree(c.content) t
               WHERE t.type='text' AND (? OR t.key NOT IN ('task','retest','id','sha','digest'))
               AND instr(lower(t.atom),lower(?))>0) OR
             EXISTS (SELECT 1 FROM json_each(k.base) b WHERE b.type='text' AND instr(lower(b.atom),lower(?))>0))"""
        )
        params.extend([q, q, len(q) >= 8, q, q, len(q) >= 8, q, q])
    channel = checked(body.get("channel", ""), 30)
    if channel:
        if channel == "external":
            cond.append("k.ticket IS NOT NULL")
        elif channel == "scope":
            cond.append("EXISTS(SELECT 1 FROM scope_returns r WHERE r.ticket=c.id AND r.project=c.project)")
        elif channel == "trial":
            cond.append("EXISTS(SELECT 1 FROM trial_case_keys r WHERE r.ticket=c.id AND r.project=c.project)")
        elif channel == "pg":
            cond.append(
                "EXISTS(SELECT 1 FROM pg_cases h JOIN pg_receipts p ON p.id=h.receipt WHERE p.project=c.project AND h.ticket=c.id)"
            )
        elif channel == "policy":
            cond.append(
                "EXISTS(SELECT 1 FROM policy_comparison_events d WHERE d.project=c.project AND d.ticket=c.id)"
            )
        elif channel == "local":
            cond.append("k.ticket IS NULL")
        elif channel == "product":
            cond.append("EXISTS(SELECT 1 FROM product_signals p WHERE p.project=c.project AND p.ticket=c.id)")
        else:
            raise ValueError("来源筛选无效")
    if body.get("overdue") is True:
        cond.append(
            """json_extract(content,'$.status')!='已关闭' AND json_extract(content,'$.due')!='' AND json_extract(content,'$.due')<?"""
        )
        params.append(datetime.datetime.now(CST).date().isoformat())
    return (
        """ FROM cases c LEFT JOIN issue_keys k ON c.id=k.ticket AND c.project=k.project
        LEFT JOIN issue_imports i ON i.id=k.last_import AND c.project=i.project WHERE """
        + " AND ".join(cond),
        params,
    )


def case_list(service, body):
    query, params = filters(checked(body.get("project"), 50), body)
    page = body.get("page", 1)
    if type(page) is not int or not 1 <= page <= 10000000:
        raise ValueError("页数无效")
    with service.db() as db:
        db.execute("BEGIN")
        _require_project(db, params[0])
        total = db.execute("SELECT count(*)" + query, params).fetchone()[0]
        rows = db.execute(
            "SELECT c.*" + query + " ORDER BY c.updated DESC,c.rowid DESC LIMIT 25 OFFSET ?",
            params + [(page - 1) * 25],
        )
        owners = [
            r[0]
            for r in db.execute(
                """SELECT DISTINCT json_extract(content,'$.owner') owner FROM cases WHERE project=? ORDER BY owner LIMIT 2000""",
                (params[0],),
            )
        ]
        return dict(items=_items(db, rows), total=total, owners=owners)


def overview(service, project):
    with service.db() as db:
        _require_project(db, project)
        row = db.execute(
            """SELECT COUNT(*) total,
            count(*) FILTER (WHERE json_extract(content,'$.status')='已关闭' AND ifnull(json_extract(content,'$.closure.kind'),'')!='') closed,
            count(*) FILTER (WHERE json_extract(content,'$.priority')='高' AND (json_extract(content,'$.status')!='已关闭' OR ifnull(json_extract(content,'$.closure.kind'),'')='')) high,
            count(*) FILTER (WHERE json_extract(content,'$.category')='产品问题') product
            FROM cases WHERE project=?""",
            (project,),
        ).fetchone()
        recent = db.execute(
            "SELECT * FROM cases WHERE project=? ORDER BY updated DESC,rowid DESC LIMIT 50", (project,)
        )
        batch = db.execute(
            """SELECT count(DISTINCT family) total,
                count(*) FILTER(WHERE state IN ('queued','running','stopping')) running,
                count(DISTINCT CASE WHEN review<>'{}' THEN family END) signed
                FROM batch_runs WHERE project=?""",
            (project,),
        ).fetchone()
        return dict(caseStats=dict(row), cases=_items(db, recent), batchStats=dict(batch))


def cases(service, project):
    with service.db() as db:
        _require_project(db, project)
        rows = db.execute(
            "SELECT id,version,created,updated,content FROM cases WHERE project=? ORDER BY updated DESC,rowid DESC",
            (project,),
        )
        return [{k: r[k] for k in r.keys() if k != "content"} | json.loads(r["content"]) for r in rows]


def record(service, body, person=None):
    project = checked(body.get("project"), 50)
    key = checked(body.get("id", ""), 40)
    data = {
        k: checked(body.get(k, ""), limit)
        for k, limit in {
            "title": 140,
            "category": 15,
            "task": 50,
            "owner": 40,
            "priority": 10,
            "status": 10,
            "due": 10,
            "note": 2000,
            "evidence": 4000,
            "retest": 50,
            "actor": 40,
        }.items()
    }
    if data["category"] not in ["数据问题", "产品问题", "实施问题", "口径问题"]:
        raise ValueError("请选择问题分类")
    if not data["owner"] or not data["title"] or not data["actor"]:
        raise ValueError("请填写标题、经办人与责任人")
    if data["priority"] not in ["高", "中", "低"] or data["status"] not in [
        "待处理",
        "修复中",
        "待复测",
        "待复核",
        "已关闭",
    ]:
        raise ValueError("优先级或进展状态无效")
    if data["due"]:
        try:
            datetime.date.fromisoformat(data["due"])
        except ValueError:
            raise ValueError("请填写有效的截止日期") from None
    if data["status"] == "已关闭" and not data["note"]:
        raise ValueError("关闭问题前请填写复测结论")
    now = int(time.time())
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        _require_project(db, project)
        for k in ["task", "retest"]:
            if data[k]:
                t = db.execute(
                    "SELECT status FROM tasks WHERE id=? AND project=?", (data[k], project)
                ).fetchone()
                if not t or (k == "retest" and t["status"] not in ("done", "waiting")):
                    raise ValueError("请选择本项目已生成结果的任务")
        log = []
        closure = None
        if not key and data["status"] == issue_closure.CLOSED:
            issue_closure.require_team(db, project)
            if team.enabled(db):
                raise ValueError("请先登记问题，再由另一位成员核实关闭")
        if key:
            old = db.execute("SELECT * FROM cases WHERE id=? AND project=?", (key, project)).fetchone()
            if not old or type(body.get("version")) is not int or body["version"] != old["version"]:
                raise ValueError("此问题已更新，请刷新后重试")
            if data["status"] == "已关闭":
                from . import delta_store

                delta_store.require_clear(db, project, ticket=key)
                from . import trial_cases

                trial_cases.guard(db, key)
                from . import scope_returns

                scope_returns.guard(db, key)
            before = json.loads(old["content"])
            if before["retest"] != data["retest"]:
                from . import scope_returns

                if scope_returns.link(db, key):
                    raise ValueError("请通过送测退回记录提交新材料，不能改挂其他任务")
            if before["task"] != data["task"] or before["evidence"] != data["evidence"]:
                raise ValueError("原始任务证据不可修改")
            log = before["history"]
            if data["status"] == issue_closure.CLOSED:
                if before["status"] != issue_closure.CLOSED:
                    issue_closure.require_team(db, project)
                closure = (
                    before.get("closure")
                    if before["status"] == issue_closure.CLOSED
                    else issue_closure.assess(
                        db,
                        project,
                        key,
                        before,
                        data,
                        person,
                        body.get("exception", ""),
                        body.get("scopeReason", ""),
                    )
                )
        log.append(
            {
                k: data[k]
                for k in (
                    "category",
                    "actor",
                    "status",
                    "owner",
                    "note",
                    "retest",
                    "due",
                    "priority",
                    "title",
                )
            }
            | {"time": now}
            | ({"closure": closure} if closure else {})
        )
        content = json.dumps(
            data | ({"closure": closure} if closure else {}) | dict(history=log), ensure_ascii=False
        )
        if key:
            db.execute(
                "UPDATE cases SET version=version+1,updated=?,content=? WHERE id=?", (now, content, key)
            )
        else:
            key = uuid4().hex
            db.execute("INSERT INTO cases VALUES(?,?,1,?,?,?)", (key, project, now, now, content))
        return _ticket(db.execute("SELECT * FROM cases WHERE id=?", (key,)).fetchone())


def inventory(service, project):
    if project not in {p["id"] for p in service.projects()}:
        raise ValueError("项目不存在")
    root = service.root / project
    local = dict(current="", previous="", error="")
    if (root / "sandbox-app" / "active.json").exists():
        try:
            local["current"] = deploy.preview(root)["version"]
            state = json.loads((root / "sandbox-app" / "active.json").read_text("utf-8"))
            if state.get("previous"):
                deploy._verify_sample(
                    root / "sandbox-app", deploy._checked(state["previous"], deploy.VERSION, "回滚版本号")
                )
                local["previous"] = state["previous"]
        except (ValueError, OSError):
            local["error"] = "本地记录或制品校验失败"
    # Inventory deliberately excludes usernames, hosts, private key and artifact paths.
    remote = []
    error = ""
    config = os.environ.get("RESOFT_DEPLOY_CONFIG")
    if config:
        try:
            targets = json.loads(deploy._trusted_file(config).read_text("utf-8"))["targets"]
            for alias, value in targets.items():
                if value["project"] == project:
                    remote.append(
                        dict(
                            alias=deploy._checked(alias, deploy.ALIAS, "环境名"),
                            requireProof=value.get("requireProof", True) is not False,
                            versions=[
                                deploy._checked(v, deploy.VERSION, "版本号") for v in value["artifacts"]
                            ],
                        )
                    )
        except (OSError, KeyError, TypeError, ValueError, AttributeError):
            error = "目标清单不可用，请检查服务端配置"
    return dict(local=local, remote=remote, error=error)
