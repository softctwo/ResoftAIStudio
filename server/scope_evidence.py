"""Resolve a report row only against live candidates in the same project.
A claim links a specific edition. Updates invalidate review instead of rolling it forward.
"""

from __future__ import annotations
from collections import Counter, defaultdict
import re
from . import book_reviews, implementation_sources, rulebooks
from . import dossier_sources as source, interview_form, local_model, meta_lineage, requirements, trace_proof
from .scope_plan import STAGES, keytext


def clauses(db, project, proof):
    for doc in db.execute(
        "SELECT id,title,digest FROM catalog_assets WHERE project=? AND kind='policy'", (project,)
    ):
        for r in requirements.matrix(db, project, doc["id"], proof)["items"]:
            ok = r["state"] == "已验收" and not r["blocked"]
            yield source._entry(
                "policy",
                r["id"],
                doc["id"] + ":" + r["id"],
                r["number"] + " · " + r["title"],
                "V" + str(r["version"]),
                doc["title"] + " · " + r["state"],
                r["updated"],
                raw=[r["version"], r["state"], r["blocked"], doc["digest"]],
                blocks=[] if ok else ["监管要求尚未验收或已要求重验"],
            )


def scenes(db, project, proof):
    book = proof.book
    if not book:
        return
    when = db.execute(
        "SELECT created FROM mapping_books WHERE project=? AND version=?", (project, proof.version)
    ).fetchone()[0]
    dictionary = meta_lineage.editions(db, project, book)
    stamp = source.signature([book.digest, dictionary])
    unreviewed = book_reviews.blocker(db, project, proof.version)
    for row in interview_form.overview(book):
        key = row["id"]
        notes = []
        try:
            scene = book.scene(key)
            if not scene.info["ready"]:
                notes.append("场景尚不可联调，请先检查取数设计")
        except ValueError as exc:
            notes.append(str(exc))
        if book.issues:
            notes.append("工作簿存在结构问题，请先排查影响")
        if unreviewed:
            notes.append(unreviewed)
        if row["gaps"]:
            notes.append(f"本场景仍有 {row['gaps']} 行取数缺口")
        item = source._entry(
            "mapping",
            source.signature(key)[:32],
            proof.version,
            row["target"] + " · " + row["label"] + " · " + row["name"],
            "V" + str(proof.version),
            key + f" · {row['links']} 行取数 · {row['fields']} 个字段",
            when,
            raw=[stamp, key],
            blocks=notes,
            warnings=[f"本版工作簿尚有 {book.pending} 项访谈待确认，请核实本场景"] if book.pending else [],
        )

        item.update(scene=key, target=row["target"])
        yield item


def rules(db, project, period):
    # A future revision cannot invalidate an older reporting period.
    cases = db.execute(
        """SELECT * FROM (SELECT *,row_number() OVER(PARTITION BY series ORDER BY revision DESC) seq
      FROM rule_editions WHERE project=? AND state IN ('已发布','已停用') AND start<=?
      AND (end='' OR end>=?)) WHERE seq=1""",
        (project, period, period),
    )
    for r in cases:
        blocks = []
        try:
            rulebooks.check_live(db, project, r, period)
        except ValueError as exc:
            blocks.append(str(exc))
        yield source._entry(
            "rulebook",
            r["series"],
            r["id"],
            r["title"],
            f"R{r['revision']}",
            f"{r['state']} · {r['nrules']} 条规则 · {r['start']} 至 {r['end'] or '未限定'}",
            r["reviewed"] or r["created"],
            raw=[r["digest"], r["state"], r["start"], r["end"]],
            blocks=blocks,
            sample=r["demo"],
        )


def catalog(db, project, period):
    proof = trace_proof.Proof(db, project)

    def all_items():
        yield from clauses(db, project, proof)
        yield from (item for item in source._design(db, project, proof, only_dictionary=True))
        yield from scenes(db, project, proof)
        yield from implementation_sources.records(db, project, {"meeting"}, proof.version)
        yield from rules(db, project, period)
        for kind in ("extract", "quality", "batch"):
            yield from source._runs(db, project, kind, proof, with_period=True)
        yield from source._pg_returns(db, project, proof, with_period=True)

    output = {}
    for r in all_items():
        k = r["kind"]
        stage = "extract" if k == "pg" else k
        if stage not in STAGES:
            continue
        item = r | dict(stage=stage, date=r.get("date", ""))
        if stage in ("test", "compliance", "cross") and not item["date"]:
            item["warnings"] = [*item["warnings"], "测试计划未锁定报告日，请从原始材料核实日期并在说明中记录"]
        if item["sample"]:
            item["blocks"] = [*item["blocks"], "演练材料不能用作本期交付证据"]
        item["seal"] = source.signature(
            [item["key"], item["id"], item["digest"], item["blocks"], item["warnings"], item["date"]]
        )
        output[item["key"]] = item
    return output


def snapshot(item):
    return {k: item[k] for k in ("key", "id", "kind", "stage", "title", "revision", "date", "seal")}


