"""Reproducible operational samples of bilateral hits. No sampling inference or automatic closures."""

from __future__ import annotations

from collections import Counter
import hashlib
import io

from . import handover, mapping_excel, quality_twin_rows as cells, standard_spec as spec
from .delta_quality import MAX_FINDINGS

MAX_KEYS = 300
EXCLUDED = {"ambiguous": "键缺失或重复", "absent": "对侧无此键", "currency": "币种待核"}
METHOD = "先抽已选键最少的组，再优先阻断和少见组。同组按调查标识排序，一个键可覆盖多组。"
SCHEMA = """
CREATE TEMP TABLE held(ref TEXT PRIMARY KEY) WITHOUT ROWID;
CREATE INDEX temp.event_key ON events(k);
CREATE TEMP TABLE sample_pool(
 rule TEXT NOT NULL,kind TEXT NOT NULL,aligned INTEGER NOT NULL,ref TEXT NOT NULL,
 finding INTEGER NOT NULL, PRIMARY KEY(rule,kind,aligned,ref,finding)
) WITHOUT ROWID;
"""


def ranker(project, run):
    """Match the existing opaque investigation reference without re-serializing constants per event."""
    prefix = hashlib.sha256((spec.dump([project, run, "results"])[:-1] + ",").encode())

    def rank(k):
        h = prefix.copy()
        h.update(spec.dump(k).encode())
        h.update(b"]")
        return h.hexdigest()[:18].upper()

    return rank


def prepare(service, db, pair, params):
    run = pair.batch["id"]
    db.executescript(SCHEMA)
    with service.db() as src:
        db.executemany(
            "INSERT OR IGNORE INTO held VALUES(?)",
            src.execute(
                """
        SELECT i.token FROM delta_items i JOIN delta_reports d ON d.id=i.report
        WHERE d.project=? AND i.run=? AND d.state<>'已作废'""",
                (pair.project, run),
            ),
        )
    cond, args = cells.where(params)
    db.create_function("rank_key", 1, ranker(pair.project, run), deterministic=True)
    skipped = {kind: 0 for kind in EXCLUDED}
    rules = {v["id"]: v["left"] for v in pair.rules}
    for kind, n in db.execute("SELECT e.kind,count(*) FROM events e" + cond + " GROUP BY e.kind", args):
        if kind in skipped:
            skipped[kind] = n
    db.execute(
        """INSERT INTO sample_pool
        SELECT e.rule,e.kind,e.reason='一致',rank_key(e.k),e.id FROM events e"""
        + cond
        + (" AND " if cond else " WHERE ")
        + "e.kind NOT IN ('absent','ambiguous','currency')",
        args,
    )
    groups = []
    for rule, kind, aligned, n, held in db.execute("""
        SELECT s.rule,s.kind,s.aligned,count(*),count(h.ref)
        FROM sample_pool s LEFT JOIN held h ON h.ref=s.ref
        GROUP BY s.rule,s.kind,s.aligned ORDER BY s.rule,s.kind,s.aligned DESC"""):
        groups.append(
            dict(
                rule=rule,
                kind=kind,
                aligned=bool(aligned),
                total=n,
                held=held,
                level=rules[rule]["level"],
                available=n - held,
                selected=0,
            )
        )
    return groups, skipped


def choose(db, groups, params, limit):
    """The pool costs disk proportional to filtered hits. Only open cursors for groups actually visited."""
    index = {(g["rule"], g["kind"], g["aligned"]): i for i, g in enumerate(groups)}

    def key(i):
        g = groups[i]
        return (g["selected"], g["level"] != "阻断", g["available"], i)

    streams = {}
    seen = set()
    items = []
    cost = 0
    stopped = False
    active = {i for i, g in enumerate(groups) if g["available"]}
    cond, args = cells.where(params)
    while active and len(items) < limit:
        i = min(active, key=key)
        g = groups[i]
        if i not in streams:
            streams[i] = db.execute(
                """
                SELECT e.k FROM sample_pool s JOIN events e ON e.id=s.finding
                WHERE s.rule=? AND s.kind=? AND s.aligned=?
                AND NOT EXISTS(SELECT 1 FROM held h WHERE h.ref=s.ref)
                ORDER BY s.ref,s.finding""",
                (g["rule"], g["kind"], g["aligned"]),
            )
        k = next((r[0] for r in streams[i] if r[0] not in seen), None)
        if k is None:
            active.remove(i)
            continue
        count = db.execute("SELECT count(*) FROM events WHERE k=?", (k,)).fetchone()[0]
        if cost + count > MAX_FINDINGS:
            stopped = True
            break
        refs = []
        for rule, kind, aligned in db.execute(
            "SELECT e.rule,e.kind,e.reason='一致' FROM events e"
            + cond
            + (" AND " if cond else " WHERE ")
            + "e.k=? ORDER BY e.rule",
            (*args, k),
        ):
            j = index[rule, kind, bool(aligned)]
            group = groups[j]
            refs.append(j)
            group["selected"] += 1
            if group["selected"] == group["available"]:
                active.discard(j)
        if i not in refs:
            raise ValueError("筛选条件与样本键不符，请重新取样")
        seen.add(k)
        cost += count
        items.append(dict(k=k, group=i, refs=refs, cost=count))
    return items, cost, stopped


