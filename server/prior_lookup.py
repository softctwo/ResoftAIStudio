"""Apply approved evidence to the receiving project's dictionary candidates, before expert review."""

from __future__ import annotations

from collections import Counter, defaultdict

from . import agent_discover as discovery, agent_fields as fields, prior_contract as contract
from . import prior_store as store, standard_spec as spec
from .reconciliation import required


def alive(db, project, data):
    for b in data["branches"]:
        for ref in b.get("prior", {}).get("refs", []):
            r = db.execute(
                "SELECT * FROM mapping_precedents WHERE id=? AND project!=? AND state=?",
                (ref["key"], project, store.ACTIVE),
            ).fetchone()
            if not r or spec.digest([r["id"], r["token"]]) != ref["stamp"]:
                return False
            store.payload(r)
    return True


def match(db, project, pins, targets, main, body, cols):
    tags = contract.tags(db, body)
    if not body.get("source") == main["id"]:
        raise ValueError("请选择对应的主表")
    if not 1 <= len(cols) <= 4096:
        raise ValueError("未查到指定来源或来源列数超限")
    if len({v["field"].casefold() for v in targets}) != len(targets):
        raise ValueError("目标物理字段名不唯一，不能引入参考")
    shape = contract.capture(main["table"], cols, targets, pins["table"])
    targets_by_hash = {contract.digest(t, True): t for t in targets}
    inputs = {contract.digest(c, False): c for c in cols}
    by_id = defaultdict(lambda: defaultdict(set))
    counters = Counter()
    refs = []
    # The receiver only sees its own local columns and matching rule names, never the source text or names.
    history = db.execute(
        """SELECT * FROM mapping_precedents
        WHERE project!=? AND state=? AND product=? AND topic=? ORDER BY id LIMIT 401""",
        (project, store.ACTIVE, tags["product"], tags["topic"]),
    )
    for j, row in enumerate(history):
        if j >= 400:
            raise ValueError("同产品和场景的参考过多，请由管理员细分场景代号")
        if row["edition"] != tags["edition"]:
            counters["edition"] += 1
            continue
        signatures = store.payload(row)["public"]
        if signatures.get("kind"):
            continue
        if signatures["shape"] != shape:
            counters["shape"] += 1
            continue
        use = False
        for entry in signatures["items"]:
            t = targets_by_hash.get(entry["goal"])
            c = inputs.get(entry["origin"])
            if not t or not c or not contract.compatible(t, c, entry["rule"]):
                counters["definition"] += 1
                continue
            by_id[t["id"]][c["field"], entry["rule"]].add(row["project"])
            use = True
        if use:
            refs.append(dict(key=row["id"], stamp=spec.digest([row["id"], row["token"]])))
    matches = [
        dict(
            field=t["id"],
            label=t["name"],
            column=t["field"],
            options=[
                dict(source=k[0], rule=k[1], count=len(projects))
                for k, projects in sorted(by_id[t["id"]].items())
            ],
        )
        for t in targets
        if t["id"] in by_id
    ]
    if any(len(m["options"]) > 12 for m in matches):
        raise ValueError("同字段历史方案超过 12 种，请缩小适用范围")
    data = dict(
        source=main["id"],
        **tags,
        matched=len(matches),
        conflicts=sum(len(m["options"]) > 1 for m in matches),
        skipped=dict(counters),
        refs=refs,
    )
    data["token"] = spec.digest([project, pins["token"], data, matches])
    return data, matches


def preview(db, project, body):
    _, _, targets, pins = discovery.context(db, project, body)
    if body.get("token") != pins["token"]:
        raise ValueError("分析范围已变化，请重新分析")
    if body.get("kind") == "assembly-v1":
        from . import prior_recipes

        return prior_recipes.preview(db, project, pins, targets, body)
    if body.get("kind") or body.get("systems"):
        raise ValueError("请核实验收参考类型")
    asset = required(body.get("asset", ""), 40)
    table = required(body.get("table", ""), 200)
    if asset not in {s["id"] for s in pins["assets"]}:
        raise ValueError("当前项目没有该来源版本")
    main = dict(id=spec.digest([asset, table])[:24], asset=asset, table=table)
    data, matches = match(db, project, pins, targets, main, body, fields.metadata(db, main))
    data.pop("refs")
    return data | dict(matches=matches)


def bind(db, project, pins, targets, branch, body, cols):
    if body.get("kind") == "assembly-v1":
        from . import prior_recipes

        return prior_recipes.bind(db, project, pins, targets, branch, body)
    if body.get("kind") or body.get("systems"):
        raise ValueError("请核实验收参考类型")
    data, matches = match(db, project, pins, targets, branch["main"], body, cols)
    if not matches or body.get("token") != data["token"] or body.get("confirmed") is not True:
        raise ValueError("验收参考已变化或未确认，请重新匹配并核对适用范围")
    look = {c["field"]: c for c in cols}
    rows = {v["field"]: v["options"] for v in matches}
    for t, row in zip(targets, branch["rows"], strict=True):
        prior = rows.get(t["id"])
        if not prior:
            continue
        chosen = []
        for p in prior:
            col = look[p["source"]]
            c = fields.candidate(t, branch["main"], col, "主表", [])
            c["rule"] = p["rule"]
            c["support"] = p["count"]
            c["why"] = f"{data['product']} {data['edition']} / {data['topic']} · {p['count']} 个已验收项目"
            c["risks"] = [s for s in c["risks"] if s != "无名称匹配"] + ["逐项核对本机构定义与边界"]
            chosen.append(c)
        ids = {c["id"] for c in chosen}
        remaining = [opt for opt in row["options"] if opt["id"] not in ids]
        hidden = max(0, row["total"] - len(row["options"]))
        row.update(options=chosen + remaining, total=len(chosen) + len(remaining) + hidden)
        if len(chosen) > 1:
            row.update(
                status="验收分歧",
                proposed="",
                ask="已验收项目间存在不同取法，请核实版本、二次开发和口径边界，不能按票数决定。",
            )
        elif row["status"] in (fields.AGG, fields.AMBIGUOUS) or remaining or hidden:
            row.update(
                proposed="",
                status=fields.AGG if row["status"] == fields.AGG else fields.AMBIGUOUS,
                ask="对照本机构候选与历史取法，先确认应取哪列、是否需要汇总，再核实一笔独立样本。",
            )
        else:
            row.update(
                status="验收参考",
                proposed=chosen[0]["id"],
                ask="核对本机构产品版本、二次开发、时点、空值和单位，提供独立反例与业务凭据。",
            )
    branch.update(prior=data, stats=dict(Counter(r["status"] for r in branch["rows"])))


def requested(body, chosen):
    values = body.get("priors", [])
    if not isinstance(values, list) or len(values) > len(chosen):
        raise ValueError("请按主表分别核实验收参考")
    result = {}
    for v in values:
        if not isinstance(v, dict) or v.get("source") not in chosen or v["source"] in result:
            raise ValueError("验收参考与本次分析范围不符")
        result[v["source"]] = v
    return result
