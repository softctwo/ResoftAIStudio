"""Read-only grouped investigation queue. Join current reports, never infer a shared cause."""

from __future__ import annotations
import json
from . import delta_focus

from . import batches, batch_queries, delta_facts, delta_index
from .standard_spec import digest
from .workbench import checked

DIRECTIONS = {"higher": 1, "lower": -1, "equal": 0, "blocked": 2}
LABELS = ("all", "todo", "active", "verified")
VIEW = """SELECT p.*,p.total-ifnull(a.taken,0) todo,ifnull(a.taken-a.done,0) active,
        ifnull(a.done,0) verified FROM delta_patterns p LEFT JOIN handled a ON p.id=a.pattern"""


def attach(db, records, project, key, table):
    records.execute("""CREATE TEMP TABLE owners(
        token TEXT PRIMARY KEY,report TEXT,state TEXT,title TEXT,high INTEGER
    ) WITHOUT ROWID""")
    records.executemany(
        "INSERT INTO owners VALUES(?,?,?,?,?)",
        db.execute(
            """
        SELECT i.token,d.id,d.state,d.title,d.high FROM delta_items i JOIN delta_reports d ON d.id=i.report
        WHERE d.project=? AND i.run=? AND d.view=? AND d.state<>'已作废'
    """,
            (project, key, table),
        ),
    )
    records.executescript("""
        CREATE TEMP TABLE handled(pattern INTEGER PRIMARY KEY,taken INTEGER,done INTEGER);
        INSERT INTO handled
        SELECT m.pattern,count(*),sum(o.state='已验证')
          FROM owners o CROSS JOIN delta_members m
          WHERE m.token=o.token GROUP BY m.pattern;
    """)


def unpack(row):
    info = dict(row)
    payload = json.loads(info.pop("pattern"))
    info.pop("scope")
    info.pop("id")
    return dict(**info, **payload)


def overview(db, table, body):
    size, offset = batch_queries.paging({"size": 20, **body})
    if size > 40:
        raise ValueError("每页最多 40 组")
    text = checked(body.get("q", ""), 120)
    state = body.get("state", "all")
    if state not in LABELS:
        raise ValueError("不支持的调查状态")
    clause = "scope=?"
    args = [table]
    if state != "all":
        clause += f" AND {state}>0"
    if text:
        # Search user-facing values only. Punctuation, underscores and percent signs are literal.
        clause += " AND EXISTS(SELECT 1 FROM json_tree(g.pattern) WHERE type='text' AND instr(lower(value), lower(?))>0)"
        args.append(text)
    base = f"FROM ({VIEW}) g WHERE {clause}"
    totals = dict(
        db.execute(
            f"""SELECT count(*) bundles,coalesce(sum(total),0) total,
        coalesce(sum(todo),0) todo,coalesce(sum(active),0) active,coalesce(sum(verified),0) verified,
        coalesce(sum(CASE WHEN json_extract(pattern,'$.reason')='已移除' THEN total ELSE 0 END),0) removed
        {base}""",
            args,
        ).fetchone()
    )
    rows = db.execute(
        f"SELECT * {base} ORDER BY todo DESC,total DESC,id LIMIT ? OFFSET ?", (*args, size, offset)
    )
    return dict(**totals, items=[unpack(x) for x in rows])


def members(db, project, key, table, body, cfg):
    group = db.execute(
        VIEW + " WHERE p.scope=? AND p.stamp=?", (table, checked(body.get("pattern"), 64))
    ).fetchone()
    if not group:
        raise ValueError("差异组与当前项目、批次或粒度不符，请重新选择")
    size, offset = batch_queries.paging({"size": 20, **body})
    pick = body.get("pick", 0)
    if type(pick) is not int or not 0 <= pick <= delta_facts.LIMIT:
        raise ValueError("一次最多选取 300 项")
    direction = body.get("direction", "")
    status = body.get("state", "all")
    if status not in LABELS or (pick and status != "todo"):
        raise ValueError("分批选取仅适用于未登记项")
    if not isinstance(direction, str) or direction and direction not in DIRECTIONS:
        raise ValueError("请选择有效的金额方向")
    source = "FROM delta_members m LEFT JOIN owners o ON o.token=m.token WHERE m.pattern=?"
    args = [group["id"]]
    if direction:
        source += " AND m.direction=?"
        args.append(DIRECTIONS[direction])
    if status != "all":
        source += (
            " AND "
            + dict(todo="o.token IS NULL", active="o.state<>'已验证'", verified="o.state='已验证'")[status]
        )
    descriptor = unpack(group)
    focus = delta_focus.column(cfg, descriptor, body.get("focus", 0))
    if body["op"] == "patternPairs" or body.get("pair") is not None:
        from . import delta_pairs

        if body["op"] == "patternPairs":
            if pick:
                raise ValueError("查看分布时不能直接选取业务键")
            return delta_pairs.profile(db, cfg, table, descriptor, focus, source, args, body)
        source = delta_pairs.narrow(db, cfg, table, descriptor, focus, source, args, body["pair"])
    total = db.execute("SELECT count(*) " + source, args).fetchone()[0]
    fields = "m.member,m.token,m.direction,o.report,o.state,o.high,o.title"
    rows = db.execute(
        f"""
       SELECT x.*,r.* FROM (
        SELECT {fields} {source} ORDER BY m.member LIMIT ? OFFSET ?
       ) x CROSS JOIN {table} r WHERE r.rowid=x.member ORDER BY x.member
    """,
        (*args, pick or size, 0 if pick else offset),
    )
    keys = []
    items = []
    for row in rows:
        if row["token"] != digest([project, key, table, row["k"]])[:18].upper():
            raise ValueError("差异组业务键与结果不符，请核对原始批次")
        if pick:
            keys.append(row["k"])
            continue
        case = None
        if row["report"]:
            case = dict(id=row["report"], state=row["state"], title=row["title"], high=bool(row["high"]))
        items.append(
            dict(
                k=row["k"],
                key=json.loads(row["k"]),
                group=json.loads(row["g"]),
                direction=row["direction"],
                lv=row["lv"],
                rv=row["rv"],
                delta=row["delta"],
                lc=row["lc"],
                rc=row["rc"],
                case=case,
                evidence=delta_focus.values(db, cfg, focus, row),
            )
        )
    if pick and keys:
        delta_facts.source(dict(keys=keys))
    return dict(pattern=descriptor, focus=focus, total=total, items=items, keys=keys)


def handle(service, db, project, body):
    run = batches._run(db, project, body.get("run"), True)
    if run["sha"] != body.get("sha"):
        raise ValueError("请刷新并核实批次版本")
    cfg = json.loads(run["config"])
    table, grain = delta_facts.where(cfg, body.get("view", "results"))
    path = batches.verify_result(service, project, run)
    with batch_queries.reader(path) as records:
        if not records.execute(
            "SELECT 1 FROM sqlite_master WHERE name='delta_patterns' AND type='table'"
        ).fetchone():
            # Pre-index batches and empty retests remain immutable.
            delta_index.create(records, project, run["id"], cfg, lambda *_: None, temporary=True)
        attach(db, records, project, run["id"], table)
        result = (
            overview(records, table, body)
            if body["op"] == "patterns"
            else members(records, project, run["id"], table, body, cfg)
        )
        return dict(run=run["id"], sha=run["sha"], grain=grain, **result)
