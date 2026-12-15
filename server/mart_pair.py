"""Reconcile a selected summary change to business keys in the two batches.

Replan from confirmed results. The client can choose the group position only.
Read both batches twice and recompute each control before returning changes.
"""

from decimal import Decimal, localcontext

from . import (
    dbx_connector as cx,
    mart_drill,
    mart_evidence,
    mart_query as query,
    mart_recheck,
    mart_store,
)
from .workbench import checked

SUPPORTED = {"sum", "count"} | query.PRESENCE
MAX_SHOW = 200


def blocked(profile, view, plan, row):
    kind = plan["operation"]
    if kind not in SUPPORTED:
        return "逐笔解释支持合计、笔数、空值或已填统计"
    if not plan["aggregate"]:
        return "请改用可在库内精确定位的代码等值条件"
    if not query.roles(view).get("key"):
        return "请先在联测配置中绑定业务键"
    if not row["before"] or not row["after"]:
        return "缺少同口径分组，请分别核实两批原始数据"
    if any(int(row[k][0]) > profile["limit"] for k in ("before", "after")):
        return "单组超过明细上限，请先按产品等维度细分再复查"
    if not all(isinstance(v, str) and cx.SAFE.fullmatch(v) for v in row["group"]):
        return "分组键含空值或非代码，不能直接定位"
    if query.roles(view).get("value") in plan["groups"]:
        return "请使用代码列分组后再复查"
    return ""


def _statements(profile, view, proof):
    plan = proof["plan"]
    return [query.statement(profile, view, b, plan) for b in proof["scopes"]]


def preview(service, project, who, body):
    if set(body) - {
        "op",
        "actor",
        "project",
        "profile",
        "recheckKey",
        "baseline",
        "retest",
        "position",
    }:
        raise ValueError("逐笔解释只允许选择已复查的分组")
    with service.db() as db:
        first, second = (
            mart_evidence.verify(db, project, who, body.get(k))
            for k in ("baseline", "retest")
        )
    pair = mart_recheck.compare(body["baseline"], body["retest"])
    i = body.get("position")
    if type(i) is not int or not 0 <= i < len(pair["rows"]):
        raise ValueError("请选择复查中的分组")
    proof, parents, profile, view, bounds = mart_drill._context(
        service, project, who, checked(body.get("recheckKey"), 80)
    )
    parent = proof["parent"]
    if (
        not proof.get("recheck")
        or first["id"] != parent["previous"]
        or profile["id"] != body.get("profile", profile["id"])
    ):
        raise ValueError("复查结果与原查询不符，请重新查询")
    original, row = parent["plan"], pair["rows"][i]
    problem = blocked(profile, view, original, row)
    if problem:
        raise ValueError(problem)
    scopes = [bounds, cx.scope(profile, second["scope"])]
    target, groups = original["field"], original["groups"]
    role = query.roles(view)
    keys = [role[r] for r in ("org", "key", "second", "currency") if role.get(r)]
    filters, _ = mart_drill._selection(view, original, [*row["group"], *row["before"]])
    plan = query.plan(
        profile,
        view,
        bounds,
        dict(operation="detail", field="", groups=[], filters=filters, limit=MAX_SHOW),
        derived=True,
    )
    if len(plan["exact"]) != len(filters):
        raise ValueError("无法精确定位到该分组，请另行复核")
    plan["columns"] = list(
        dict.fromkeys(
            [
                *view["scope"].values(),
                *keys,
                *groups,
                *(c[0] for c in plan["exact"]),
                *([target] if target else []),
            ]
        )
    )
    plan["paired"] = True
    plan["summary"] = (
        original["summary"]
        + "　·　"
        + " / ".join(row["group"] or ["全部"])
        + "　·　按 "
        + "、".join(keys)
        + " 逐笔核对"
    )
    data = dict(
        profile=profile["id"],
        stamp=parent["stamp"],
        schemaDigest=parent["schemaDigest"],
        view=view["id"],
        binding=parent["binding"],
        scopes=scopes,
        scope=scopes[1],
        keys=keys,
        previous=second["id"],
        engine="两批复算与复读",
        plan=plan,
        target=target,
        kind=original["operation"],
        groups=groups,
        controls=[cx.digest([*row["group"], *row[k]]) for k in ("before", "after")],
    )
    data["sql"] = _statements(profile, view, data)
    plan.pop("sql")
    if cx.digest(cx.inspect(profile, [view])) != data["schemaDigest"]:
        raise ValueError("视图结构有变，请重新查询")
    with service.db() as db:
        token = mart_store.permit(db, project, who, "pairs", data, parents=parents)
    return dict(
        token=token,
        keys=keys,
        scopes=scopes,
        sql=data["sql"],
        summary=plan["summary"],
        counts=[int(row[k][0]) for k in ("before", "after")],
        columns=plan["columns"],
    )


