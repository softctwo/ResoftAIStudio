"""A bounded, disposable join over three immutable SQLite results. Never pair an ambiguous key."""

from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import contextmanager, closing
import json
import sqlite3

from . import batches, materials, quality_core, quality_evidence, rule_conditions as conditions, volume_limits
from .workbench import checked

LABELS = {
    "same": "双侧同值命中",
    "different": "双侧异值命中",
    "left": "仅本次命中",
    "right": "仅基准命中",
    "blank": "对侧跳过空值",
    "inactive": "对侧条件未触发",
    "exempt": "对侧符合例外",
    "unknown": "对侧触发值待核",
    "outside": "对侧范围外",
    "absent": "对侧无此键",
    "ambiguous": "键缺失或重复",
    "currency": "币种待核",
}
REASON = {conditions.OUT: "inactive", conditions.EXEMPT: "exempt", conditions.UNKNOWN: "unknown"}
SCHEMA = """
PRAGMA temp_store=FILE;
PRAGMA temp.cache_size=-16384;
PRAGMA temp.journal_mode=OFF;
CREATE TEMP TABLE chosen(rule TEXT PRIMARY KEY) WITHOUT ROWID;
CREATE TEMP TABLE events(
 id INTEGER PRIMARY KEY,rule TEXT NOT NULL, k TEXT NOT NULL, reason TEXT NOT NULL,
 kind TEXT NOT NULL,lc INTEGER,rc INTEGER,ll INTEGER,rl INTEGER,lh INTEGER,rh INTEGER
);
"""
SIZE = 25


def evaluator(db, rules, configs):
    def side(name):
        header = configs[name]["headers"]
        index = {k: i for i, k in enumerate(header)}
        fields = {r["id"]: [index[p[name]] for p in r["inputs"]] for r in rules}
        optional = {r["id"] for r in rules if r[name]["skipBlank"]}
        triggers = {
            r["id"]: conditions.condition(r[name])
            for r in rules
            if r[name]["check"] in conditions.CONDITIONAL
        }

        def state(k, raw):
            if k in triggers:
                record = dict(zip(header, json.loads(raw), strict=True))
                why = triggers[k](record)
                if why != conditions.APPLIES:
                    return REASON[why]
            if k in optional and not json.loads(raw)[fields[k][0]].strip():
                return "blank"
            return "right" if name == "left" else "left"

        db.create_function("peer_" + name, 2, state)
        return fields

    left = side("left")
    right = side("right")

    def compare(key, a, b):
        x, y = json.loads(a), json.loads(b)
        return (
            "same" if all(x[i] == y[j] for i, j in zip(left[key], right[key], strict=True)) else "different"
        )

    db.create_function("paired", 3, compare)


def insert(db, second):
    # Drive by hits, never by an N×rules cross-product. Record offsets come only from the
    # same wire run. The second pass adds unpaired right hits and right-only findings.
    if second:
        own, peer, line, cols, u = "b", "a", "ll", "other.line,x.line,o.rowid,h.rowid", "left"
    else:
        own, peer, line, cols, u = "a", "b", "rl", "x.line,other.line,h.rowid,o.rowid", "right"
    db.execute(
        f"""INSERT INTO events(rule,k,reason,kind,lc,rc,ll,rl,lh,rh)
        SELECT h.rule,f.k,t.reason,
        CASE WHEN f.miss OR t.lc>1 OR t.rc>1 THEN 'ambiguous'
             WHEN t.lc=0 OR t.rc=0 THEN 'absent'
             WHEN t.reason IN ('币种不符','分组缺失') OR instr(t.tags,'"币种不符"')>0 THEN 'currency'
             WHEN other.line IS NULL THEN 'outside'
             WHEN o.line IS NOT NULL THEN paired(h.rule,x.raw,other.raw)
             ELSE peer_{u}(h.rule,other.raw) END,
        t.lc,t.rc,{cols}
        FROM {own}.hits h JOIN chosen c ON c.rule=h.rule
        JOIN {own}.records x ON x.line=h.line
        JOIN wire.raw f ON f.side=? AND f.line=x.line
        JOIN wire.results t ON t.k=f.k
        LEFT JOIN {peer}.records other ON f.miss=0 AND t.lc=1 AND t.rc=1 AND other.line=t.{line}
        LEFT JOIN {peer}.hits o ON o.line=other.line AND o.rule=h.rule
        WHERE h.line IS NOT NULL {"AND o.line IS NULL" if second else ""}""",
        (int(second),),
    )


