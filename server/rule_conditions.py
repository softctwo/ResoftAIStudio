"""Separate trigger applicability from testing the target, including across skipped rounds."""

from __future__ import annotations
import json

APPLIES = "触发"
OUT = "条件未触发"
UNKNOWN = "触发值待核"
CONDITIONAL = {"required_if"}


def condition(rule):
    if rule["check"] != "required_if":
        return None
    field, _, expected = rule["arg"].partition("=")
    if not expected or expected.strip() != expected or not expected.isprintable():
        raise ValueError(f"规则 {rule['id']} 的条件值应为不带首尾空白的可见文字")
    if field == rule["field"]:
        raise ValueError(f"规则 {rule['id']} 不能用待检查字段自身决定是否必填")

    def state(record):
        value = record[field]
        if value == expected:
            return APPLIES
        if not value or value.strip() != value or not value.isprintable():
            return UNKNOWN
        return OUT

    return state


def legacy(plan, summary):
    return any(r.get("check") in CONDITIONAL for r in plan["rules"]) and not summary.get("conditions")


def by_row(rules, headers):
    """A function for indexed SQLite key joins. Only parse JSON for a conditional rule."""
    states = {r["id"]: condition(r) for r in rules if r["check"] in CONDITIONAL}

    def evaluate(rid, raw):
        state = states.get(rid)
        if state and raw:
            result = state(dict(zip(headers, json.loads(raw), strict=True)))
            if result != APPLIES:
                return result
        return ""

    return evaluate


class Coverage:
    def __init__(self, rules, headers):
        self.rules = [r for r in rules if r["check"] in CONDITIONAL]
        self.headers = headers
        self.stats = {
            r["id"]: dict(
                id=r["id"],
                field=r["field"],
                condition=r["arg"],
                triggered=0,
                inactive=0,
                unknown=0,
                holds=0,
                examples=[],
                pending=[],
            )
            for r in self.rules
        }
        self.evaluate = by_row(self.rules, headers)

    def skip(self, rid, trigger, row, line):
        result = trigger(row)
        s = self.stats[rid]
        if result == APPLIES:
            s["triggered"] += 1
            return False
        if result == UNKNOWN:
            s["unknown"] += 1
            if len(s["examples"]) < 8:
                s["examples"].append(line)
        else:
            s["inactive"] += 1
        return True

    def hold(self, db, coverage, has_prior):
        if not self.rules:
            return
        # 'seen' contains only unambiguous identities. Never infer an identity from row order.
        db.execute(
            "CREATE TABLE condition_holds(rule TEXT,line INTEGER,reason TEXT,PRIMARY KEY(rule,line)) WITHOUT ROWID"
        )
        coverage["keyChain"] = coverage["chain"]
        if has_prior:
            db.create_function("inactive", 2, self.evaluate)
            for rid, s in self.stats.items():
                db.execute(
                    """INSERT INTO condition_holds
                  SELECT rule,line,reason FROM (
                    SELECT s.rule,r.line,inactive(s.rule,r.raw) reason FROM seen s
                    JOIN records r ON r.k=s.k AND r.k IS NOT NULL WHERE s.rule=?
                  ) WHERE reason!=''""",
                    (rid,),
                )
                s["holds"] = db.execute("SELECT changes()").fetchone()[0]
                s["pending"] = [
                    dict(line=line, reason=reason)
                    for line, reason in db.execute(
                        "SELECT line,reason FROM condition_holds WHERE rule=? ORDER BY line LIMIT 8", (rid,)
                    )
                ]
        coverage["conditional"] = sum(s["holds"] for s in self.stats.values())
        if coverage["conditional"] or any(s["unknown"] or not s["triggered"] for s in self.stats.values()):
            coverage["covered"] = coverage["chain"] = False


def barrier(plan, summary):
    if legacy(plan, summary):
        return "旧版条件规则没有触发明细，须按原口径复测"
    if summary.get("coverage", {}).get("conditional"):
        return "历史异常的必填条件发生变化，尚未重验"
    if any(not s["triggered"] or s["unknown"] for s in summary.get("conditions", [])):
        return "条件规则没有触发样本或触发值待核"
    return ""


def unknowns(db, plan, headers, summary):
    kept = {s["id"] for s in summary["conditions"] if s["unknown"]}
    checks = {r["id"]: condition(r) for r in plan["rules"] if r["id"] in kept}
    for line, raw in db.execute("SELECT line,raw FROM records ORDER BY line"):
        row = dict(zip(headers, json.loads(raw), strict=True))
        for rid, test in checks.items():
            if test(row) == UNKNOWN:
                yield (rid, line, UNKNOWN)
