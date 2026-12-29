"""Compare the contributing rows of matched, in-scope QA keys, even when both checks pass.

This operation augments a retest's not-yet-published evidence. It cannot alter rule
findings, open or close issues, modify ETL inputs, or infer identity from a filename.
"""

from __future__ import annotations
from contextlib import closing, ExitStack
import json
import sqlite3

from . import compose_proof, etl_design, extracts, materials, quality_members as movement, volume_limits
from .etl_runtime import dump


def origin(db, project, q):
    s = q.get("source") or {}
    if (
        q.get("wire")
        or q.get("single")
        or s.get("header") != 1
        or s.get("delimiter") != ","
        or s.get("sheet")
    ):
        return None
    doc = materials.get(db, project, s["id"])
    if not doc.get("extractId") or doc.get("mergeId") or doc["sha"] != q["sha"]:
        return None
    run = extracts._get(db, project, doc["extractId"])
    cfg = json.loads(run["config"])
    if not cfg.get("combined") or run["state"] != "ready" or run["output"] != doc["id"]:
        return None
    return run, cfg, doc


def plan(db, project, old, new):
    if not new["plan"]["keys"]:
        return None
    b = origin(db, project, new)
    if not b:
        return None
    a = origin(db, project, old)
    if not a:
        return dict(reason="上轮没有可定位的单场组合联调输出")
    for k, title in (
        ("scene", "取数场景"),
        ("target", "目标表"),
        ("date", "报告日"),
        ("digest", "工作簿"),
        ("sql", "编译规则"),
    ):
        if a[1][k] != b[1][k]:
            return dict(reason=title + "有变化，请按轮核实取法")

    def columns(info):
        return [(v["key"], v["columns"]) for v in info["bindings"]]

    if columns(a[1]) != columns(b[1]):
        return dict(reason="来源列绑定有变化，请按轮核实取法")
    return dict(
        runs=[dict(id=x[0]["id"], sha=x[0]["sha"]) for x in (a, b)],
        scene=a[1]["scene"],
        date=a[1]["date"],
        digest=a[1]["digest"],
    )


def slots(sql, service, project, qa, doc, schema, name, progress):
    """Join tested physical CSV starts to their exact output sequences. Gaps can be exclusions."""
    sql.execute(f"CREATE TEMP TABLE {name}(line INTEGER PRIMARY KEY, n INTEGER)")
    selected = iter(sql.execute(f"SELECT line,raw FROM {schema}.records ORDER BY line"))
    current = next(selected, None)
    batch = []
    with materials.table(service, project, doc, qa["source"]) as (headers, records):
        if headers != qa["headers"]:
            raise ValueError("送测列定义与质量底稿不一致")
        for n, (line, cells) in enumerate(records, 1):
            if not n % 4000:
                progress("定位两轮送测原件", n)
            if not current:
                break
            if line < current[0]:
                continue
            if current[0] != line or dump(cells) != current[1]:
                raise ValueError("送测原件与质量底稿的选中行不一致")
            batch.append((line, n))
            current = next(selected, None)
            if len(batch) >= 3000:
                sql.executemany(f"INSERT INTO {name} VALUES(?,?)", batch)
                batch.clear()
    if current:
        raise ValueError("送测原件缺少质量底稿使用的记录")
    if batch:
        sql.executemany(f"INSERT INTO {name} VALUES(?,?)", batch)


MATCHES = """
SELECT a.k, a.line, pa.n, a.raw, EXISTS(SELECT 1 FROM old.hits WHERE line=a.line),
       b.line, pb.n, b.raw, EXISTS(SELECT 1 FROM main.hits WHERE line=b.line)
 FROM main.records b JOIN old.records a ON a.k=b.k
 JOIN prior_pos pa ON pa.line=a.line JOIN now_pos pb ON pb.line=b.line
 WHERE b.k IS NOT NULL AND a.k IS NOT NULL ORDER BY b.line
"""
TABLE = """CREATE TABLE composition_changes(
  line INTEGER NOT NULL, prior INTEGER NOT NULL, rule TEXT NOT NULL, field TEXT NOT NULL,
  quiet INTEGER NOT NULL, same INTEGER NOT NULL, stable INTEGER NOT NULL, offset INTEGER NOT NULL,
  moved INTEGER NOT NULL, held INTEGER NOT NULL, data TEXT NOT NULL)"""


def snapshot(db, cfg, design, n, raw, targets, qkeys, ekeys, identity):
    row = db.execute("SELECT * FROM records WHERE n=?", (n,)).fetchone()
    if not row:
        raise ValueError("联调中没有已选送测行")
    actual = json.loads(raw)
    payload = json.loads(row["payload"])
    if ["" if v is None else str(v) for v in payload] != actual:
        raise ValueError("送测原值与联调归档输出不符")
    if dump([actual[i] for i in qkeys]) != identity:
        raise ValueError("复测业务键与原行不符")
    if row["business_key"] != dump([payload[i] for i in ekeys]):
        raise ValueError("联调主键与归档原行不符")
    return json.loads(row["business_key"]), {
        c["target"]: c for c in compose_proof.breakdown(db, design, cfg, row, only=targets)
    }


