"""Project-scoped inspection, guidance and dispatch for multi-source tie-outs."""

from __future__ import annotations

import json

from . import (
    cross_core,
    cross_demo,
    cross_edition,
    cross_exchange,
    cross_pack,
    cross_plan,
    local_model,
    operations,
    quality,
    quality_evidence,
    volume_limits,
)
from .workbench import checked


def _page(body):
    page = body.get("page", 1)
    if type(page) is not int or not 1 <= page <= volume_limits.page_cap(cross_core.MAX_CHECKS):
        raise ValueError("页码无效")
    return page, 25


def rows(service, run, body):
    page, size = _page(body)
    args = []
    filters = []
    for param in ("rule", "change", "reason"):
        value = checked(body.get(param, ""), 64)
        if value:
            filters.append(param + "=?")
            args.append(value)
    state = checked(body.get("state", "failed"), 16)
    if state not in ("failed", "pass", "all"):
        raise ValueError("未知检查状态")
    if state != "all":
        filters.append("flag=?")
        args.append(int(state == "failed"))
    q = checked(body.get("q", ""), 128)
    if q:
        filters.append("instr(lower(g),lower(?))")
        args.append(q)
    where = " FROM checks" + (" WHERE " + " AND ".join(filters) if filters else "")
    with quality_evidence.evidence(service, run) as db:
        total = db.execute("SELECT COUNT(*)" + where, args).fetchone()[0]
        items = [
            dict(r) | dict(keys=json.loads(r["g"]), prior=json.loads(r["prior"]) if r["prior"] else None)
            for r in db.execute(
                "SELECT *" + where + " ORDER BY flag DESC,rule,g LIMIT ? OFFSET ?",
                [*args, size, (page - 1) * size],
            )
        ]
    return dict(items=items, page=page, size=size, total=total)


def inspect(service, run, parent, body):
    page, size = _page(body)
    prior = body.get("previous") is True
    if prior and not parent:
        raise ValueError("该轮没有上轮记录")
    viewed = parent if prior else run
    cfg = json.loads(viewed["config"])
    group = checked(body.get("g"), 3072)
    rule = checked(body.get("rule"), 24)
    src = checked(body.get("src"), 24)
    metric = checked(body.get("metric", ""), 24)
    if src not in cfg["inputs"]:
        raise ValueError("来源不存在")
    if metric and not any(m["id"] == metric and m["source"] == src for m in cfg["plan"]["metrics"]):
        raise ValueError("请选择当前表的有效指标")
    where = " FROM raw WHERE g=? AND src=?"
    args = [group, src]
    if metric:
        where += " AND json_type(matched,?) IS NOT NULL"
        args.append("$." + metric)
    with quality_evidence.evidence(service, viewed) as db:
        check = db.execute("SELECT * FROM checks WHERE rule=? AND g=?", (rule, group)).fetchone()
        if not check:
            raise ValueError("该轮没有此分组或勾稽关系")
        bucket = db.execute("SELECT * FROM buckets WHERE g=?", (group,)).fetchone()
        total = db.execute("SELECT COUNT(*)" + where, args).fetchone()[0]
        items = [
            dict(line=r["line"], cells=json.loads(r["cells"]), matched=json.loads(r["matched"]))
            for r in db.execute(
                "SELECT *" + where + " ORDER BY line LIMIT ? OFFSET ?", [*args, size, (page - 1) * size]
            )
        ]
    return dict(
        revision=viewed["revision"],
        name=cfg["inputs"][src]["name"],
        source=cfg["inputs"][src]["source"],
        headers=cfg["inputs"][src]["headers"],
        totals=json.loads(bucket["totals"]),
        result={key: check[key] for key in ("lv", "rv", "delta", "reason", "problem")},
        items=items,
        total=total,
        size=size,
        page=page,
    )


