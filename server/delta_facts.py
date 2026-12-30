"""Freeze a project-local subset of reconciliation evidence and locate it across later tests."""

from __future__ import annotations
from collections import Counter
from decimal import Decimal, localcontext
import json
from . import batch_queries, batches, materials, standard_spec
from .reconciliation import _canonical, CURRENCY, TIPS, SIDES, required

LIMIT = 300


def source(body):
    refs = body.get("keys")
    if not isinstance(refs, list) or not 1 <= len(refs) <= LIMIT:
        raise ValueError(f"请选择 1 至 {LIMIT} 项相同粒度的差异")
    keys = [required(v, 40000, "差异选项缺少业务键") for v in refs]
    if len(set(keys)) != len(keys):
        raise ValueError("差异选择存在重复")
    if sum(len(v) for v in keys) > 1200000:
        raise ValueError("业务键过长，请分批核实")
    return keys


def where(cfg, view):
    if view not in ("results", "rollups"):
        raise ValueError("请选择明细或汇总视图")
    if view == "rollups" and cfg.get("wire"):
        raise ValueError("报文核对须按业务键调查")
    total = cfg["mode"] == "total"
    return (
        "rollups" if view == "rollups" and not total else "results",
        "指标" if total else "汇总" if view == "rollups" else "明细",
    )


def snapshot(row):
    return {k: row[k] for k in ("id", "name", "sha", "size")}


