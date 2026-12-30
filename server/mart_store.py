"""Versioned project plans, one-use previews and frozen evidence for mart tests."""

from __future__ import annotations

from collections import Counter
import json
import secrets
import time
from uuid import uuid4

from . import dbx_connector as cx, mart_checks as qc, operations, standards
from .analysis_tools import _report
from .bootstrap import install
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS mart_permits(
 token TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),who TEXT NOT NULL,
 kind TEXT NOT NULL,expires INTEGER NOT NULL,payload BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS mart_log(
 id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),actor TEXT NOT NULL,
 created INTEGER NOT NULL,profile TEXT NOT NULL,view TEXT NOT NULL,scope TEXT NOT NULL,
 operation TEXT NOT NULL,scanned INTEGER NOT NULL,returned INTEGER NOT NULL,proof TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS mart_log_project ON mart_log(project,created);
CREATE TABLE IF NOT EXISTS mart_plans(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id),name TEXT NOT NULL,revision INTEGER NOT NULL,
 profile TEXT NOT NULL,actor TEXT NOT NULL,created INTEGER NOT NULL,digest TEXT NOT NULL,data BLOB NOT NULL,
 UNIQUE(project,name,revision));
CREATE TABLE IF NOT EXISTS mart_runs(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id), actor TEXT NOT NULL,
 created INTEGER NOT NULL,completed INTEGER NOT NULL DEFAULT 0, profile TEXT NOT NULL, name TEXT NOT NULL,
 day TEXT NOT NULL,batch TEXT NOT NULL,mode TEXT NOT NULL,demo INTEGER NOT NULL,
 family TEXT NOT NULL,parent TEXT NOT NULL,state TEXT NOT NULL,step TEXT NOT NULL,
 issues INTEGER NOT NULL DEFAULT 0,groups INTEGER NOT NULL DEFAULT 0,blockers INTEGER NOT NULL DEFAULT 0,
 digest TEXT NOT NULL DEFAULT '',config BLOB NOT NULL,results BLOB);
CREATE INDEX IF NOT EXISTS mart_runs_project ON mart_runs(project,created);
CREATE INDEX IF NOT EXISTS mart_runs_family ON mart_runs(project,family,created);
CREATE TABLE IF NOT EXISTS mart_tickets(
 project TEXT NOT NULL REFERENCES projects(id),family TEXT NOT NULL,business TEXT NOT NULL,
 ticket TEXT UNIQUE NOT NULL REFERENCES cases(id),last TEXT NOT NULL REFERENCES mart_runs(id),
 PRIMARY KEY(project,family,business));
