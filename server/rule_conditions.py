"""Separate trigger applicability from testing the target, including across skipped rounds."""

from __future__ import annotations
import json
import re

APPLIES = "触发"
OUT = "条件未触发"
UNKNOWN = "触发值待核"
EXEMPT = "符合例外"
COMPOUND = {"required_when", "blank_when"}
NEEDS = {"required", "required_if", "required_when"}
BLANK = {"blank", "blank_when"}
CONDITIONAL = {"required_if", *COMPOUND}
BLANK_TEXT = r"(?:禁填|(?:必须|须|应(?:当)?|需|务必)(?:为空(?:值)?|留空|置空)|(?:不得|禁止|不允许)(?:填报|填写|取值|有值))"
BLANK_HINT = r"(?<![不非未无必])" + BLANK_TEXT + r"(?=\s*(?:[。！？；,，;]|$))"
CODE = re.compile(r"[a-zA-Z0-9一-鿿_.-]{1,32}")


def compile_terms(rule):
    """A conjunction of literal tests, optionally followed by one exception conjunction."""
    expr = rule["arg"]
    rid = rule["id"]
    if len(expr) > 256 or not expr or expr.count("!") > 1:
        raise ValueError(f"规则 {rid} 请设置触发条件，最多一组例外，参数限 256 字符")
    inc, mark, exclude = expr.partition("!")
    seen = set()

    def terms(text, limit):
        parts = text.split("&")
        if len(parts) > limit:
            raise ValueError(f"规则 {rid} 最多 4 个适用字段及 2 个例外字段")
        out = []
        for part in parts:
            field, _, raw = part.partition("=")
            if not re.fullmatch(r"[\w.\-]{1,64}", field):
                raise ValueError(f"规则 {rid} 条件需写为 字段=代码，字段名限文字、数字、点、下划线和短横线")
            if field == rule["field"] or field in seen:
                raise ValueError(f"规则 {rid} 不可用目标字段自身或重复使用同一条件字段")
            seen.add(field)
            codes = raw.split("|")
            if not 1 <= len(codes) <= 12 or any(not CODE.fullmatch(c) for c in codes):
                raise ValueError(
                    f"规则 {rid} 需要 1 至 12 个明确码值，使用竖线分隔。单码限 32 位字母、数字、汉字、点、下划线或短横线"
                )
            if len(set(codes)) != len(codes):
                raise ValueError(f"规则 {rid} 条件码值重复")
            out.append((field, tuple(codes)))
        return out

    return terms(inc, 4), terms(exclude, 2) if mark else []


def dependencies(rule):
    if rule["check"] == "required_if":
        return [rule["arg"].partition("=")[0]]
    include, exempt = compile_terms(rule)
    return [name for name, _ in include + exempt]


def _all(terms, record):
    unknown = False
    for field, values in terms:
        v = record[field]
        if not v or v.strip() != v or not v.isprintable():
            unknown = True
        elif v not in values:
            return OUT
    return UNKNOWN if unknown else APPLIES


def compound(rule):
    include, exempt = compile_terms(rule)
    groups = [(f, frozenset(codes)) for f, codes in include]
    excepted = [(f, frozenset(codes)) for f, codes in exempt]

    def decide(record):
        scope = _all(groups, record)
        if scope != APPLIES or not excepted:
            return scope
        excluded = _all(excepted, record)
        return EXEMPT if excluded == APPLIES else UNKNOWN if excluded == UNKNOWN else APPLIES

    return decide


def condition(rule):
    if rule["check"] in COMPOUND:
        return compound(rule)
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


def explain(rule, record):
    """Describe one permitted inspection using the exact scope and original, untrimmed values."""
    kind = rule.get("check")
    if kind not in BLANK | NEEDS:
        return None
    excluded = kind in BLANK
    value = record[rule["field"]]
    trigger = condition(rule)
    state = trigger(record) if trigger else APPLIES
    if value == "":
        display = "空串"
    elif not value.strip():
        display = f"纯空白，{len(value)} 个字符"
    elif value == "0":
        display = "字符 0"
    elif value.upper() == "NULL":
        display = "占位文本 NULL"
    elif not value.isprintable():
        display = "含不可见字符"
    else:
        display = f"有值，{len(value)} 个字符"
    terms = {}
    if trigger:
        if kind in COMPOUND:
            positive, negative = compile_terms(rule)
        else:
            label, _, code = rule["arg"].partition("=")
            positive, negative = [(label, (code,))], []
        for items, exception in ((positive, False), (negative, True)):
            for name, codes in items:
                label = {UNKNOWN: "码值待核", OUT: "不匹配", APPLIES: "匹配"}[_all([(name, codes)], record)]
                terms[name] = ("例外" if exception else "条件") + "码 " + " / ".join(codes) + " · " + label
    fails = (value != "" if excluded else not value.strip()) if state == APPLIES else None
    if state != APPLIES:
        label = state + " · 未检查"
    else:
        label = ("禁填" if excluded else "必填") + (" · 命中" if fails else " · 通过")
    return dict(scope=state, label=label, failed=fails, target=display, terms=terms)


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
                exempt=0,
                unknown=0,
                holds=0,
                examples=[],
                exclusions=[],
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
        elif result == EXEMPT:
            s["exempt"] += 1
            if len(s["exclusions"]) < 8:
                s["exclusions"].append(line)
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
        if any(r.get("check") == "blank_when" for r in plan["rules"]):
            return "历史异常的触发范围发生变化，尚未重验"
        return "历史异常的必填条件发生变化，尚未重验"
    if any(not s["triggered"] or s["unknown"] for s in summary.get("conditions", [])):
        return "条件规则没有触发样本或触发值待核"
    return ""


def samples(db, plan, headers, summary, key, status):
    kept = {s["id"] for s in summary["conditions"] if s.get(key)}
    checks = {r["id"]: condition(r) for r in plan["rules"] if r["id"] in kept}
    for line, raw in db.execute("SELECT line,raw FROM records ORDER BY line"):
        row = dict(zip(headers, json.loads(raw), strict=True))
        for rid, test in checks.items():
            if test(row) == status:
                yield (rid, line, status)
