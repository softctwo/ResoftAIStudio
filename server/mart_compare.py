"""Reconcile at the declared business grain, retaining one-sided and ambiguous keys."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, localcontext

from . import mart_checks as qc, mart_breakdown
from . import dbx_connector as cx

COMPARISONS = {
    "etl": "上游",
    "detail": "集市",
    "metric": "复算",
    "pastReport": "历史",
    "pastWire": "历史",
}


def _indexed(rows):
    result = defaultdict(list)
    for row in rows:
        result[qc.identity(row)].append(row)
    return result


def _references(rows):
    return " + ".join(row["ref"] for row in rows[:5]) + (" 等" if len(rows) > 5 else "")


def _source_sum(rows, fields):
    if len({r["source"] for r in rows}) != len(rows) or any(
        r["value"] is None for r in rows
    ):
        return None
    if any(len({r[f] for r in rows}) != 1 for f in fields if f != "value"):
        return None
    return rows[0] | dict(value=sum(r["value"] for r in rows), ref=_references(rows))


def _value(row):
    if not row:
        return "缺行"
    return qc.text(row["value"]) if row["value"] is not None else "无效金额"


def compare(audit, stage, expected, actual, fields):
    left, right = _indexed(expected), _indexed(actual)
    checked = skipped = 0
    keys = sorted(set(left) | set(right), key=qc.key_label)
    history = stage in ("pastReport", "pastWire")
    sums = stage == "etl" and audit.cfg["options"]["combine"] == "sum"
    if not keys:
        audit.issue(stage, "EMPTY", (), "核对范围", "两侧均无记录，不构成一致证据")
        skipped += 1
    for key in keys:
        a, b = left.get(key, []), right.get(key, [])
        refs = " → ".join(filter(None, (_references(a), _references(b))))
        if not qc.key_ok(key):
            audit.issue(
                stage,
                "KEY.INVALID",
                key,
                "业务键",
                "空键或键含首尾空白，无法对齐",
                len(a),
                len(b),
                ref=refs,
            )
            skipped += 1
            continue
        if len(a) > 1 and sums:
            total = _source_sum(a, fields)
            if total:
                a = [total]
        if len(a) > 1 or len(b) > 1:
            why = (
                "多源汇总存在单源重复、属性冲突或无效金额"
                if sums and len(a) > 1
                else "重复业务键，不能任取一笔或相互抵消"
            )
            audit.issue(
                stage,
                "KEY.AMBIGUOUS",
                key,
                "业务键",
                why,
                f"{len(a)} 笔",
                f"{len(b)} 笔",
                ref=refs,
            )
            skipped += 1
            continue
        checked += 1
        if not a or not b:
            missing = (
                ("仅历史存在" if a else "仅本次存在")
                if history
                else (f"仅{COMPARISONS[stage]}存在" if a else "仅下游存在")
            )
            audit.issue(
                stage,
                "LEFT_ONLY" if a else "RIGHT_ONLY",
                key,
                "记录",
                missing,
                _value(a[0] if a else None),
                _value(b[0] if b else None),
                ref=refs,
            )
            continue
        for field in fields:
            x, y = a[0][field], b[0][field]
            label = audit.labels[field]
            if field == "value":
                if x is None or y is None:
                    audit.issue(
                        stage,
                        "VALUE.INVALID",
                        key,
                        label,
                        "金额无效，无法核对",
                        _value(a[0]),
                        _value(b[0]),
                        ref=refs,
                    )
                    skipped += 1
                    continue
                label = "指标值" if stage in ("metric", "pastReport") else "余额（元）"
            checked += 1
            if x != y:
                audit.issue(
                    stage,
                    "DIFF." + field,
                    key,
                    label,
                    "数值不一致" if field == "value" else "字段值不一致",
                    x,
                    y,
                    delta=y - x if field == "value" else "",
                    ref=refs,
                )
    audit.record(stage, len(keys), checked, skipped)


def _control(rows):
    result = {}
    for key, bucket in _indexed(rows).items():
        if len(bucket) == 1 and qc.key_ok(key):
            result[key] = bucket[0]
        else:
            result[key] = dict(value=None, ref=_references(bucket))
    return result


def _metrics(audit, layers, fields):
    metrics = audit.cfg["metrics"]
    specs = {r["code"]: r for r in metrics}
    amounts = defaultdict(list)
    duplicates = set()
    for key, rows in _indexed(layers["mart"]).items():
        for row in rows:
            pair = (row["org"], row["currency"])
            if len(rows) > 1 or not qc.key_ok(key):
                duplicates.add(pair)
            amounts[pair].append(row)
    actual = _control(layers["report"])
    history = _control(layers["pastReport"])
    expected = []
    if len(amounts) * len(metrics) > 20_000:
        raise ValueError("复算超过 2 万个机构、币种、指标组合，请缩小范围")
    details = mart_breakdown.DetailLayers(audit.cfg, layers, fields, _source_sum)
    missing_currency = {
        r["org"]
        for r in layers["mart"]
        if not (r["currency"] or "").strip() or r["currency"].strip() != r["currency"]
    }
    for key in actual:
        if key[1] not in specs:
            audit.issue(
                "metric",
                "UNDEFINED",
                key,
                "指标",
                "指标未配置复算公式",
                level="提示",
                ref=actual[key]["ref"],
            )
    for (org, ccy), rows in sorted(
        amounts.items(), key=lambda pair: qc.key_label(pair[0])
    ):
        for m in metrics:
            field = m["where"]
            codes = set(m["codes"].split("|"))
            selected = [r for r in rows if not field or r[field] in codes]
            code = m["code"]
            key = (org, code, ccy)
            incomplete = (
                (org, ccy) in duplicates
                or org in missing_currency
                or field
                and any(
                    not (r[field] or "").strip() or r[field].strip() != r[field]
                    for r in rows
                )
                or m["method"] == "sum"
                and any(r["value"] is None for r in selected)
            )
            number = (
                None
                if incomplete
                else (
                    Decimal(len(selected))
                    if m["method"] == "count"
                    else sum((r["value"] for r in selected), Decimal(0))
                )
            )
            expected.append(
                dict(
                    org=org,
                    key=code,
                    currency=ccy,
                    value=number,
                    ref=f"集市 · {len(selected)} 笔",
                )
            )
            current = actual.get(key)
            past = history.get(key)
            now = current["value"] if current else None
            audit.metrics.append(
                dict(
                    org=org or "",
                    currency=ccy or "",
                    code=code,
                    name=m["name"],
                    method=m["method"],
                    where=m["where"],
                    codes=m["codes"],
                    comparisons=details.explain(
                        (org, ccy), m, number, now, past["value"] if past else None
                    ),
                    rows=len(selected),
                    expected=qc.text(number) if number is not None else "不可复算",
                    actual=_value(current),
                    history=_value(past) if audit.cfg["mode"] == "history" else "",
                    delta=qc.text(now - number)
                    if now is not None and number is not None
                    else "",
                    historyDelta=qc.text(now - past["value"])
                    if past and past["value"] is not None and now is not None
                    else "",
                    basis="键、条件或金额待核" if incomplete else "",
                )
            )
    compare(
        audit,
        "metric",
        expected,
        [r for r in layers["report"] if r["key"] in specs],
        ["value"],
    )


def _controls(audit, layers):
    """Keep per-layer totals separate. An invalid amount never silently becomes zero."""
    for info in audit.inputs:
        if info["layer"] in ("report", "pastReport"):
            continue
        parts = defaultdict(list)
        for row in layers[info["layer"]]:
            if row["source"] == info["id"]:
                parts[row["org"], row["currency"]].append(row["value"])
        info["totals"] = [
            dict(
                org=org or "",
                currency=ccy or "",
                rows=len(values),
                amount=qc.text(sum(values, Decimal(0)))
                if None not in values
                else "待核",
            )
            for (org, ccy), values in sorted(
                parts.items(), key=lambda r: qc.key_label(r[0])
            )
        ]


def run(service, profile, cfg, progress=lambda *_: None):
    with localcontext() as ctx:
        ctx.prec = 55
        audit = qc.Audit(cfg)
        layers = qc.load(audit, service, profile, progress)
        progress("按业务键核对 ETL、指标、报文和历史")
        _controls(audit, layers)
        enabled = {v["layer"] for v in cfg["bindings"]}
        mart = next(v for v in cfg["bindings"] if v["layer"] == "mart")
        fields = [
            "value",
            *sorted(set(mart["fields"]) - {"key", "currency", "second", "value"}),
        ]
        if "source" in enabled:
            compare(audit, "etl", layers["source"], layers["mart"], fields)
        if "report" in enabled:
            _metrics(audit, layers, fields)
        if "wire" in enabled:
            compare(audit, "detail", layers["mart"], layers["wire"], fields)
        for layer in cfg["history"]:
            stage = qc.PAST[layer]
            compare(
                audit,
                stage,
                layers[stage],
                layers[layer],
                ["value"] if layer == "report" else fields,
            )
        qc.trace(audit, layers)
        qc.verify(audit, profile, progress)
        if cx.digest(cx.resolve(profile["project"], profile["id"])) != cfg["stamp"]:
            raise ValueError("授权已变化，请重新核验连接")
        return audit.finish()
