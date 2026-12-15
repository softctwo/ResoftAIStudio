"""Validate a complete test contract against an authorized schema before querying any rows."""

from __future__ import annotations

from collections import Counter
import re
from . import dbx_connector as cx, mart_agent, mart_history, quality_core, mart_books
from .workbench import checked
from .reconciliation import required

SCALES = {"分": 0, "元": 2, "千元": 5, "万元": 6, "亿元": 10}
BASE = {"key", "currency", "value"}
TITLES = {"day": "报告日", "org": "机构", "batch": "跑批批次", **mart_agent.ROLES}


def _codes(raw):
    val = checked(raw, 236)
    if val:
        items = val.split("|")
        if len(items) != len(set(items)) or not all(
            re.fullmatch(r"[\w.-]{1,40}", item) for item in items
        ):
            raise ValueError("码值限文字、数字、短横线或点，请以竖线分隔且不要重复")
    return val


def _options(raw):
    if not isinstance(raw, dict):
        raise ValueError("请配置集市与采集口径")
    opts = {k: _codes(raw.get(k, "")) for k in ("currencies", "states")}
    length = raw.get("keyBytes", 64)
    signed = raw.get("allowNegative", False)
    relation = raw.get("combine", "union")
    encoding = raw.get("encoding", "utf-8")
    if type(length) is not int or not 1 <= length <= 2048 or type(signed) is not bool:
        raise ValueError("请核对业务键字节上限和负值选项")
    if relation not in ("union", "sum") or encoding not in ("utf-8", "gb18030"):
        raise ValueError("不支持的合并口径或采集编码")
    extra = raw.get("extra", [])
    if not isinstance(extra, list) or len(extra) > 24:
        raise ValueError("可增加最多 24 个核对字段")
    extra = [required(label, 32, "请填写附加核对字段名") for label in extra]
    if len(set(extra)) != len(extra) or set(extra) & set(TITLES.values()):
        raise ValueError("附加字段名称不能重复或与固定角色相同")
    return dict(
        **opts,
        keyBytes=length,
        allowNegative=signed,
        combine=relation,
        encoding=encoding,
        extra=extra,
    )


def _metrics(values, fields, has_report):
    if not has_report:
        if values:
            raise ValueError("未选报表层，不应配置报表指标")
        return []
    if not isinstance(values, list) or not 1 <= len(values) <= 48:
        raise ValueError("请为报表配置 1 至 48 个待复算指标")
    result = []
    for row in values:
        if not isinstance(row, dict):
            raise ValueError("报表指标格式不正确")
        code = required(row.get("code"), 64, "请填写指标代码")
        name = checked(row.get("name", ""), 64) or code
        method = row.get("method")
        where = checked(row.get("where", ""), 12)
        codes = _codes(row.get("codes", ""))
        if (
            method not in ("sum", "count")
            or where
            and where not in (set(fields) - BASE - {"second"})
            or bool(where) != bool(codes)
        ):
            raise ValueError(f"{code} 需配置金额合计或笔数，条件列和取值须同时设置")
        if any(r["code"] == code for r in result):
            raise ValueError(f"指标 {code} 重复配置")
        result.append(
            dict(code=code, name=name, method=method, where=where, codes=codes)
        )
    return result


def _technical(view, fields, opts, unit):
    """Generic structure checks. No legal coverage is inferred from these checks."""
    built = []
    sc = view["scope"]

    def add(field, check, message, arg=""):
        built.append(
            dict(
                id=f"BASE.{len(built) + 1:02d}",
                field=field,
                check=check,
                arg=arg,
                message=message,
            )
        )

    for role, col in sorted({**sc, **fields}.items()):
        if role.startswith("x"):
            continue
        add(col, "required", f"{col} 不得为空")
    keys = [sc["org"], fields["currency"], fields["key"]]
    if fields.get("second"):
        keys.append(fields["second"])
    add(
        fields["key"],
        "unique_with",
        "同日同批次业务键重复",
        "|".join(k for k in keys if k != fields["key"]),
    )
    add(
        sc["day"],
        "date8" if view["dateFormat"] == "YYYYMMDD" else "date",
        "核实日历日期和格式",
    )
    add(
        fields["value"],
        "decimal",
        f"核实金额精度及转换单位（{unit}）",
        f"38|{SCALES[unit]}",
    )
    if opts["currencies"]:
        add(fields["currency"], "enum", "币种不在本次范围", opts["currencies"])
    if opts["states"] and fields.get("state"):
        add(fields["state"], "enum", "核实风险分类与采集码表", opts["states"])
    return keys, built