@contextmanager
def combine(service, pair):
    with closing(sqlite3.connect(":memory:", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.executescript(SCHEMA)
        for schema, path in (
            ("a", quality_evidence.path_for(service, pair.left)),
            ("b", quality_evidence.path_for(service, pair.right)),
            ("wire", batches.verify_result(service, pair.project, pair.batch)),
        ):
            db.execute("ATTACH DATABASE ? AS " + schema, (path.resolve().as_uri() + "?mode=ro&immutable=1",))
            db.execute(f"PRAGMA {schema}.cache_size=-8192")
        db.executemany("INSERT INTO chosen VALUES(?)", [(r["id"],) for r in pair.rules])
        evaluator(db, pair.rules, pair.configs)
        insert(db, False)
        insert(db, True)
        counts = Counter()
        per = defaultdict(Counter)
        for rule, kind, same, n, lh, rh in db.execute(
            "SELECT rule,kind,reason='一致',count(*),count(lh),count(rh) FROM events GROUP BY 1,2,3"
        ):
            for target in (per[rule], counts):
                target[kind] += n
                target["items"] += n
                target["leftHits"] += lh
                target["rightHits"] += rh
                target["matched"] += lh + rh - n
                target["consistent"] += n if same else 0
        for side in ("left", "right"):
            for rule in pair.rules:
                if pair.stats[side][rule["id"]]["failed"] != per[rule["id"]][side + "Hits"]:
                    raise ValueError("命中数与原底稿不符，请核对两侧业务键和版本")
        yield db, dict(totals=dict(counts), byRule={k: dict(v) for k, v in per.items()})


def filters(body, rules):
    part = checked(body.get("part", ""), 30)
    rule = checked(body.get("rule", ""), 40)
    result = checked(body.get("result", ""), 10)
    q = checked(body.get("q", ""), 128)
    if (
        part
        and part not in LABELS
        or rule
        and not any(r["id"] == rule for r in rules)
        or result not in ("", "same", "changed")
    ):
        raise ValueError("请重新选择规则、命中类型和报文结论")
    return dict(part=part, rule=rule, result=result, q=q)


def where(params):
    cond = []
    args = []
    if params["part"]:
        cond.append("e.kind=?")
        args.append(params["part"])
    if params["rule"]:
        cond.append("e.rule=?")
        args.append(params["rule"])
    if params["q"]:
        cond.append("instr(lower(e.k),lower(?))>0")
        args.append(params["q"])
    if params["result"]:
        cond.append("e.reason='一致'" if params["result"] == "same" else "e.reason<>'一致'")
    return (" WHERE " + " AND ".join(cond) if cond else ""), args


def select(db, pair, params, page=None):
    cond, args = where(params)
    source = "events"
    if page is not None:
        # Select a page of offsets before looking up any raw input. Otherwise moving to the
        # last page of a long queue performs four extra joins for each skipped finding.
        source = "(SELECT * FROM events e" + cond + " ORDER BY e.id LIMIT ? OFFSET ?)"
        args.extend((SIZE, (page - 1) * SIZE))
        cond = ""
    sql = (
        f"""SELECT e.*,x.raw lraw,y.raw rraw,h.reason lwhy,j.reason rwhy
        FROM {source} e
        LEFT JOIN a.records x ON x.line=e.ll
        LEFT JOIN b.records y ON y.line=e.rl
        LEFT JOIN a.hits h ON h.rowid=e.lh
        LEFT JOIN b.hits j ON j.rowid=e.rh"""
        + cond
        + " ORDER BY e.id"
    )
    inputs = {r["id"]: r["inputs"] for r in pair.rules}
    left_idx, right_idx = (
        {k: i for i, k in enumerate(pair.configs[s]["headers"])} for s in ("left", "right")
    )
    for row in db.execute(sql, args):
        x = json.loads(row["lraw"]) if row["ll"] is not None else None
        y = json.loads(row["rraw"]) if row["rl"] is not None else None
        values = []
        for field in inputs[row["rule"]]:
            a = x[left_idx[field["left"]]] if x else None
            b = y[right_idx[field["right"]]] if y else None
            values.append(dict(left=a, right=b))
        yield dict({k: row[k] for k in row.keys() if k not in ("lraw", "rraw")}, values=values)


def view(db, pair, params, page):
    limit = max(materials.MAX_RECORDS, quality_core.MAX_FINDINGS)
    if type(page) is not int or not 1 <= page <= volume_limits.page_cap(limit, SIZE):
        raise ValueError("请核实页码")
    cond, args = where(params)
    total = db.execute("SELECT count(*) FROM events e" + cond, args).fetchone()[0]
    return dict(page=page, total=total, size=SIZE, items=list(select(db, pair, params, page)))