def _read(profile, view, proof, index):
    plan = proof["plan"]
    records = cx.read(
        profile, view, proof["scopes"][index], plan["columns"], exact=plan["exact"]
    )
    if len(records) > profile["limit"]:
        raise ValueError("分组超过批准的明细上限")
    seen = {}
    for row in records:
        key = tuple(row[k] for k in proof["keys"])
        if any(not s or not s.strip() or s != s.strip() for s in key):
            raise ValueError("业务组合键含空值或首尾空白，请先处理后重查")
        if key in seen:
            raise ValueError("业务组合键重复，不能唯一配对。请核对附加键或先查重复记录")
        seen[key] = row[proof["target"]] if proof["target"] else "1"
    control = dict(
        groups=proof["groups"], field=proof["target"], operation=proof["kind"], limit=1
    )
    result = query._format(view, control, records, dict(ignored=0))
    if result["total"] != 1 or cx.digest(result["rows"][0]) != proof["controls"][index]:
        raise ValueError("重新计算的笔数或统计值与复查结果不符，请先重新查询两批数据")
    return seen


def _weight(kind, present, value):
    if not present:
        return Decimal(0)
    if kind == "count":
        return Decimal(1)
    if kind == "sum":
        return query.amount(value)
    filled = bool((value or "").strip(" \t\r\n"))
    return Decimal(int(filled == kind.startswith("filled")))


def _label(proof, view):
    kind = proof["kind"]
    if kind == "sum":
        return "金额影响（" + view["unit"] + "）"
    if kind == "count":
        return ""
    return "已填笔数影响" if kind.startswith("filled") else "空值笔数影响"


def _explain(view, proof, first, second):
    kind = proof["kind"]
    label = _label(proof, view)
    raw = proof["target"] or "笔数"
    headers = [
        *proof["keys"],
        "变化类型",
        "原批次 " + raw,
        "复查批次 " + raw,
        "笔数影响",
    ]
    if label:
        headers.append(label)
    rows = []
    effects = {
        "仅原批次": [0, 0, Decimal(0)],
        "仅复查批次": [0, 0, Decimal(0)],
        "同键变化": [0, 0, Decimal(0)],
    }
    matched = 0
    for key in sorted(first.keys() | second.keys()):
        old = key in first
        new = key in second
        a, b = first.get(key), second.get(key)
        delta = _weight(kind, new, b) - _weight(kind, old, a)
        count = int(new) - int(old)
        if old and new and not delta:
            matched += 1
            continue
        state = "仅原批次" if not new else "仅复查批次" if not old else "同键变化"
        effect = effects[state]
        effect[0] += 1
        effect[1] += count
        effect[2] += delta
        rows.append(
            [
                *key,
                state,
                a if old else "未出现",
                b if new else "未出现",
                str(count),
                *([query.money(delta)] if label else []),
            ]
        )
    change = sum((s[2] for s in effects.values()), Decimal(0))
    check = [
        sum((_weight(kind, True, x) for x in one.values()), Decimal(0))
        for one in (first, second)
    ]
    if check[1] - check[0] != change or len(second) - len(first) != sum(
        s[1] for s in effects.values()
    ):
        raise ValueError("逐笔合计与分组差额不符，请重新查询")
    summary = dict(
        keys=proof["keys"],
        target=raw,
        label=label or "笔数影响",
        matched=matched,
        before=len(first),
        after=len(second),
        change=query.money(change),
        effects=[
            dict(state=k, rows=v[0], count=v[1], value=query.money(v[2]))
            for k, v in effects.items()
        ],
        fingerprints=[cx.digest(sorted(r.items())) for r in (first, second)],
    )
    return dict(
        headers=headers,
        rows=rows[:MAX_SHOW],
        total=len(rows),
        scanned=len(first) + len(second),
        filtered=len(first) + len(second),
        ignored=0,
        digest=cx.digest(rows),
        truncated=len(rows) > MAX_SHOW,
        average=False,
        contribution=summary,
    )


def execute(profile, proof):
    view = query.with_binding(cx.find(profile, proof["view"]), proof["binding"])
    if (
        cx.digest(cx.inspect(profile, [view])) != proof["schemaDigest"]
        or _statements(profile, view, proof) != proof["sql"]
    ):
        raise ValueError("逐笔核对的结构已改变，请重新查询")
    with localcontext() as ctx:
        ctx.prec = 72
        first, second = (_read(profile, view, proof, i) for i in (0, 1))
        for i, original in enumerate((first, second)):
            if _read(profile, view, proof, i) != original:
                raise ValueError("两次读取的业务键或取值不符，请待批次稳定后复查")
        return _explain(view, proof, first, second)