def _checks(db, profile, view, fields, opts, unit, raw, day):
    keys, built = _technical(view, fields, opts, unit)
    custom = raw.get("rules", [])
    pins = raw.get("books", [])
    if (
        not isinstance(custom, list)
        or len(custom) > 48
        or not isinstance(pins, list)
        or len(pins) > 6
    ):
        raise ValueError("每个视图最多增加 48 条本次规则和 6 个发布版本")
    checks = []

    def add(title, plan, origin=None, columns=None):
        if plan.get("population"):
            raise ValueError(
                "本模块按报告日、机构和批次统一取数，带独立范围的规则请在单表测试中运行"
            )
        try:
            compiled = quality_core.prepare(
                plan, list(columns) if columns else view["columns"]
            )
        except ValueError as exc:
            raise ValueError(f"{view['label']} · {title} · {exc}") from None
        checks.append(
            dict(title=title, plan=compiled, book=origin, columnMap=columns or {})
        )

    add("内置结构校验", dict(name="基础检查", keys=keys, rules=built))
    if custom:
        add("项目补充规则", dict(name="补充检查", keys=keys, rules=custom))
    seen = set()
    for pin in pins:
        proof, plan = mart_books.resolve(db, profile, day, pin)
        if proof["id"] in seen:
            raise ValueError("重复选择了同一版本的检查依据")
        seen.add(proof["id"])
        add(proof["title"], plan, proof, mart_books.projection(view, pin, plan))
    return checks


def _bindings(profile, raw, opts):
    if (
        not isinstance(raw, list)
        or not 1 <= len(raw) <= 10
        or not all(isinstance(i, dict) for i in raw)
    ):
        raise ValueError("请配置集市和相关视图")
    views = [cx.find(profile, item.get("id")) for item in raw]
    counts = Counter(v["layer"] for v in views)
    if (
        counts["mart"] != 1
        or counts["report"] > 1
        or counts["wire"] > 1
        or len({v["id"] for v in views}) != len(views)
    ):
        raise ValueError("请选择一个集市，报表和报文各至多一个，视图不得重复")
    mart = next(
        item.get("fields")
        for item, v in zip(raw, views, strict=True)
        if v["layer"] == "mart"
    )
    extra = {f"x{i + 1}" for i in range(len(opts["extra"]))}
    if (
        not isinstance(mart, dict)
        or not BASE | extra <= set(mart) <= set(mart_agent.ROLES) | extra
    ):
        raise ValueError("集市须指定业务键、币种、余额及所有附加核对字段")
    if opts["states"] and "state" not in mart:
        raise ValueError("配置了风险分类码表，请先指定风险分类字段")
    for item, view in zip(raw, views, strict=True):
        roles = BASE if view["layer"] == "report" else set(mart)
        fields = item.get("fields")
        if (
            not isinstance(fields, dict)
            or set(fields) != roles
            or not all(
                c in view["columns"] and c not in view["scope"].values()
                for c in fields.values()
            )
            or len(set(fields.values())) != len(fields)
        ):
            raise ValueError(
                f"{view['label']} · 请逐项指定参与核对的字段，不得缺少、重复或使用范围列"
            )
        if (
            item.get("unit") != checked(item.get("unit"), 5)
            or item["unit"] not in cx.UNITS
        ):
            raise ValueError(f"{view['label']} · 请指定原始金额单位")
    return views, counts, mart