def prepare(service, db, project, body, *, verify=False):
    keys = source(body)
    run = batches._run(db, project, body.get("run"), True)
    cfg = json.loads(run["config"])
    table, grain = where(cfg, body.get("view", "results"))
    path = (
        batches.verify_result(service, project, run)
        if verify
        else batches.result(service, project, run["id"])
    )
    docs = batches._docs(db, project, cfg)
    if verify:
        for doc in docs.values():
            materials.verify(service, project, doc)
    fields = cfg["keys"] if grain == "明细" else cfg["groups"]
    currency = [
        i for i, pair in enumerate(cfg["groups"]) if any(_canonical(pair[side]) in CURRENCY for side in SIDES)
    ]
    items = []
    issues = Counter()
    with batch_queries.reader(path) as result:
        for k in keys:
            row = result.execute(f"SELECT * FROM {table} WHERE k=?", (k,)).fetchone()
            if not row or not (row["flag"] or row["reason"] == "已移除" or "quality" in body):
                raise ValueError("所选项不在该版异常清单内，请重新选择")
            d = batch_queries._entry(row)
            if cfg.get("grid"):
                batch_queries.locations(result, d)
            checks = []
            if table == "results" and row["failures"]:
                checks = [
                    r[0]
                    for r in result.execute("SELECT DISTINCT rule FROM checks WHERE k=? ORDER BY rule", (k,))
                ]
            links = set()
            if table == "rollups":
                links.add("汇总不平")
            elif d["reason"] != "规则未通过" and (d["flag"] or d["reason"] != "一致"):
                links.add(d["reason"])
            links.update("规则 · " + r for r in checks)
            issues.update(links)
            ref = standard_spec.digest([project, run["id"], table, k])[:18].upper()
            changes = []
            if cfg.get("wire") and row["lc"] == row["rc"] == 1:
                from . import wire_read

                changes = wire_read.changes(result, cfg, row)
            elif grain == "明细" and row["lc"] == row["rc"] == 1:
                both = result.execute("SELECT fields,g FROM raw WHERE k=? ORDER BY side", (k,)).fetchall()
                if len(both) != 2:
                    raise ValueError("明细行与核对结果不匹配，请还原项目备份")
                for column, pairs in (("fields", cfg["fields"]), ("g", cfg["groups"])):
                    v = [json.loads(r[column]) for r in both]
                    for pair, left, right in zip(pairs, *v, strict=True):
                        if left != right:
                            changes.append(
                                dict(
                                    field=pair["left"],
                                    other=pair["right"],
                                    left=left[:180],
                                    right=right[:180],
                                )
                            )
            ccy = " / ".join(d["group"][i] for i in currency if i < len(d["group"])) if currency else ""
            if cfg.get("wire"):
                from .delta_math import UNSAFE

                # A named currency can be a component of the key or a custom group alias.
                codes = [
                    d["key"][i]
                    for i, p in enumerate(cfg["keys"])
                    if any(_canonical(v) in CURRENCY for v in p.values())
                ]
                ccy = " / ".join(codes + d["group"])
                labels = {d["reason"], *d["tags"]}
                if "币种不符" in labels:
                    ccy = "币种不符"
                d["amountBlocked"] = not cfg["value"]["left"] or bool(labels & UNSAFE)
            d.update(ref=ref, currency=ccy, checks=checks, changes=changes, links=sorted(links))
            items.append(d)
    links = []
    for r in db.execute(
        """SELECT b.reason,b.ticket FROM batch_hits h JOIN batch_issues b USING(ticket)
              JOIN cases c ON c.id=h.ticket WHERE h.run=? AND b.family=? AND c.project=? ORDER BY b.reason""",
        (run["id"], run["family"], project),
    ):
        if r["reason"] in issues:
            links.append(dict(id=r["ticket"], reason=r["reason"], count=issues[r["reason"]]))
    meta = dict(
        id=run["id"],
        family=run["family"],
        revision=run["revision"],
        demo=bool(run["demo"]),
        sha=run["sha"],
        view=table,
        name=cfg["name"],
        scheme=cfg["scheme"],
        grain=grain,
        date=cfg["date"],
        fields=fields,
        groups=cfg["groups"],
        value=cfg["value"],
        attributes=cfg["fields"],
        units=cfg["units"],
        tolerance=cfg["groupTolerance"] if table == "rollups" else cfg["tolerance"],
        sameSource=cfg["sameSource"],
        docs={s: snapshot(d) for s, d in docs.items()},
    )
    if cfg.get("wire"):
        meta["wire"] = True
    if cfg.get("grid"):
        meta["matrix"] = True
    if "quality" in body:
        from . import delta_quality

        delta_quality.attach(service, db, project, meta, items, links, body["quality"], verify)
    reasons = Counter(r["reason"] for r in items)
    cues = [
        dict(reason=key, count=count, tip=TIPS.get(key, "逐项核对两侧记录"))
        for key, count in reasons.most_common()
    ]
    if "quality" in meta:
        cues.insert(
            0,
            dict(
                reason="同口径质量命中",
                count=meta["quality"]["total"],
                tip="双侧测试已定位，需另核实规则适用条件和应报值。",
            ),
        )
    data = dict(run=meta, items=items, links=links, cues=cues)
    # UI affordance only. Reverify the actual material, product and snapshot in source_trial.
    left = cfg["left"]
    if (
        grain == "明细"
        and cfg["value"]["left"]
        and not cfg.get("wire")
        and not cfg.get("grid")
        and left.get("header") == 1
        and left.get("delimiter") == ","
        and (docs["left"].get("extractId") or docs["left"].get("mergeId"))
    ):
        data["trialSource"] = True
    data["stamp"] = standard_spec.digest([project, meta, items, links])
    return data


def live_issues(db, project, facts):
    result = []
    for item in facts["links"]:
        row = db.execute(
            "SELECT content,version FROM cases WHERE id=? AND project=?", (item["id"], project)
        ).fetchone()
        if not row:
            raise ValueError("关联问题丢失，请核对项目备份")
        data = json.loads(row["content"])
        result.append(
            item
            | dict(
                status=data["status"], owner=data["owner"], category=data["category"], version=row["version"]
            )
        )
    return result


def signature(run):
    cfg = json.loads(run["config"])
    if w := cfg.get("wire"):
        w.pop("docs", None)
        w["formats"] = {s: {k: v for k, v in cfg[s].items() if k != "id"} for s in ("left", "right")}
    return {
        k: v
        for k, v in cfg.items()
        if k not in ("left", "right", "name", "sameSource", "filing", "filingSeq", "origin", "replaces")
    }