def matches(item, period):
    return not item["date"] or item["date"] == period


def cell(period, refs, items):
    if not refs:
        return dict(state="缺证据", amount=0)
    stale = []
    blocks = []
    warnings = []
    for ref in refs:
        current = items.get(ref["key"])
        if not current or current["seal"] != ref["seal"] or not matches(current, period):
            stale.append(ref["title"] + " · 版本、依据或执行状态已变化")
        if current:
            blocks.extend(current["blocks"])
            warnings.extend(current["warnings"])
    state = "待重核" if stale else "受阻" if blocks else "需说明" if warnings else "已关联"
    return dict(
        state=state, amount=len(refs), problem=(stale + blocks + warnings + [""])[0], warnings=len(warnings)
    )


def applicable(row, item):
    # Identifiers explicitly set on matrix inputs are stronger evidence than the batch name.
    if item.get("code") and keytext(item["code"]) != keytext(row["code"]):
        return False
    if item.get("org") and re.fullmatch(r"[0-9]+", row["unit"]) and item["org"] != row["unit"]:
        return False
    return True


def rank(row, item):
    content = keytext(item["title"] + " " + item["summary"])
    reasons = []
    points = 0
    code = keytext(row["code"])
    exact = bool(code and keytext(item.get("code", "")) == code)
    if exact or (
        len(code) >= 2
        and not code.isdecimal()
        and re.search(r"(?<![a-z0-9])" + re.escape(code) + r"(?![a-z0-9])", content)
    ):
        reasons.append("编号吻合")
        points += 10
    title = keytext(row["title"])
    if len(title) >= 3 and not title.isdecimal() and title in content:
        reasons.append("名称吻合")
        points += 8
    for k, label in (("unit", "口径"), ("regime", "制度")):
        cue = keytext(row[k])
        if len(cue) >= 2 and cue in content:
            reasons.append(label + "吻合")
            points += 2
    return points, reasons


def options(row, stage, period, items):
    result = []
    for item in items.values():
        if item["stage"] == stage and matches(item, period) and applicable(row, item):
            score, reasons = rank(row, item)
            result.append(item | dict(score=score, reasons=reasons))
    return sorted(result, key=lambda i: (-i["score"], bool(i["blocks"]), -i["updated"], i["key"]))


def recommend(views, period, items, chosen, use_model):
    # Limit the local model to ordering verified categories. It never picks a
    # report identifier, performs a write or receives a customer field name.
    counts = Counter()
    due = Counter()
    groups = defaultdict(list)
    for row in views:
        if row["id"] not in chosen:
            continue
        for stage, entry in row["cells"].items():
            if entry["state"] in ("待重核", "受阻", "缺证据"):
                counts[stage] += 1
                due[stage] += int(row["late"])
                groups[stage].append(row)
    order = sorted(counts, key=lambda k: (-due[k], -counts[k], list(STAGES).index(k)))
    mode = "内置优先级"
    if use_model and len(order) > 1:
        try:
            plan = [dict(环节=STAGES[k], 逾期=due[k], 缺口=counts[k]) for k in order]
            selected = local_model._generate(
                "按逾期数量、上游依赖和缺口数，选最应优先核实的环节。",
                {"环节统计": plan},
                {"priority": {"type": "string", "enum": [STAGES[k] for k in order]}},
                64,
            )["priority"]
            key = next(k for k in order if STAGES[k] == selected)
            order.remove(key)
            order.insert(0, key)
            mode = local_model.status()["model"] + " · 本地排序"
        except (ValueError, KeyError, StopIteration):
            mode = "模型未给出有效结果 · 采用内置优先级"
    summary = [dict(key=k, missing=counts[k], late=due[k]) for k in order]
    proposals = []
    unresolved = Counter()
    for k in order:
        for row in groups[k]:
            if row["cells"][k]["state"] != "缺证据":
                unresolved["已有问题或版本更新，需逐项处理"] += 1
                continue
            opts = [
                o
                for o in options(row, k, period, items)
                if o["score"] >= 8
                and not o["blocks"]
                and not o["warnings"]
                and (not o.get("org") or keytext(o["org"]) == keytext(row["unit"]))
            ]
            if len(opts) != 1:
                unresolved["同名候选不唯一" if opts else "缺少明确匹配的有效结果"] += 1
                continue
            hit = opts[0]
            # Subsetting the review must never hide collisions with another report
            # or institution. A shared result needs a deliberate manual binding.
            if any(
                other["id"] != row["id"]
                and k in other["cells"]
                and applicable(other, hit)
                and (not hit.get("org") or keytext(hit["org"]) == keytext(other["unit"]))
                and rank(other, hit)[0] >= 8
                for other in views
            ):
                unresolved["同一结果可能覆盖多表或多个机构，需逐项说明"] += 1
                continue
            proposals.append(
                dict(
                    id=row["id"], revision=row["revision"], stage=k, ref=snapshot(hit), reasons=hit["reasons"]
                )
            )
    return dict(summary=summary, mode=mode, proposals=proposals, others=dict(unresolved))
