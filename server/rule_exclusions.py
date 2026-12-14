"""Detect contradictory mandatory content for the same field under overlapping literal conditions."""

from __future__ import annotations

from collections import defaultdict
from itertools import product
from . import rule_conditions as conditions, rule_order

FORMAT_REQUIRING_VALUE = {
    "money",
    "nonnegative",
    "decimal",
    "date",
    "date8",
    "not_after",
    "range",
    "sum",
    "enum",
    "is",
    *rule_order.OPERATIONS,
}


class Conflict(ValueError):
    """Reviewed rule identifiers and code constraints only. No project data records."""

    def __init__(self, target, first, second, cause, scope):
        self.info = dict(target=target, rules=[first, second], cause=cause, scope=scope)
        super().__init__(
            f"{target} 禁填与{cause}冲突 · {first} 和 {second} · 条件交集 {scope[:300]}。请核实原条款、码表、例外和空值策略"
        )


def gates(r):
    if r["check"] in conditions.COMPOUND:
        return conditions.compile_terms(r)
    if r["check"] == "required_if":
        key, _, value = r["arg"].partition("=")
        return [(key, (value,))], []
    return [], []


def overlap(left, right, domains):
    """Conjunction intersection minus up to two exempt conjunctions. At most four alternatives."""
    must = {}
    alternatives = []
    for rule in (left, right):
        include, exclude = gates(rule)
        for field, codes in include:
            options = set(codes)
            must[field] = options & must.get(field, options)
        if exclude:
            # To escape this exception at least one term must be false.
            alternatives.append(exclude)
    for escape in product(*alternatives):
        excluded = defaultdict(set)
        for field, codes in escape:
            excluded[field].update(codes)
        witness = {}
        for field in sorted(set(must) | set(excluded)):
            if field in domains or field in must:
                options = set(must[field] if field in must else domains[field])
                if field in domains:
                    options &= domains[field]
                choices = options - excluded[field]
                if not choices:
                    break
                witness[field] = min(choices)
            else:
                # Don't invent an interface value when a trigger's code list hasn't been supplied.
                witness[field] = "非{" + "、".join(sorted(excluded[field])) + "}"
        else:
            return witness
    return None


def check(rules):
    if not any(v["check"] in conditions.BLANK for v in rules):
        return
    must = defaultdict(list)
    domains = {}
    for r in rules:
        field = r["field"]
        kind = r["check"]
        if kind in ("enum", "is"):
            values = set(r["arg"].split("|")) if kind == "enum" else {r["arg"]}
            domains[field] = domains.get(field, values) & values
        if r.get("skipBlank"):
            continue
        if kind in conditions.NEEDS or kind in FORMAT_REQUIRING_VALUE:
            must[field].append(r)
    for r in rules:
        if r["check"] not in conditions.BLANK:
            continue
        target = r["field"]
        for other in must[target]:
            witness = overlap(r, other, domains)
            if witness is None:
                continue
            scope = "、".join(f"{k}={v}" for k, v in witness.items()) or "同一适用范围"
            cause = "必填" if other["check"] in conditions.NEEDS else "检查有值且不跳空"
            raise Conflict(target, r["id"], other["id"], cause, scope)