def delta(pools, keys, old, new):
    a, b = old["parts"], new["parts"]
    scope = movement.scopes(a)
    if scope != movement.scopes(b):
        raise ValueError("两轮组成项不一致")
    prev = "" if old["value"] is None else str(old["value"])
    curr = "" if new["value"] is None else str(new["value"])
    try:
        before, amount1 = movement.read_record(pools[0], keys[0], keys[1], prev, a, scope)
        after, amount2 = movement.read_record(pools[1], keys[0], keys[1], curr, b, scope)
    except movement.TooLarge as e:
        return dict(previous=prev, current=curr, unit=old["unit"], reason=str(e))

    def subtotal(part):
        return (part["subtotal"], part["count"], part["status"])

    stable = all(subtotal(x) == subtotal(y) for x, y in zip(a, b, strict=True))
    if (
        stable
        and prev == curr
        and len(before) == len(after)
        and all(
            (match := after.get(k)) and v["ref"] == match["ref"] and v["raw"] == match["raw"]
            for k, v in before.items()
        )
    ):
        return None
    _, r, net = movement.compare(before, after)
    if net != amount2 - amount1:
        raise ValueError("逐笔贡献无法还原两轮差额")
    if not r["changed"] and stable and prev == curr:
        return None
    return dict(
        previous=prev,
        current=curr,
        unit=old["unit"],
        stable=stable,
        **{
            k: r[k]
            for k in ("changed", "paired", "positive", "negative", "net", "offset", "matchedOffset", "counts")
        },
    )


def compare(sql, pools, cfgs, design, targets, qkeys, keys, progress):
    ekeys = [i for i, f in enumerate(design.plan.fields) if f.key]
    sql.execute("DROP TABLE IF EXISTS composition_changes")
    sql.execute(TABLE)
    flags = dict(quiet=0, same=0, stable=0, offset=0, moved=0, held=0)
    counts = {k: dict(rule=r, changes=0, held=0) for k, r in targets.items()}
    qty = affected = 0
    for key, a, apos, araw, ahit, b, bpos, braw, bhit in sql.execute(MATCHES):
        qty += 1
        if not qty % 300:
            progress("按完整键核对底层组成", qty)
        left, old = snapshot(pools[0], cfgs[0], design, apos, araw, targets, qkeys, ekeys, key)
        right, new = snapshot(pools[1], cfgs[1], design, bpos, braw, targets, qkeys, ekeys, key)
        if left != right or not left or set(old) != set(targets) or set(new) != set(targets):
            raise ValueError("联调键或字段组成未对齐")
        changed = False
        for field, rule in targets.items():
            result = delta(pools, (left, keys), old[field], new[field])
            if not result:
                continue
            held = "reason" in result
            counters = dict(
                quiet=not held and not (ahit or bhit),
                same=not held and result["previous"] == result["current"],
                stable=not held and result["stable"] and result["previous"] == result["current"],
                offset=not held and result["offset"] != "0",
                moved=not held and bool(result["counts"]["同键换源"]),
                held=held,
            )
            for k, v in counters.items():
                flags[k] += int(v)
            counts[field]["held" if held else "changes"] += 1
            changed |= not held
            sql.execute(
                "INSERT INTO composition_changes VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (b, a, rule, field, *counters.values(), dump(result)),
            )
        affected += int(changed)
    progress("汇总两轮组成核对", qty)
    changes = sum(c["changes"] for c in counts.values())
    attempted = qty * len(targets)
    return dict(
        pairs=qty,
        affected=affected,
        checked=attempted - flags["held"],
        changes=changes,
        counts=flags,
        targets=counts,
        rows=flags["held"] + changes,
    )


def run(service, project, path, prior, previous, cfg, progress):
    prev = json.loads(previous["config"])
    with service.db() as db:
        if cfg["sweep"] != plan(db, project, prev, cfg):
            raise ValueError("组合核对依据与预检不一致")
        entries = [origin(db, project, c) for c in (prev, cfg)]
    cfgs = [e[1] for e in entries]
    book = etl_design.Workbook.load(service, project, cfgs[1], hints=False)
    design = book.scene(cfgs[1]["scene"]).require()
    if not design.composition or book.digest != cfgs[1]["digest"] or extracts._sql(design) != cfgs[1]["sql"]:
        raise ValueError("归档取数方案与联调版本不符")
    combined = {f.target for f in design.plan.fields if f.parts}
    targets = {}
    for r in cfg["plan"]["rules"]:
        if r["field"] in combined:
            targets.setdefault(r["field"], r["id"])
    if not targets:
        return dict(reason="本次检查没有直接引用组合字段")
    headers = [f.target for f in design.plan.fields]
    keys = [f.target for f in design.plan.fields if f.key]
    if set(keys) != set(cfg["plan"]["keys"]):
        return dict(reason="测试键与联调主键列不同，请按笔核实粒度")
    qkeys = [headers.index(k) for k in cfg["plan"]["keys"]]
    with closing(sqlite3.connect(path.resolve().as_uri(), uri=True)) as db, db, ExitStack() as stack:
        db.execute("ATTACH DATABASE ? AS old", (prior.as_uri() + "?mode=ro&immutable=1",))
        pools = []
        for idx, (row, meta, doc) in enumerate(entries):
            qa = (prev, cfg)[idx]
            if headers != qa["headers"] or keys != json.loads(row["summary"])["keys"]:
                raise ValueError("联调与送测的列顺序或业务键不同")
            pools.append(stack.enter_context(extracts.evidence(service, project, row)))
            with service.db() as registry:
                sources = [materials.get(registry, project, b["source"]["id"]) for b in meta["bindings"]]
            for item, bind in zip(sources, meta["bindings"], strict=True):
                if item["sha"] != bind["sha"]:
                    raise ValueError("来源材料与联调绑定不符")
                materials.verify(service, project, item)
            slots(
                db, service, project, qa, doc, ("old", "main")[idx], ("prior_pos", "now_pos")[idx], progress
            )
        return compare(db, pools, cfgs, design, targets, qkeys, keys, progress)