def prepare(service, profile, raw):
    if (
        not isinstance(raw, dict)
        or raw.get("profile") != profile["id"]
        or raw.get("stamp") != cx.digest(profile)
    ):
        raise ValueError("数据源配置已变更，请刷新并核实字段对应")
    name = required(raw.get("name"), 72, "请填写联测方案名称")
    bounds = cx.scope(profile, raw.get("scope"))
    options = _options(raw.get("options"))
    items = raw.get("bindings")
    views, counts, fields = _bindings(profile, items, options)
    metrics = _metrics(raw.get("metrics", []), fields, counts["report"])
    mode = raw.get("mode")
    outputs = [layer for layer in ("report", "wire") if counts[layer]]
    if (outputs and mode not in ("first", "history")) or (
        not outputs and mode != "mart"
    ):
        raise ValueError("请明确首次报送、已有历史，或仅检查集市")
    history = {}
    if mode == "history":
        inputs = raw.get("history")
        if not isinstance(inputs, dict) or set(inputs) != set(outputs):
            raise ValueError(
                "应为每个启用的报送层提供历史材料，请勿把缺材料记作首次报送"
            )
        for layer in outputs:
            history[layer] = mart_history.validate(
                service,
                profile,
                bounds,
                layer,
                inputs.get(layer),
                BASE if layer == "report" else set(fields),
            )
    elif raw.get("history"):
        raise ValueError("首次报送或仅检查集市时请移除历史材料")
    schemas = cx.inspect(profile, views)
    bindings = []
    with service.db() as db:
        for item, v in zip(items, views, strict=True):
            unit = item["unit"]
            checks = _checks(
                db, profile, v, item["fields"], options, unit, item, bounds["day"]
            )
            used = set(v["scope"].values()) | set(item["fields"].values())
            bindings.append(
                dict(
                    id=v["id"],
                    layer=v["layer"],
                    label=v["label"],
                    table=v["table"],
                    columns=v["columns"],
                    scope=v["scope"],
                    fields=item["fields"],
                    unit=unit,
                    checks=checks,
                    schema=schemas[v["id"]],
                    unmapped=[c for c in v["columns"] if c not in used],
                    sql=cx.select(
                        profile,
                        v,
                        bounds,
                        list(dict.fromkeys([*v["scope"].values(), *v["columns"]])),
                    ),
                )
            )
    return dict(
        name=name,
        profile=profile["id"],
        label=profile["label"],
        vendor=profile["vendor"],
        demo=profile["demo"],
        scope=bounds,
        stamp=cx.digest(profile),
        mode=mode,
        options=options,
        metrics=metrics,
        bindings=bindings,
        history=history,
        schemaDigest=cx.digest(schemas),
    )


def initial(profile):
    """Only a starting draft. Live data sources must supply period, batch and submission history."""
    from . import mart_fixture

    views = []
    for layer in cx.LAYERS:
        subset = [v for v in profile["views"] if v["layer"] == layer]
        views.extend(subset[:7] if layer == "source" else subset[:1])
    bindings = [
        dict(
            id=v["id"],
            unit=v["unit"],
            fields=mart_agent.hints(v)["fields"],
            rules=[],
            books=[],
        )
        for v in views
    ]
    detail = [
        item for v, item in zip(views, bindings, strict=True) if v["layer"] != "report"
    ]
    for key in ("second", "state", "product"):
        if not all(key in item["fields"] for item in detail):
            for item in detail:
                item["fields"].pop(key, None)
    sample = profile["demo"]
    bounds = dict(
        day=mart_fixture.DAY if sample else "",
        orgs=profile["orgs"][: 2 if sample else 1],
        batch=mart_fixture.BATCHES[0] if sample else "",
    )
    histories = {}
    if sample:
        for layer in ("report", "wire"):
            info = mart_history.peek(None, profile, bounds, layer, dict(example=True))
            histories[layer] = {k: info[k] for k in ("source", "sha", "fields", "unit")}
    return dict(
        name="贷款报送联测" if sample else profile["label"] + " · 批后联测",
        profile=profile["id"],
        stamp=cx.digest(profile),
        scope=bounds,
        bindings=bindings,
        mode="history"
        if sample
        else "mart"
        if all(v["layer"] not in ("report", "wire") for v in views)
        else "",
        options=_options(
            dict(currencies="CNY|USD", states="01|02|03|04|05") if sample else {}
        ),
        metrics=[
            dict(
                code=mart_fixture.METRIC,
                name="贷款余额",
                method="sum",
                where="",
                codes="",
            )
        ]
        if sample
        else [],
        history=histories,
    )