def build(service, db, pair, params, limit):
    if type(limit) is not int or not 1 <= limit <= MAX_KEYS:
        raise ValueError(f"请选择 1 至 {MAX_KEYS} 个抽查业务键")
    groups, skipped = prepare(service, db, pair, params)
    items, cost, stopped = choose(db, groups, params, limit)
    summary = Counter()
    for g in groups:
        summary.update({k: g[k] for k in ("total", "held", "available", "selected")})
    data = dict(
        limit=limit,
        method=METHOD,
        filters=params,
        groups=groups,
        items=items,
        cost=cost,
        stopped=stopped,
        skipped=skipped,
        matched=summary["total"] + sum(skipped.values()),
        held=summary["held"],
        available=summary["available"],
        eligible=sum(bool(g["available"]) for g in groups),
        covered=sum(bool(g["selected"]) for g in groups),
        selected=summary["selected"],
    )
    return data | dict(stamp=spec.digest(["quality-sample.v1", pair.report["token"], data]))


def workbook(pair, data, stamp):
    if stamp != data["stamp"]:
        raise ValueError("取样或已有调查发生变化，请重新取样并核对")
    f = data["filters"]
    label = cells.LABELS
    summary = [
        ["用途", "项目内部排查样本，不能推算总体合格率或替代全量复测。原始报告不变。"],
        ["报文比对", pair.batch["id"]],
        ["报文底稿 SHA-256", pair.report["sha"]],
        ["双侧核对依据", pair.report["token"]],
        ["抽查清单摘要", data["stamp"]],
        ["取样顺序", METHOD],
        ["同组固定位次", "按项目、报文批次与原业务键生成的调查标识升序"],
        ["指定键数上限", data["limit"]],
        ["规则", f["rule"] or "全部"],
        ["命中", label.get(f["part"], "全部")],
        ["报文", {"": "全部", "same": "一致", "changed": "有差异或不可比"}[f["result"]]],
        ["业务键包含", f["q"] or "不限"],
        ["筛选项数", data["matched"]],
        *[[title + " · 项", data["skipped"][k]] for k, title in EXCLUDED.items()],
        ["已有调查 · 项", data["held"]],
        ["可抽查 · 项", data["available"]],
        ["可抽查组数", data["eligible"]],
        ["抽中组数", data["covered"]],
        ["抽中业务键数", len(data["items"])],
        ["筛选内已选项", data["selected"]],
        ["带入调查的全部命中", data["cost"]],
        ["遇到调查项数上限", "是" if data["stopped"] else "否"],
    ]
    for side, title in (("left", "本次"), ("right", "基准")):
        e = pair.report[side]
        summary.extend(
            [[title + "测试", e["name"] + " · " + e["id"]], [title + "测试底稿 SHA-256", e["sha"]]]
        )
    groups = [
        [
            i + 1,
            g["rule"],
            g["level"],
            label[g["kind"]],
            "一致" if g["aligned"] else "有差异",
            g["total"],
            g["held"],
            g["available"],
            g["selected"],
        ]
        for i, g in enumerate(data["groups"])
    ]
    keys = [
        [i + 1, v["k"], v["group"] + 1, "、".join(str(j + 1) for j in v["refs"]), len(v["refs"]), v["cost"]]
        for i, v in enumerate(data["items"])
    ]
    sheets = [
        handover._sheet("抽查依据", ["项目", "说明"], summary, [26, 94]),
        handover._sheet(
            "分组覆盖",
            ["组号", "规则", "级别", "命中", "报文", "筛选项", "已有调查", "可选键", "已抽键"],
            groups,
            [10, 23, 11, 24, 14, 13, 13, 12, 12],
        ),
        handover._sheet(
            "业务键清单",
            ["顺序", "原业务键 · JSON", "选入组号", "同时覆盖组号", "筛选内项数", "调查项数"],
            keys,
            [10, 60, 15, 34, 16, 14],
        ),
    ]
    content = mapping_excel.write_workbook(sheets)
    return handover.Download(
        io.BytesIO(content),
        len(content),
        "quality-sample-" + data["stamp"][:10] + ".xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