def evaluate(service, project, path, prior, previous, cfg, progress):
    if reason := cfg["sweep"].get("reason"):
        return dict(reason=reason)
    progress("验证组成核对依据", 0)
    try:
        return run(service, project, path, prior, previous, cfg, progress)
    except ValueError as exc:
        # Source audit is supplementary. Do not reinterpret this as a successful audit
        # or discard the primary quality test when supplementary evidence is unavailable.
        return dict(reason=str(exc))


# Re-open only the sealed QA store. Neither the caller nor its filters identify an ETL record.
COLUMNS = "SELECT c.rowid id,c.*,r.k FROM composition_changes c JOIN records r ON r.line=c.line"
LABELS = dict(
    quiet="两轮均无行异常",
    same="送测值未变",
    stable="各路小计也未变",
    offset="有抵消",
    moved="同键换源",
    held="超出核对范围",
)


def listing(service, row, parent, body):
    from .quality_evidence import evidence
    from .workbench import checked

    info = json.loads(row["summary"]).get("sweep")
    if not info or info.get("reason") or not parent:
        raise ValueError("本轮没有已完成的组成核对")
    category = checked(body.get("filter", ""), 20)
    target = checked(body.get("target", ""), 128)
    text = checked(body.get("query", ""), 128)
    if not body.get("query", "").isprintable():
        raise ValueError("请使用可见字符查询业务键")
    page = body.get("page", 1)
    size = 25
    if type(page) is not int or not 1 <= page <= volume_limits.page_cap(materials.MAX_RECORDS):
        raise ValueError("页码无效")
    where = []
    args = []
    if category:
        if category not in LABELS:
            raise ValueError("请核实变化类型")
        where.append("c." + category + "=1")
    if target:
        if target not in info["targets"]:
            raise ValueError("当前检查未包含该组合字段")
        where.append("c.field=?")
        args.append(target)
    if text:
        where.append("instr(lower(r.k),lower(?))>0")
        args.append(text)
    query = COLUMNS + (" WHERE " + " AND ".join(where) if where else "")
    with evidence(service, row, parent) as db:
        total = db.execute("SELECT COUNT(*) FROM (" + query + ")", args).fetchone()[0]
        items = []
        for entry in db.execute(
            query + " ORDER BY c.held DESC,c.stable DESC,c.offset DESC,c.quiet DESC,c.rowid LIMIT ? OFFSET ?",
            [*args, size, size * (page - 1)],
        ):
            items.append(
                dict(
                    id=entry["id"],
                    line=entry["line"],
                    prior=entry["prior"],
                    rule=entry["rule"],
                    field=entry["field"],
                    key=json.loads(entry["k"]),
                    flags=[k for k in LABELS if entry[k]],
                    **json.loads(entry["data"]),
                )
            )
    return dict(items=items, total=total, page=page, size=size)


def archive(db, package):
    def rows():
        for entry in db.execute(COLUMNS + " ORDER BY c.rowid"):
            r = json.loads(entry["data"])
            yield [
                entry["id"],
                entry["rule"],
                entry["field"],
                entry["k"],
                entry["prior"],
                entry["line"],
                r["previous"],
                r["current"],
                r["unit"],
                r.get("paired", ""),
                r.get("changed", ""),
                r.get("net", ""),
                r.get("offset", ""),
                r.get("matchedOffset", ""),
                "、".join(label for flag, label in LABELS.items() if entry[flag]),
                r.get("reason", ""),
            ]

    package.csv(
        "两轮组成核对.csv",
        [
            "序号",
            "定位规则",
            "字段",
            "测试键原文（JSON）",
            "上轮原行",
            "本轮原行",
            "上轮送测",
            "本轮送测",
            "单位",
            "核对项",
            "变动项",
            "已知贡献净变动",
            "正负抵消",
            "同键间抵消",
            "核对线索",
            "待核原因",
        ],
        rows(),
    )