"""
COLUMNS = "id,actor,created,completed,profile,name,day,batch,mode,demo,parent,state,step,issues,groups,blockers,digest"


def init(db):
    install(db, SCHEMA)
    db.execute("""UPDATE mart_runs SET state='failed',step='服务中断，未出具结论，请重新提交'
                WHERE state IN ('queued','running','stopping')""")
    db.execute("DELETE FROM mart_permits WHERE expires<=?", (int(time.time()),))


def permit(db, project, who, kind, data, *, parents=()):
    nonce = secrets.token_hex(32)
    now = int(time.time())
    db.execute("DELETE FROM mart_permits WHERE expires<=?", (now,))
    if parents:
        # Reusing a group should make it recent in the same 12-entry pool.
        # Only our internal eviction order changes. The token, lifetime,
        # owner and evidence remain fixed. The immediately selected group
        # must still exist after the (potentially slow) schema inspection.
        recent = list(parents[-9:])  # root, up to four follow-ups and four splits
        now = int(time.time())  # the initial delete may have waited for a writer
        for parent in recent:
            moved = db.execute(
                """UPDATE mart_permits SET rowid=(SELECT MAX(rowid)+1 FROM mart_permits)
                WHERE token=? AND project=? AND who=? AND kind='group' AND expires>?""",
                (parent, project, who, now),
            )
            if parent == recent[-1] and not moved.rowcount:
                raise ValueError("原分组已过期，请重新查询汇总")
        data = dict(data, _parents=recent)
    db.execute(
        """DELETE FROM mart_permits WHERE token IN (SELECT token FROM mart_permits
        WHERE project=? AND who=? ORDER BY rowid DESC LIMIT -1 OFFSET 11)""",
        (project, who),
    )
    db.execute(
        "INSERT INTO mart_permits VALUES(?,?,?,?,?,?)",
        (cx.digest(nonce), project, who, kind, now + 600, standards.pack(data)),
    )
    return nonce


def consume(db, project, who, kind, body):
    token = cx.digest(checked(body.get("token"), 80))
    db.execute("BEGIN IMMEDIATE")
    row = db.execute(
        """SELECT payload FROM mart_permits WHERE token=? AND project=? AND who=? AND kind=? AND expires>?""",
        (token, project, who, kind, int(time.time())),
    ).fetchone()
    if body.get("confirmed") is not True or not row:
        raise ValueError("请本人重新预览并确认，预览仅限本项目、10 分钟内使用一次")
    db.execute("DELETE FROM mart_permits WHERE token=?", (token,))
    return standards.unpack(row[0])


def group(db, project, who, key):
    # A parent result can be used for more than one detail preview. This
    # handle grants no data access and cannot be redeemed as a query.
    row = db.execute(
        """SELECT payload FROM mart_permits WHERE token=? AND project=? AND who=? AND kind='group' AND expires>?""",
        (cx.digest(key), project, who, int(time.time())),
    ).fetchone()
    if not row:
        raise ValueError("分组已过期或不属于当前项目和操作人，请重新查询")
    return standards.unpack(row[0])


def query_log(db, project, actor, preview, result):
    key = uuid4().hex
    db.execute(
        "INSERT INTO mart_log VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            key,
            project,
            actor,
            int(time.time()),
            preview["profile"],
            preview["view"],
            json.dumps(preview["scope"]),
            preview["plan"]["operation"],
            result["scanned"],
            result["total"],
            result["digest"],
        ),
    )
    return key


def contract(cfg):
    """A new ETL batch may be re-tested. Day, coverage, evidence and formulas must stay fixed."""
    return cx.digest(
        {
            **cfg,
            "name": "",
            "scope": {**cfg["scope"], "batch": ""},
            "bindings": [dict(b, sql="") for b in cfg["bindings"]],
        }
    )


def draft(cfg):
    items = []
    for b in cfg["bindings"]:
        item = {k: b[k] for k in ("id", "unit", "fields")}
        item["rules"] = [
            r
            for group in b["checks"][1:]
            if not group["book"]
            for r in group["plan"]["rules"]
        ]
        item["books"] = [
            {k: g["book"][k] for k in ("id", "digest")}
            | dict(
                columnMap=g.get("columnMap", {}),
                confirmed=True,
                manual=len(g["book"]["manual"]),
            )
            for g in b["checks"]
            if g["book"]
        ]
        items.append(item)
    raw = {
        k: cfg[k]
        for k in ("profile", "stamp", "name", "scope", "mode", "options", "metrics")
    }
    return dict(
        **raw,
        bindings=items,
        history={
            layer: {k: h[k] for k in ("source", "sha", "fields", "unit")}
            for layer, h in cfg["history"].items()
        },
    )


def save(db, project, actor, cfg):
    raw = draft(cfg)
    digest = cx.digest(raw)
    db.execute("BEGIN IMMEDIATE")
    last = db.execute(
        "SELECT id,revision,digest FROM mart_plans WHERE project=? AND name=? ORDER BY revision DESC LIMIT 1",
        (project, cfg["name"]),
    ).fetchone()
    if last and last["digest"] == digest:
        return dict(id=last["id"], revision=last["revision"], existing=True)
    key = uuid4().hex
    revision = last["revision"] + 1 if last else 1
    db.execute(
        "INSERT INTO mart_plans VALUES(?,?,?,?,?,?,?,?,?)",
        (
            key,
            project,
            cfg["name"],
            revision,
            cfg["profile"],
            actor,
            int(time.time()),
            digest,
            standards.pack(raw),
        ),
    )
    return dict(id=key, revision=revision, existing=False)


def get_plan(db, project, key):
    row = db.execute(
        "SELECT data,digest FROM mart_plans WHERE project=? AND id=?", (project, key)
    ).fetchone()
    if not row:
        raise ValueError("未找到当前项目的联测方案")
    raw = standards.unpack(row["data"])
    if cx.digest(raw) != row["digest"]:
        raise ValueError("联测方案摘要不一致")
    return raw


def get(db, project, key, full=False):
    row = db.execute(
        f"SELECT {'*' if full else COLUMNS} FROM mart_runs WHERE project=? AND id=?",
        (project, checked(key, 40)),
    ).fetchone()
    if not row:
        raise ValueError("当前项目中找不到该联测批次")
    return row


def receipt(row):
    return {k: row[k] for k in COLUMNS.split(",")} | dict(demo=bool(row["demo"]))


def catalog(db, project):
    plans = [
        dict(r)
        for r in db.execute(
            """SELECT id,profile,name,revision,actor,created,digest FROM mart_plans WHERE project=?
                    ORDER BY created DESC,rowid DESC LIMIT 100""",
            (project,),
        )
    ]
    runs = [
        receipt(r)
        for r in db.execute(
            f"""SELECT {COLUMNS} FROM mart_runs WHERE project=?
                      ORDER BY created DESC,rowid DESC LIMIT 100""",
            (project,),
        )
    ]
    logs = [
        dict(r) | dict(scope=json.loads(r["scope"]))
        for r in db.execute(
            """SELECT * FROM mart_log WHERE project=?
                      ORDER BY created DESC,rowid DESC LIMIT 30""",
            (project,),
        )
    ]
    return dict(plans=plans, runs=runs, logs=logs)


def enqueue(db, project, actor, cfg):
    key = uuid4().hex
    family = contract(cfg)
    db.execute("BEGIN IMMEDIATE")
    if (
        db.execute(
            "SELECT count(*) FROM mart_runs WHERE state IN ('queued','running','stopping')"
        ).fetchone()[0]
        >= 3
    ):
        raise ValueError("已有三轮联测在执行，请稍后提交")
    if db.execute(
        "SELECT 1 FROM mart_runs WHERE project=? AND state IN ('queued','running','stopping')",
        (project,),
    ).fetchone():
        raise ValueError("本项目已有联测在执行，请等待当前批次结束")
    last = None
    for prior in db.execute(
        """SELECT id FROM mart_runs WHERE project=? AND family=? AND state='done'
                       ORDER BY created DESC,rowid DESC""",
        (project, family),
    ):
        _, data = unpack(get(db, project, prior["id"], True))
        if not data.get("overflow"):
            last = prior
            break
    db.execute(
        """INSERT INTO mart_runs(id,project,actor,created,profile,name,day,batch,mode,demo,family,parent,
                          state,step,config) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'queued','等待沙箱执行',?)""",
        (
            key,
            project,
            actor,
            int(time.time()),
            cfg["profile"],
            cfg["name"],
            cfg["scope"]["day"],
            cfg["scope"]["batch"],
            cfg["mode"],
            int(cfg["demo"]),
            family,
            last[0] if last else "",
            standards.pack(cfg),
        ),
    )
    return receipt(get(db, project, key))


def unpack(row):
    if row["state"] != "done":
        raise ValueError("该批次尚无完整结果")
    cfg = standards.unpack(row["config"])
    data = standards.unpack(row["results"])
    if cx.digest([row["project"], row["id"], cfg, data]) != row["digest"]:
        raise ValueError("联测底稿摘要校验失败，请检查备份")
    return cfg, data


def _task(db, row, cfg, results):
    summary = f"{row['day']} · 批次 {row['batch']} · {len(results['issues'])} 项异常，归并 {len(results['traces'])} 组待核"
    result = _report(
        "test",
        "集市与报送联测",
        summary,
        [
            ("已检环节", len(results["stages"])),
            ("阻断项", results["blockers"]),
            ("制度版本", results["books"]),
        ],
        ["检查环节", "记录 / 键", "检查项次", "异常项", "结果"],
        [
            [s[k] for k in ("title", "rows", "checked", "issues", "state")]
            for s in results["stages"]
        ],
        ["读取同一快照", "执行已配置检查", "回到集市与报送联测查看内部底稿"],
        len(results["issues"]),
        "范围限本次配置，需业务复核。",
    )
    db.execute(
        """INSERT INTO tasks(id,project,batch,kind,title,created,status,issues,summary,filename,prompt,payload,result)
              VALUES(?,?,?,'test',?,?,'done',?,?,?,?,?,?)""",
        (
            row["id"],
            row["project"],
            row["id"],
            "集市联测 · " + cfg["name"],
            row["created"],
            len(results["issues"]),
            summary,
            "test.md",
            "",
            json.dumps({"martId": row["id"]}),
            json.dumps(result, ensure_ascii=False),
        ),
    )
    db.execute("INSERT INTO indexed_tasks VALUES(?)", (row["id"],))


def _changes(db, row, results):
    before = {}
    if row["parent"]:
        _, prior = unpack(get(db, row["project"], row["parent"], True))
        before = prior["traces"]
    now = results["traces"]
    delta = Counter()
    for k, t in now.items():
        status = "持续" if k in before else "新增" if row["parent"] else "首次检出"
        t["change"] = status
        delta[status] += 1
    missing = sorted(before.keys() - now.keys())
    if missing:
        delta["本轮未检出"] = len(missing)
    results["changes"] = dict(delta)
    results["absent"] = [
        dict(
            group=k,
            key=before[k]["key"],
            first=before[k]["first"],
            hits=before[k]["hits"],
        )
        for k in missing
    ]


def complete(db, row, cfg, results):
    overflow = results.get("overflow")
    if overflow:
        for trace in results["traces"].values():
            trace["change"] = "抽样"
        results["changes"] = {}
        results["absent"] = []
    else:
        _changes(db, row, results)
    if not cfg["demo"] and not overflow:
        _task(db, row, cfg, results)
    digest = cx.digest([row["project"], row["id"], cfg, results])
    step = "已保存抽样，须按机构拆分续跑" if overflow else "已完成"
    db.execute(
        """UPDATE mart_runs SET state='done',step=?,completed=?,issues=?,groups=?,blockers=?,digest=?,results=?
                 WHERE id=?""",
        (
            step,
            int(time.time()),
            len(results["issues"]),
            len(results["traces"]),
            results["blockers"],
            digest,
            standards.pack(results),
            row["id"],
        ),
    )


def tickets(db, row):
    return {
        r["business"]: dict(
            id=r["ticket"], status=r["status"], owner=r["owner"], last=r["last"]
        )
        for r in db.execute(
            """SELECT m.business,m.ticket,m.last,json_extract(c.content,'$.status') status,json_extract(c.content,'$.owner') owner
        FROM mart_tickets m JOIN cases c ON c.id=m.ticket AND c.project=m.project WHERE m.project=? AND m.family=?""",
            (row["project"], row["family"]),
        )
    }


def handoff(db, project, actor, body):
    db.execute("BEGIN IMMEDIATE")
    row = get(db, project, body.get("id"), True)
    if row["demo"]:
        raise ValueError("演练数据不得写入项目问题台账")
    if body.get("digest") != row["digest"] or body.get("confirmed") is not True:
        raise ValueError("请确认联测底稿与派单依据")
    _, preview = unpack(row)
    if preview.get("overflow"):
        raise ValueError("本轮只保存了抽样，请按机构拆分续跑后再派单")
    family = row["family"]
    current = None
    for prior in db.execute(
        """SELECT id FROM mart_runs WHERE project=? AND family=? AND state='done'
                       ORDER BY rowid DESC""",
        (project, family),
    ):
        _, data = unpack(get(db, project, prior["id"], True))
        if not data.get("overflow"):
            current = prior
            break
    if not current or current[0] != row["id"]:
        raise ValueError("已有新一轮同口径联测，请从最新结果派单")
    cfg, results = unpack(row)
    group = checked(body.get("group"), 64)
    track = results["traces"].get(group)
    if not track:
        raise ValueError("未找到该组异常")
    linked = tickets(db, row).get(group)
    if linked and linked["last"] == row["id"]:
        return dict(id=linked["id"], existing=True)
    category = checked(body.get("category"), 16)
    owner = checked(body.get("owner", ""), 40) or "待分派"
    note = checked(body.get("note", ""), 600)
    if category not in ("数据问题", "口径问题", "实施问题", "产品问题"):
        raise ValueError("请选择本次问题分类")
    now = int(time.time())
    items = [i for i in results["issues"] if i["group"] == group]
    ticket = (
        linked["id"]
        if linked
        else f"{row['id']}-{list(results['traces']).index(group)}"
    )
    if linked:
        data = json.loads(
            db.execute(
                "SELECT content FROM cases WHERE project=? AND id=?", (project, ticket)
            ).fetchone()[0]
        )
        data.update(
            actor=actor,
            retest=row["id"],
            note=(f"联测 {row['batch']} 本轮仍检出 {len(items)} 项。" + note)[:600],
        )
        if data["status"] in ("待复测", "已关闭"):
            data["status"] = "待处理" if data["owner"] == "待分派" else "修复中"
        operations.write_ticket(db, ticket, data, now)
        db.execute("UPDATE mart_tickets SET last=? WHERE ticket=?", (row["id"], ticket))
    else:
        stage = qc.STAGES[track["first"]]
        # Sensitive values remain in the internal receipt, not in the broader issue list.
        evidence = "\n".join(
            [
                f"{cfg['name']} · {row['day']} · {row['batch']} · 证据组 {group}",
                f"联测 {row['id']} · {row['digest']}",
                track["advice"],
                *[
                    f"{qc.STAGES[s['stage']]} · {s['check']} · {s['field']}"
                    for s in items[:15]
                ],
            ]
        )
        data = dict(
            actor=actor,
            task=row["id"],
            owner=owner,
            category=category,
            priority="高" if any(i["level"] == "阻断" for i in items) else "中",
            status="待处理",
            due="",
            history=[],
            title=f"集市联测 · {stage} · {group[:8]} · {len(items)} 项待核",
            evidence=evidence[:4000],
            note=note,
            retest="",
        )
        operations.write_ticket(db, ticket, data, now, True, project)
        db.execute(
            "INSERT INTO mart_tickets VALUES(?,?,?,?,?)",
            (project, family, group, ticket, row["id"]),
        )
    return dict(id=ticket, existing=bool(linked))


def breakdown(db, project, body):
    row = get(db, project, body.get("id"), True)
    _, results = unpack(row)
    ident = body.get("metric")
    if (
        body.get("digest") != row["digest"]
        or type(ident) is not int
        or not 0 <= ident < len(results["metrics"])
    ):
        raise ValueError("请从当前已完成的联测选择复算指标")
    metric = results["metrics"][ident]
    return [
        dict(
            c,
            items=[dict(x, linked=x["group"] in results["traces"]) for x in c["items"]],
        )
        for c in metric.get("comparisons", [])
    ]


def page(db, project, body):
    row = get(db, project, body.get("id"), True)
    cfg, results = unpack(row)
    page = body.get("page", 1)
    stage = checked(body.get("stage", ""), 20)
    search = checked(body.get("q", ""), 120).casefold()
    if (
        type(page) is not int
        or not 1 <= page <= 10000
        or stage
        and stage not in qc.STAGES
    ):
        raise ValueError("请核对联测环节与页码")
    issues = results["issues"]
    groups = [
        k
        for k, t in results["traces"].items()
        if (not stage or stage in t["stages"])
        and (not search or search in t["key"].casefold() or k.startswith(search))
    ]
    visible = groups[(page - 1) * 30 : page * 30]
    tracks = {k: results["traces"][k] | dict(issues=[]) for k in visible}
    for i in issues:
        if i["group"] in tracks:
            tracks[i["group"]]["issues"].append(i)
    if len(issues) > 500:
        for t in tracks.values():
            t["issues"] = t["issues"][:100]
    out = {
        k: results[k]
        for k in ("stages", "books", "events", "changes", "fingerprint", "blockers")
    }
    out["overflow"] = results.get("overflow")
    out["inputs"] = [
        {
            **i,
            "totals": i.get("totals", [])[:60],
            "totalGroups": len(i.get("totals", [])),
        }
        for i in results["inputs"]
    ]
    return dict(
        **out,
        run=receipt(row),
        draft=draft(cfg),
        items=[dict(group=k, **t) for k, t in tracks.items()],
        total=len(groups),
        page=page,
        tickets=tickets(db, row),
        metrics=[
            dict(
                {k: v for k, v in m.items() if k != "comparisons"},
                explain=bool(m.get("comparisons")),
            )
            for m in results["metrics"][:300]
        ],
        metricCount=len(results["metrics"]),
        counts=results["counts"][:800],
        ruleCount=len(results["counts"]),
        absent=results["absent"][:120],
    )