TIPS = {
    "复测缺组": (
        "先恢复核对范围",
        "核实全部表的机构清单、币种及抽取批次。补回缺组后按原口径复测，不能直接结案。",
    ),
    "无匹配": ("核对来源和筛选", "逐个切换来源，检查机构编码、前导零、币种及过滤条件，区分无数据和未报送。"),
    "单值重复": ("定位报表粒度", "查看重复来源行，检查是否遗漏业务分层，或同一机构重复导入了多个版本。"),
    "数值无效": ("检查源字段", "核实空值、格式与小数精度。笔数需为非负整数，非法值不会被当作零。"),
    "超出容差": (
        "复算指标贡献",
        "对照两侧原币单位、逐行筛选和分项范围。先检查笔数与单值粒度，再沿用同一口径复算。",
    ),
}


def analyze(run, model):
    if run["state"] != "ready":
        raise ValueError("请在计算完成后分析")
    reasons = json.loads(run["summary"])["reasons"]
    options = [
        dict(reason=k, count=reasons[k], title=v[0], note=v[1]) for k, v in TIPS.items() if reasons.get(k)
    ]
    mode = "按复核依赖排序"
    notice = ""
    if model and len(options) > 1:
        choices = [x["reason"] for x in options]
        try:
            choice = local_model._generate(
                "仅从候选异常中选一种优先排查，优先考虑范围缺失、数据不可计算、重复，再考虑数值偏差。",
                {"候选异常": {k: reasons[k] for k in choices}},
                {"reason": {"type": "string", "enum": choices}},
                48,
            )["reason"]
            if choice not in choices:
                raise ValueError("无效类型")
            options.sort(key=lambda r: r["reason"] != choice)
            mode = local_model.status()["model"] + " · 本地排序"
        except (KeyError, TypeError, ValueError):
            notice = "本地模型不可用或输出无效，保留规则建议。"
    elif model and options:
        notice = "只有一种异常，无需模型排序。"
    return dict(options=options, mode=mode, notice=notice)


def handle(service, body, person=None):
    op = checked(body.get("op"), 20)
    project = checked(body.get("project"), 50)
    with service.db() as db:
        operations._require_project(db, project)
        if op == "runs":
            return [
                quality._view(db, r)
                for r in db.execute(
                    """SELECT * FROM quality_runs WHERE project=?
                    AND json_extract(config,'$.plan.kind')='cross' ORDER BY created DESC,rowid DESC LIMIT 150""",
                    (project,),
                )
            ]
        if op == "editions":
            return dict(items=cross_edition.catalogs(db, project))
        if op in ("detail", "rows", "inspect", "stop", "close", "analyze", "download", "plan"):
            run = quality._get(db, project, body.get("id"))
            cfg = json.loads(run["config"])
            if cfg["plan"]["kind"] != "cross":
                raise ValueError("请从单表测试查看此记录")
            if op == "detail":
                return quality._view(db, run, True)
            parent = quality._get(db, project, run["parent"]) if run["parent"] else None
    if op == "template":
        return cross_exchange.workbook()
    if op == "plan":
        return cross_exchange.workbook(cfg["plan"])
    if op == "import":
        return dict(plan=cross_exchange.parse(checked(body.get("encoded"), 4 * 1024 * 1024)))
    if op == "packs":
        return cross_pack.catalog()
    if op == "pack":
        return cross_pack.load(body.get("id"))
    if op == "importPack":
        return cross_pack.import_text(body.get("text", ""))
    if op == "packCheck":
        compiled = (
            cross_pack.load(body.get("id"))
            if body.get("id")
            else cross_pack.import_text(body.get("text", ""))
        )
        return cross_pack.prepare_all(service, project, compiled, body.get("bindings"))
    if op == "demo":
        return cross_demo.materialize(service, project, body.get("stage"))
    if op == "reviewEdition":
        return cross_edition.confirm(service, project, body, person)
    if op in ("check", "submit"):
        cfg = cross_plan.prepare(service, project, body)
        if op == "submit":
            return quality.submit(service, project, body, cfg, person)
        with service.db() as db:
            return dict(digest=cross_plan.review(db, project, body, cfg), config=cfg)
    if op in ("stop", "close"):
        return quality.handle(service, body, person, matrix=True)
    if op == "rows":
        return rows(service, run, body)
    if op == "inspect":
        return inspect(service, run, parent, body)
    if op == "analyze":
        return analyze(run, body.get("model") is True)
    if op == "download":
        return cross_exchange.download(service, run, parent, body)
    raise ValueError("未知跨表勾稽操作")