def replacements(db, project, facts):
    src = facts["run"]
    original = batches._run(db, project, src["id"], True)
    cfg = signature(original)
    out = []
    for row in db.execute(
        """SELECT r.* FROM batch_runs r WHERE r.project=? AND r.family<>? AND r.state='ready'
            AND r.created>=? AND NOT EXISTS (SELECT 1 FROM batch_runs n WHERE n.family=r.family AND n.revision>r.revision
            AND n.state NOT IN ('failed','cancelled')) ORDER BY r.created DESC,r.rowid DESC""",
        (project, src["family"], original["created"]),
    ):
        if bool(row["demo"]) != src["demo"] or signature(row) != cfg:
            continue
        conf = json.loads(row["config"])
        if conf["sameSource"]:
            continue
        doc = batches._docs(db, project, conf)
        if doc["right"]["sha"] == src["docs"]["right"]["sha"]:
            continue
        out.append(
            dict(
                id=row["id"],
                name=conf["name"],
                revision=row["revision"],
                created=row["created"],
                left=doc["left"]["name"],
                right=doc["right"]["name"],
            )
        )
    return out


def compare_later(service, db, project, facts, *, verify=False, replacement="", proof=None):
    src = facts["run"]
    run = db.execute(
        """SELECT * FROM batch_runs WHERE project=? AND family=? AND revision>?
          AND state NOT IN ('failed','cancelled') ORDER BY revision DESC LIMIT 1""",
        (project, src["family"], src["revision"]),
    ).fetchone()
    if replacement:
        if not any(v["id"] == replacement for v in replacements(db, project, facts)):
            raise ValueError("请选择另行建立的同口径复测批次，且须使用新的基准文件")
        run = batches._run(db, project, replacement, True)
    if not run:
        return None
    header = {k: run[k] for k in ("id", "revision", "state", "sha")}
    header["replacement"] = bool(replacement)
    if run["state"] != "ready":
        return dict(**header, items=[], counts={}, clear=False)
    path = (
        batches.verify_result(service, project, run)
        if verify
        else batches.result(service, project, run["id"])
    )
    table = src["view"]
    if table not in ("results", "rollups"):
        raise ValueError("差异粒度无效")
    entries = []
    expected = {v["ref"]: v["expected"] for v in proof["math"]["items"]} if proof else {}
    with batch_queries.reader(path) as result, localcontext() as ctx:
        ctx.prec = 80
        for row in facts["items"]:
            r = result.execute(f"SELECT * FROM {table} WHERE k=?", (row["k"],)).fetchone()
            state = (
                "移除待核实"
                if not r or r["reason"] == "已移除"
                else "未再检出"
                if not r["flag"]
                else "仍有异常"
                if r["reason"] == row["reason"]
                else "异常变化"
            )
            target = expected.get(row["ref"])
            if (
                state == "未再检出"
                and target is not None
                and any(
                    r[k] is None or abs(Decimal(r[k]) - Decimal(target)) > Decimal(src["tolerance"])
                    for k in ("lv", "rv")
                )
            ):
                state = "仍偏离复算"
            details = {}
            if state in ("未再检出", "仍偏离复算") and proof and proof.get("fieldTrace"):
                from . import delta_fields

                check = delta_fields.retest(result, row, proof["fieldTrace"])
                if check:
                    details["fieldChecks"] = check
                    if not all(c["ok"] for c in check):
                        state = "仍偏离应报字段"
            fields = ("reason", "lc", "rc", "lv", "rv", "delta", "change")
            if "quality" in src:
                fields += ("ll", "rl")
            entries.append(
                dict(
                    ref=row["ref"],
                    expected=target,
                    state=state,
                    **details,
                    **{k: r[k] if r else None for k in fields},
                )
            )
    if "quality" in src:
        from . import delta_quality

        header["quality"] = delta_quality.retest(service, db, project, facts, run, entries, verify)
    counts = Counter(d["state"] for d in entries)
    return dict(**header, items=entries, counts=dict(counts), clear=counts["未再检出"] == len(entries))
