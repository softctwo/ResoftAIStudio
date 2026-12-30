"""Typed, file-independent multi-regime tie-out plans. No SQL, Python or Excel evaluation."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
import hashlib
import json
import re

from . import book_reviews, materials
from .reconciliation import UNITS, numeric, text, required
from .workbench import checked

ALIAS = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,23}")
OPERATORS = ("=", "<=", ">=")
MEASURES = ("求和", "单值", "计数")
UNITS_ALL = {**UNITS, "笔": Decimal(1)}
# 一份计划默认可登记不少于 20 张来源表；指标和关系随表数放宽。
MAX_SOURCES = 24
MAX_METRICS = 96
MAX_RULES = 96
MIN_SOURCES = 2


def _code(value):
    key = checked(value, 24).upper()
    if not ALIAS.fullmatch(key):
        raise ValueError("代号须以英文字母开头，限 24 位字母、数字与下划线")
    return key


def _list(raw, low, high, title):
    if not isinstance(raw, list) or not low <= len(raw) <= high or not all(isinstance(x, dict) for x in raw):
        raise ValueError(f"请配置 {low} 到 {high} 条{title}")
    return raw


def _field(record, key):
    return required(record.get(key, ""), 128, "请补齐日期、分组维度与指标的来源列")


def parse(expr, metrics):
    raw = checked(expr, 240).upper()
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*(?:\s*[+-]\s*[A-Z][A-Z0-9_]*){0,7}", raw):
        raise ValueError("表达式仅支持 1 到 8 个指标代号，用 + 或 - 连接")
    parts = re.findall(r"([+-])\s*([A-Z][A-Z0-9_]*)", "+" + raw)
    for _, name in parts:
        if name not in metrics:
            raise ValueError("表达式引用了未定义的指标 " + name)
    return [[1 if sign == "+" else -1, name] for sign, name in parts]


def normalize(plan):
    if not isinstance(plan, dict):
        raise ValueError("请配置勾稽口径")
    name = required(plan.get("name"), 90, "请填写计划名称")
    scope = checked(plan.get("scope", ""), 600)
    date = checked(plan.get("date", ""), 10)
    try:
        if dt.date.fromisoformat(date).isoformat() != date:
            raise ValueError
    except ValueError:
        raise ValueError("请指定有效的报告日 YYYY-MM-DD") from None
    extra = checked(plan.get("extra", ""), 32)
    if extra in ("机构", "币种", "报告日"):
        raise ValueError("扩展维度不能与固定维度同名")
    keys = ["机构", "币种"] + ([extra] if extra else [])
    sources = {}
    for raw in _list(plan.get("sources"), MIN_SOURCES, MAX_SOURCES, "来源表"):
        key = _code(raw.get("id"))
        if key in sources:
            raise ValueError("来源表代号重复 " + key)
        cols = {k: _field(raw, k) for k in ("org", "currency", "date")}
        if extra:
            cols["extra"] = _field(raw, "extra")
        if len(set(cols.values())) != len(cols):
            raise ValueError(key + " 的日期、机构、币种和扩展维度不可重复选列")
        sources[key] = dict(id=key, name=required(raw.get("name"), 64, "请填写制度与报表名称"), **cols)
    metrics = {}
    for raw in _list(plan.get("metrics"), 2, MAX_METRICS, "指标"):
        key = _code(raw.get("id"))
        source = _code(raw.get("source"))
        if key in metrics or source not in sources:
            raise ValueError(key + " 指标代号重复或来源表未定义")
        op = raw.get("op")
        unit = raw.get("unit")
        if (
            op not in MEASURES
            or not isinstance(unit, str)
            or unit not in UNITS_ALL
            or (op == "计数" and unit != "笔")
        ):
            raise ValueError(key + " 的汇总方式或单位无效。计数应使用笔")
        field = "" if op == "计数" else _field(raw, "field")
        column = checked(raw.get("where", ""), 128)
        criteria = checked(raw.get("values", ""), 500)
        accepted = [v.strip() for v in criteria.split("|")] if criteria else []
        if (
            bool(column) != bool(accepted)
            or len(accepted) > 30
            or any(not v for v in accepted)
            or len(set(accepted)) != len(accepted)
        ):
            raise ValueError(key + " 的筛选列和取值须成对填写，最多 30 个不重复的值，以 | 分隔")
        if field and field in {sources[source].get(k) for k in ("org", "currency", "date", "extra")}:
            raise ValueError(key + " 的度量列不能与分组或日期列相同")
        metrics[key] = dict(
            id=key,
            name=required(raw.get("name"), 90, "请填写指标名称"),
            source=source,
            op=op,
            unit=unit,
            field=field,
            where=column,
            values="|".join(accepted),
        )
    if set(sources) != {m["source"] for m in metrics.values()}:
        raise ValueError("每张来源表都需要定义使用中的指标")
    rules = {}
    used = set()
    for raw in _list(plan.get("rules"), 1, MAX_RULES, "关系"):
        key = _code(raw.get("id"))
        op = raw.get("operator")
        level = raw.get("level")
        if key in rules or op not in OPERATORS or level not in ("阻断", "提示"):
            raise ValueError(key + " 关系编号、比较符或级别无效")
        ref = required(raw.get("ref"), 240, "须逐条填写已确认的依据或待核实的项目约定")
        title = required(raw.get("message"), 160, "请填写检查目标")
        left = parse(raw.get("left"), metrics)
        right = parse(raw.get("right"), metrics)
        names = [n for _, n in left + right]
        if len(names) != len(set(names)):
            raise ValueError(key + " 的指标重复引用，请先化简，避免同项抵销或重复计入")
        if len({metrics[n]["source"] for n in names}) < 2:
            raise ValueError(key + " 至少应引用两张不同来源表")
        kinds = {metrics[n]["unit"] == "笔" for n in names}
        if len(kinds) > 1:
            raise ValueError(key + " 不允许混算笔数与金额")
        tol = numeric(checked(raw.get("tolerance", "0"), 34))
        if tol is None or tol < 0 or (True in kinds and tol != tol.to_integral_value()):
            raise ValueError(key + " 容差应为非负数，按元或整数笔填写")
        used.update(names)
        lhs = raw["left"].strip().upper()
        rhs = raw["right"].strip().upper()
        rules[key] = dict(
            id=key,
            message=title,
            level=level,
            ref=ref,
            left=lhs,
            right=rhs,
            operator=op,
            tolerance=text(tol),
            unit="笔" if True in kinds else "元",
            terms=[left, right],
            field=lhs + " " + op + " " + rhs,
            check="跨表勾稽",
            arg="容差 " + text(tol),
        )
    unused = set(metrics) - used
    if unused:
        raise ValueError("存在未使用的指标 " + "、".join(sorted(unused)))
    return dict(
        kind="cross",
        name=name,
        scope=scope,
        date=date,
        extra=extra,
        keys=keys,
        sources=list(sources.values()),
        metrics=list(metrics.values()),
        rules=list(rules.values()),
    )


def prepare(service, project, body):
    from . import quality

    plan = normalize(body.get("plan"))
    raw = body.get("bindings")
    if not isinstance(raw, dict) or set(raw) != {s["id"] for s in plan["sources"]}:
        raise ValueError("请逐一绑定项目文件和工作表")
    inputs = {}
    seen = set()
    example = False
    for source in plan["sources"]:
        key = source["id"]
        entry = quality._material(service, project, dict(source=raw[key]))
        identity = (entry["sha"], entry["source"]["sheet"])
        if identity in seen:
            raise ValueError("不同制度来源不可使用完全相同的文件和工作表")
        seen.add(identity)
        example = example or entry["demo"]
        columns = [source[k] for k in ("org", "currency", "date", "extra") if k in source]
        for metric in plan["metrics"]:
            if metric["source"] == key:
                columns.extend([metric["field"], metric["where"]])
        missing = sorted(set(columns) - set(entry["headers"]) - {""})
        if missing:
            raise ValueError(f"{key} 缺少字段 " + "、".join(missing))
        inputs[key] = entry
    if example and not all(x["demo"] for x in inputs.values()):
        raise ValueError("识别到合成演练材料，请与真实项目文件分开运行")
    return dict(
        name=f"{len(inputs)} 张来源表",
        sha=hashlib.sha256(json.dumps([v["sha"] for v in inputs.values()]).encode()).hexdigest(),
        plan=plan,
        demo=example,
        inputs=inputs,
    )


def review(db, project, body, cfg):
    from . import quality, quality_cases

    parent = checked(body.get("parent", ""), 40)
    for item in cfg["inputs"].values():
        materials.require_current(db, project, item["source"], cfg["plan"]["date"])
        book_reviews.require_material(db, project, item["source"]["id"])
        if materials.get(db, project, item["source"]["id"])["sha"] != item["sha"]:
            raise ValueError("关联材料发生变化")
    if parent:
        row = quality._get(db, project, parent)
        old = json.loads(row["config"])
        if row["state"] != "ready" or quality_cases.newest(db, row) != parent:
            raise ValueError("请在此系列最新一次完成的检查上发起复测")
        if old["demo"] != cfg["demo"] or old["plan"] != cfg["plan"]:
            raise ValueError("复测必须保留报告日、指标、口径、规则及演练属性")
        if any(set(v["headers"]) != set(old["inputs"][k]["headers"]) for k, v in cfg["inputs"].items()):
            raise ValueError("复测须保留每张来源表的字段，列顺序可变")
    from . import cross_edition

    cross_edition.bind(db, project, body, cfg)
    return hashlib.sha256(
        json.dumps([project, parent, cfg], sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
