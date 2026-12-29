"""可导入的勾稽包：带来源、版本日期，编译为现有跨表计划后执行。作者：张彦龙。"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from . import cross_plan
from .workbench import checked

FORMAT = "resoft-cross-pack"
FORMAT_VERSION = 1
KINDS = ("example", "cited")
DATA = Path(__file__).resolve().parent / "cross_packs"
BUILTINS = (
    "example-format",
    "example-wide",
    "east-example",
    "report1104-example",
    "g01-example",
    "ybt-example",
)


def _date(value, title):
    text = checked(value, 10)
    try:
        if dt.date.fromisoformat(text).isoformat() != text:
            raise ValueError
    except ValueError:
        raise ValueError(title + "须为 YYYY-MM-DD") from None
    return text


def _rule_ref(rule, pack):
    ref = checked(rule.get("ref", ""), 240)
    if not ref:
        raise ValueError("每条关系须注明出处或示例标记")
    if pack["kind"] == "example" and "示例" not in ref:
        raise ValueError(rule.get("id", "") + " 的示例关系须在依据中标明「示例」")
    if pack["kind"] == "cited" and pack["source"] not in ref and "出处" not in ref:
        raise ValueError(rule.get("id", "") + " 的引用关系须写明公开出处")
    return ref


def parse(doc):
    """校验勾稽包头和计划，不执行材料绑定。"""
    if isinstance(doc, str):
        try:
            doc = json.loads(doc)
        except json.JSONDecodeError as exc:
            raise ValueError("勾稽包须为 JSON") from exc
    if not isinstance(doc, dict):
        raise ValueError("勾稽包须为对象")
    if doc.get("format") != FORMAT or doc.get("formatVersion") != FORMAT_VERSION:
        raise ValueError("请使用 resoft-cross-pack 第 1 版勾稽包")
    kind = doc.get("kind")
    if kind not in KINDS:
        raise ValueError("勾稽包类型须为 example 或 cited")
    pack = dict(
        format=FORMAT,
        formatVersion=FORMAT_VERSION,
        id=checked(doc.get("id"), 40),
        title=checked(doc.get("title"), 90),
        regime=checked(doc.get("regime"), 32),
        kind=kind,
        source=checked(doc.get("source"), 240),
        sourceDate=_date(doc.get("sourceDate"), "来源日期"),
        packVersion=checked(doc.get("packVersion"), 24),
        disclaimer=checked(doc.get("disclaimer"), 400),
    )
    if not pack["id"] or not pack["title"] or not pack["source"] or not pack["packVersion"]:
        raise ValueError("勾稽包须填写编号、名称、来源和版本")
    if kind == "example" and "示例" not in pack["title"] + pack["disclaimer"] + pack["source"]:
        raise ValueError("示例勾稽包须在名称、来源或声明中标明「示例」")
    if kind == "cited" and ("示例" in pack["source"] or not pack["source"]):
        raise ValueError("引用勾稽包须填写公开发布文件的出处，不能只写示例")
    raw_plans = doc.get("plans")
    if raw_plans is None:
        raw_plans = [
            dict(
                name=doc.get("name") or pack["title"],
                date=doc.get("date"),
                scope=doc.get("scope", ""),
                extra=doc.get("extra", ""),
                sources=doc.get("sources"),
                metrics=doc.get("metrics"),
                rules=doc.get("rules"),
            )
        ]
    if not isinstance(raw_plans, list) or not raw_plans or not all(isinstance(x, dict) for x in raw_plans):
        raise ValueError("勾稽包须包含至少一份计划")
    plans = []
    for raw in raw_plans:
        rules = raw.get("rules")
        if not isinstance(rules, list):
            raise ValueError("勾稽包计划缺少关系")
        cleaned = []
        for rule in rules:
            if not isinstance(rule, dict):
                raise ValueError("勾稽关系须为对象")
            item = dict(rule)
            item["ref"] = _rule_ref(item, pack)
            cleaned.append(item)
        plans.append(dict(raw, rules=cleaned))
    pack["plans"] = plans
    return pack


def _theme(source):
    theme = source.get("theme") if isinstance(source, dict) else ""
    return checked(theme or "未分主题", 32) or "未分主题"


def _metric_key(value):
    return str(value or "").strip().upper()


def _source_key(value):
    return str(value or "").strip().upper()


def _known_metrics(plan):
    known = {}
    for metric in plan.get("metrics") or []:
        if isinstance(metric, dict) and metric.get("id"):
            known[_metric_key(metric.get("id"))] = True
    return known


def _assert_rules(plan):
    known = _known_metrics(plan)
    rules = plan.get("rules")
    if not isinstance(rules, list):
        raise ValueError("勾稽包计划缺少关系")
    for rule in rules:
        if not isinstance(rule, dict):
            raise ValueError("勾稽关系须为对象")
        cross_plan.parse(rule.get("left", ""), known)
        cross_plan.parse(rule.get("right", ""), known)


def _rule_names(rule, known):
    names = []
    for side in ("left", "right"):
        names.extend(name for _, name in cross_plan.parse(rule.get(side, ""), known))
    return names


def _rule_sources(plan, rule):
    known = _known_metrics(plan)
    by_id = {
        _metric_key(metric.get("id")): metric
        for metric in plan.get("metrics") or []
        if isinstance(metric, dict)
    }
    used = set()
    for name in _rule_names(rule, known):
        metric = by_id.get(name)
        if metric:
            used.add(_source_key(metric.get("source")))
    return used


def _slice(plan, keep):
    keep_keys = {_source_key(item) for item in keep}
    sources = [s for s in plan["sources"] if _source_key(s.get("id")) in keep_keys]
    metrics = [m for m in plan["metrics"] if _source_key(m.get("source")) in keep_keys]
    ids = {_metric_key(m.get("id")) for m in metrics}
    rules = []
    for rule in plan["rules"]:
        used = set(_rule_names(rule, _known_metrics(plan)))
        if used and used <= ids:
            rules.append(rule)
    return dict(plan, sources=sources, metrics=metrics, rules=rules)


def _rule_id(rule):
    return _metric_key(rule.get("id"))


def _cover_omitted(plan, plans, uncovered, eligible):
    placed = {_rule_id(rule) for item in plans for rule in item["rules"]}
    groups = {}
    for rule in plan["rules"]:
        if _rule_id(rule) in placed:
            continue
        sources = _rule_sources(plan, rule)
        if not sources <= eligible or not cross_plan.MIN_SOURCES <= len(sources) <= cross_plan.MAX_SOURCES:
            uncovered.append(
                dict(
                    id=rule.get("id", ""),
                    name=rule.get("message", ""),
                    reason="关系涉及未覆盖表或超过单计划来源表上限，未能执行",
                )
            )
            continue
        groups.setdefault(frozenset(sources), []).append(rule)
    for key, rules in groups.items():
        sliced = _slice(plan, key)
        sliced["rules"] = rules
        if (
            len(sliced["sources"]) < cross_plan.MIN_SOURCES
            or not sliced["rules"]
            or len(sliced["metrics"]) > cross_plan.MAX_METRICS
            or len(sliced["rules"]) > cross_plan.MAX_RULES
        ):
            for rule in rules:
                uncovered.append(
                    dict(
                        id=rule.get("id", ""),
                        name=rule.get("message", ""),
                        reason="跨主题关系无法单独成计划",
                    )
                )
            continue
        sliced["name"] = (plan.get("name") or "勾稽")[:70] + " · 跨主题"
        plans.append(cross_plan.normalize(sliced))
    return plans, uncovered


def _fit(plan, uncovered):
    sources = plan.get("sources") or []
    if not isinstance(sources, list):
        raise ValueError("勾稽包来源表无效")
    _assert_rules(plan)
    if len(sources) <= cross_plan.MAX_SOURCES:
        return [cross_plan.normalize(plan)], uncovered
    groups = {}
    for source in sources:
        groups.setdefault(_theme(source), []).append(source)
    plans = []
    if len(groups) == 1 and len(sources) > cross_plan.MAX_SOURCES:
        keep = {s["id"] for s in sources[: cross_plan.MAX_SOURCES]}
        for source in sources[cross_plan.MAX_SOURCES :]:
            uncovered.append(dict(id=source.get("id", ""), name=source.get("name", ""), reason="超过单计划来源表上限"))
        sliced = _slice(plan, keep)
        if sliced["rules"]:
            plans.append(cross_plan.normalize(sliced))
        return _cover_omitted(plan, plans, uncovered, {_source_key(item) for item in keep})
    eligible = set()
    for theme, items in groups.items():
        keep_list = items[: cross_plan.MAX_SOURCES]
        for source in items[cross_plan.MAX_SOURCES :]:
            uncovered.append(
                dict(id=source.get("id", ""), name=source.get("name", ""), reason=theme + " 超过单计划来源表上限")
            )
        keep = {s["id"] for s in keep_list}
        eligible.update(_source_key(item) for item in keep)
        sliced = _slice(plan, keep)
        if len(sliced["sources"]) < cross_plan.MIN_SOURCES or not sliced["rules"]:
            for source in sliced["sources"]:
                uncovered.append(dict(id=source.get("id", ""), name=source.get("name", ""), reason=theme + " 不足两张表或没有可执行关系"))
            continue
        sliced["name"] = (plan.get("name") or "勾稽")[:70] + " · " + theme
        plans.append(cross_plan.normalize(sliced))
    return _cover_omitted(plan, plans, uncovered, eligible)


def compile_pack(doc):
    """把勾稽包编成可执行计划。超限时按主题分包，并列出未覆盖表。"""
    pack = parse(doc)
    plans = []
    uncovered = []
    for raw in pack["plans"]:
        ready, uncovered = _fit(raw, uncovered)
        plans.extend(ready)
    if not plans:
        raise ValueError("勾稽包没有可执行计划")
    return dict(
        pack={k: pack[k] for k in pack if k != "plans"},
        plans=plans,
        uncovered=uncovered,
        limits=dict(sources=cross_plan.MAX_SOURCES, metrics=cross_plan.MAX_METRICS, rules=cross_plan.MAX_RULES),
    )


def catalog():
    items = []
    for key in BUILTINS:
        pack = parse(json.loads((DATA / f"{key}.json").read_text(encoding="utf-8")))
        items.append(
            dict(
                id=pack["id"],
                title=pack["title"],
                regime=pack["regime"],
                kind=pack["kind"],
                source=pack["source"],
                sourceDate=pack["sourceDate"],
                packVersion=pack["packVersion"],
                disclaimer=pack["disclaimer"],
            )
        )
    return dict(items=items, format=FORMAT, formatVersion=FORMAT_VERSION)


def load(pack_id):
    key = checked(pack_id, 40)
    if key not in BUILTINS:
        raise ValueError("请选择内置勾稽包")
    return compile_pack(json.loads((DATA / f"{key}.json").read_text(encoding="utf-8")))


def import_text(raw):
    text = checked(raw, 512 * 1024)
    return compile_pack(text)


def prepare_all(service, project, compiled, bindings):
    """按编译后的计划逐份预检。缺表或未覆盖表会阻止把分包结果当成全量结论。"""
    if not isinstance(bindings, dict):
        raise ValueError("请按来源表代号绑定项目文件")
    prepared = []
    for plan in compiled["plans"]:
        needed = {source["id"] for source in plan["sources"]}
        missing = sorted(needed - set(bindings))
        if missing:
            raise ValueError("请绑定来源表 " + "、".join(missing))
        prepared.append(
            cross_plan.prepare(service, project, dict(plan=plan, bindings={k: bindings[k] for k in needed}))
        )
    return dict(compiled, prepared=prepared, complete=not compiled["uncovered"])
