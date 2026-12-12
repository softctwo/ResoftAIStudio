"""Reuse plans across *explicitly selected* editions, without carrying over sign-off."""

from __future__ import annotations
from collections import Counter
import json
from . import requirements
from .intake import digest, encode
from .workbench import checked
from .reconciliation import required


def _read(db, project, asset):
    records = []
    for row in db.execute(
        "SELECT * FROM trace_items WHERE project=? AND asset=? ORDER BY ordinal", (project, asset)
    ):
        c = json.loads(row["clause"])
        # Keep punctuation, case, numbers and all internal spaces. A change within
        # a quoted code, unit or number can materially change its meaning.
        records.append(((c.get("article", ""), c["text"]), row, c, json.loads(row["data"])))
    return records


def reuse(db, project, body, apply, person):
    source = requirements.by_asset(db, project, checked(body.get("from"), 40))
    target = requirements.by_asset(db, project, checked(body.get("asset"), 40))
    if source["version"] >= target["version"]:
        raise ValueError("请选择本项目更早归档的发文作为参照")
    old = _read(db, project, source["id"])
    new = _read(db, project, target["id"])
    before, after = Counter(x[0] for x in old), Counter(x[0] for x in new)
    known = {k: (r, c, v) for k, r, c, v in old if before[k] == 1}
    candidates = []
    lineage = {}
    counts = Counter()
    for key, row, clause, v in new:
        if not before[key]:
            counts["unmatched"] += 1
        elif after[key] != 1 or before[key] != 1:
            counts["ambiguous"] += 1
        elif row["version"] != 1 or row["state"] != "待研判":
            counts["handled"] += 1
        else:
            prev, old_clause, plan = known[key]
            if (
                prev["version"] <= 1
                or prev["state"] in ("待研判", "已退回", "不适用")
                or plan["category"] == "不适用"
            ):
                counts["noPlan"] += 1
                continue
            keys = ("category", "title", "priority", "owner", "action", "criteria")
            candidate = {k: plan[k] for k in keys}
            candidates.append(
                dict(
                    id=row["id"],
                    number=clause["id"],
                    source=prev["id"],
                    revision=prev["version"],
                    original=old_clause["id"],
                    text=clause["text"],
                    plan=candidate,
                )
            )
            lineage[row["id"]] = (row, v | candidate)
    signature = digest(encode([source["id"], target["id"], candidates]))
    if not apply:
        return dict(
            token=signature,
            total=len(new),
            unmatched=counts["unmatched"],
            ambiguous=counts["ambiguous"],
            handled=counts["handled"],
            noPlan=counts["noPlan"],
            items=candidates,
        )
    if body.get("confirmed") is not True or signature != body.get("token"):
        raise ValueError("请重新核对新旧发文的匹配范围和版本")
    chosen = body.get("ids")
    if (
        not isinstance(chosen, list)
        or not 1 <= len(chosen) <= 500
        or any(not isinstance(k, str) or k not in lineage for k in chosen)
        or len(set(chosen)) != len(chosen)
    ):
        raise ValueError("请选择当前可沿用的要求")
    actor = required(body.get("actor"), 40, "请填写经办人")
    for c in candidates:
        if c["id"] not in chosen:
            continue
        row, data = lineage[c["id"]]
        requirements._save(
            db,
            row,
            "实施中",
            data,
            actor,
            person,
            "沿用方案",
            f"发文 V{source['version']} · {c['original']} · 方案 V{c['revision']}。请重新核实范围和期限。",
        )
    return dict(count=len(chosen))
