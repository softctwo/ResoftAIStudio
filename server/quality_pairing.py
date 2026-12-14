"""Match rule definitions by the pinned wire field contract, without normalizing the evidence."""

from __future__ import annotations

from . import rule_conditions as conditions, rule_order


class Names:
    def __init__(self, batch, side="left"):
        other = "right" if side == "left" else "left"
        self.map = {
            c[side]: c[other]
            for c in batch["wire"]["columns"]
            if c[side] and c[other] and c["kind"] != "omit"
        }
        self.amount = batch["value"][side] if batch["units"]["left"] != batch["units"]["right"] else ""
        self.keys = [p[side] for p in batch["keys"]]
        self.inputs = []

    def name(self, field):
        if field not in self.map:
            raise ValueError("引用列缺少已确认的报文字段对应")
        if field == self.amount:
            raise ValueError("主金额原单位不同，需单独核实规则")
        self.inputs.append(field)
        return self.map[field]

    def rule(self, r):
        self.inputs = []
        field = self.name(r["field"])
        op, arg = r["check"], r["arg"]
        if op in ("equal", "not_after") or op in rule_order.OPERATIONS:
            arg = self.name(arg)
        elif op in ("sum", "unique_with"):
            arg = "|".join(self.name(c) for c in arg.split("|"))
        elif op == "required_if":
            control, _, expected = arg.partition("=")
            arg = self.name(control) + "=" + expected
        elif op in conditions.COMPOUND:

            def terms(items):
                return "&".join(self.name(k) + "=" + "|".join(v) for k, v in items)

            positive, negative = conditions.compile_terms(r)
            arg = terms(positive) + ("!" + terms(negative) if negative else "")
        return r | dict(field=field, arg=arg)

    def population(self, r):
        if not r:
            return None
        out = r | dict(
            field=self.name(r["field"]) if r["field"] else "",
            groups=[g | dict(field=self.name(g["field"])) for g in r["groups"]],
        )
        if spec := r.get("roster"):
            out["roster"] = spec | dict(fields=[self.name(k) for k in spec["fields"]])
        return out


def match(batch, left, right):
    a, b = left["plan"], right["plan"]
    if left.get("book") != right.get("book"):
        raise ValueError("发文规则版本、来源或适用日不同")
    if a["kind"] != b["kind"] or a["scope"] != b["scope"]:
        raise ValueError("计划类型或口径说明不同")
    if left["demo"] != right["demo"]:
        raise ValueError("不能混用演练和项目材料")
    names = Names(batch)
    reverse = Names(batch, "right")
    if names.population(a.get("population")) != b.get("population"):
        raise ValueError("两侧送测范围设置不同")
    rules = []
    excluded = []
    targets = {r["id"]: r for r in b["rules"]}
    for r in a["rules"]:
        key = r["id"]
        peer = targets.pop(key, None)
        why = ""
        if not peer:
            why = "基准没有同编号规则"
        else:
            try:
                if names.rule(r) != peer or reverse.rule(peer) != r:
                    why = "字段、条件、参数、级别、空值策略或规则说明不同"
            except ValueError as exc:
                why = str(exc)
        if why:
            excluded.append(dict(id=key, why=why))
            continue
        inputs = [dict(left=k, right=names.map[k]) for k in dict.fromkeys(names.inputs)]
        rules.append(dict(id=key, inputs=inputs, left=r, right=peer))
    excluded.extend(dict(id=k, why="本次没有同编号规则") for k in targets)
    return rules, excluded
