"""Attach verified rule hits to a wire investigation, including failures on reconciled keys."""

from __future__ import annotations
from collections import Counter
from contextlib import contextmanager, ExitStack
import json
from types import SimpleNamespace

from . import batch_queries, quality_evidence, quality_twins, rule_conditions as conditions, standard_spec

SIDES = ("left", "right")
LABEL = {"left": "本次", "right": "基准"}
CLEAN = "已检未命中"
FAILED = "命中"
EXCLUDED = "范围外"
MAX_FINDINGS = 1200


def valid(item):
    return (
        item["lc"] == item["rc"] == 1
        and all(v.strip() for v in item["key"])
        and not {item["reason"], *item["tags"]} & {"币种不符", "分组缺失", "主键缺失", "主键重复"}
    )


@contextmanager
def readers(service, pair, verify):
    with ExitStack() as stack:
        evidence = {}
        for side in SIDES:
            row = getattr(pair, side)
            path = (
                quality_evidence.path_for(service, row)
                if verify
                else service.root / pair.project / "quality" / (row["id"] + ".sqlite3")
            )
            evidence[side] = stack.enter_context(batch_queries.reader(path))
        yield evidence


def positions(pair, evidence, item):
    sides = {}
    for side in SIDES:
        reader = evidence[side]
        line = item["ll" if side == "left" else "rl"]
        data = reader.execute("SELECT raw FROM records WHERE line=?", (line,)).fetchone()
        values = None
        hits = {}
        if data:
            values = dict(zip(pair.configs[side]["headers"], json.loads(data["raw"]), strict=True))
            hits = {
                d["rule"]: d["rowid"]
                for d in reader.execute("SELECT rowid,rule FROM hits WHERE line=?", (line,))
            }
        sides[side] = SimpleNamespace(values=values, hits=hits)
    return sides


def state(side, rule):
    if side.values is None:
        return EXCLUDED
    if rule["id"] in side.hits:
        return FAILED
    if rule["skipBlank"] and not side.values[rule["field"]].strip():
        return "跳过空值"
    if trigger := conditions.condition(rule):
        result = trigger(side.values)
        if result != conditions.APPLIES:
            return result
    return CLEAN


def finding(rule, sides):
    key = rule["id"]
    result = {}
    raw = {}
    for side in SIDES:
        data = sides[side]
        raw[side] = [data.values[c[side]] for c in rule["inputs"]] if data.values is not None else []
        result[side] = dict(
            hit=data.hits.get(key),
            state=state(data, rule[side]),
            values=[v if len(v) <= 240 else v[:238] + " …" for v in raw[side]],
        )
    both = all(result[s]["hit"] for s in SIDES)
    return dict(id=key, same=both and raw["left"] == raw["right"], **result)


def issue(db, pair, side, rule, count):
    row = getattr(pair, side)
    ticket = db.execute(
        """SELECT h.ticket FROM quality_hits h JOIN cases c ON c.id=h.ticket
                    WHERE h.run=? AND h.rule=? AND c.project=? AND h.amount>0""",
        (row["id"], rule, pair.project),
    ).fetchone()
    if not ticket:
        raise ValueError("质量问题与送测记录不符，请核实原测试")
    return dict(id=ticket["ticket"], reason=LABEL[side] + "质量 · " + rule, count=count)


def attach(service, db, project, meta, items, links, pin, verify):
    if (
        not meta.get("wire")
        or meta["view"] != "results"
        or not isinstance(pin, dict)
        or set(pin) != {"id", "peer", "token"}
    ):
        raise ValueError("请从原报文双侧命中核对进入调查")
    pair = quality_twins.pair_of(db, project, pin)
    if meta["id"] != pair.batch["id"] or pair.report["token"] != pin["token"]:
        raise ValueError("质量测试与报文批次或底稿摘要不一致")
    tally = Counter()
    matched = set()
    n = 0
    with readers(service, pair, verify) as evidence:
        for item in items:
            if not valid(item):
                raise ValueError("先核实业务键和币种，双侧调查只接受一一配对的原报文记录")
            sides = positions(pair, evidence, item)
            hits = sides["left"].hits.keys() | sides["right"].hits.keys()
            records = []
            fields = []
            for rule in pair.rules:
                key = rule["id"]
                if key not in hits:
                    continue
                n += 1
                if n > MAX_FINDINGS:
                    raise ValueError("原业务键的同口径命中超过 1200 项，请拆分调查")
                records.append(finding(rule, sides))
                fields.append(rule["left"]["field"])
                matched.add(key)
                for side in SIDES:
                    if key in sides[side].hits:
                        tally[side, key] += 1
                        item["links"].append(LABEL[side] + "质量 · " + key)
            if not records:
                raise ValueError("该业务键没有同口径质量命中，不能作为本次调查依据")
            item["quality"] = records
            item["qualityFields"] = list(dict.fromkeys(fields))
    links.extend(issue(db, pair, s, k, v) for (s, k), v in sorted(tally.items()))
    meta["quality"] = dict(
        pin=dict(id=pair.left["id"], peer=pair.right["id"], token=pair.report["token"]),
        rules=[r for r in pair.rules if r["id"] in matched],
        left=pair.report["left"],
        right=pair.report["right"],
        scope=pair.report["scope"],
        book=pair.report["book"],
        total=n,
        consistent=sum(not x["flag"] for x in items),
    )
    if len(standard_spec.dump([meta, items]).encode()) > 6_000_000:
        raise ValueError("双侧取证材料超过 6 MB，请拆分业务键")


def assess(facts, math, causes, route, missing, alerts):
    info = facts["run"]["quality"]
    alerts.append(
        f"同口径质量命中 {info['total']} 项，其中 {info['consistent']} 个业务键原报文一致。核实规则适用性和独立应报依据。"
    )
    if route == "历史更正回执" and any(f["left"]["hit"] for item in facts["items"] for f in item["quality"]):
        missing.append("本次报文也有质量命中，仅凭历史回执不能验证本次整改")
    amount = facts["run"]["value"]["left"]
    if (
        amount
        and set(causes) & {"历史报送差错", "系统加工逻辑", "手工台账缺口", "源数据质量"}
        and any(
            amount in item["qualityFields"] and not item.get("amountBlocked") and not value["balanced"]
            for item, value in zip(facts["items"], math["items"], strict=True)
        )
    ):
        missing.append("主金额命中质量规则，即使差额为零也需填写独立复算和依据")


# A new comparison alone does not re-run the rule. Resolve actual test results for both sides.
def latest(db, project, run, info, side):
    prior = quality_twins.basis(db, project, info[side]["id"])[1]
    rules = {r["id"]: r[side] for r in info["rules"]}
    for row in db.execute(
        """
       SELECT state,id,config,summary FROM quality_runs WHERE project=? AND
       json_extract(config,'$.wire.run')=? AND json_extract(config,'$.wire.side')=?
       ORDER BY created DESC,rowid DESC""",
        (project, run["id"], side),
    ):
        cfg = json.loads(row["config"])
        if cfg.get("book") != prior.get("book") or cfg["demo"] != prior["demo"]:
            continue
        plan = cfg["plan"]
        if any(plan.get(k) != prior["plan"].get(k) for k in ("kind", "scope", "population")):
            continue
        now = {r["id"]: r for r in plan["rules"]}
        if any(now.get(k) != expected for k, expected in rules.items()):
            continue
        if row["state"] != "ready":
            return None, LABEL[side] + "同口径质量测试未完成"
        if conditions.legacy(plan, json.loads(row["summary"])):
            return None, LABEL[side] + "缺少条件覆盖，请重新测试"
        return row["id"], ""
    return None, "缺少" + LABEL[side] + "同口径质量测试"


def retest(service, db, project, facts, run, entries, verify):
    info = facts["run"]["quality"]
    left, a = latest(db, project, run, info, "left")
    right, b = latest(db, project, run, info, "right")
    result = dict(left=left, right=right, holds=[s for s in (a, b) if s], token="")
    if not (left and right):
        for entry in entries:
            if entry["state"] == "未再检出":
                entry["state"] = "待补质量复测"
        return result
    pair = quality_twins.pair_of(db, project, dict(id=left, peer=right))
    if pair.batch["id"] != run["id"]:
        raise ValueError("质量测试未引用所选复测批次")
    rules = {r["id"]: r for r in pair.rules}
    if any(rules.get(r["id"]) != r for r in info["rules"]):
        raise ValueError("原调查命中的质量规则未按原口径覆盖")
    result["token"] = pair.report["token"]
    with readers(service, pair, verify) as evidence:
        for record, entry in zip(facts["items"], entries, strict=True):
            # A removed or duplicated row never qualifies as a successful check.
            if entry["lc"] != 1 or entry["rc"] != 1:
                continue
            located = positions(pair, evidence, entry)
            checks = [
                dict(id=r["id"], **{s: state(located[s], rules[r["id"]][s]) for s in SIDES})
                for r in record["quality"]
            ]
            entry["qualityChecks"] = checks
            if entry["state"] == "未再检出":
                states = {r[s] for r in checks for s in SIDES}
                if FAILED in states:
                    entry["state"] = "仍有质量命中"
                elif states != {CLEAN}:
                    entry["state"] = "质量未全检"
    return result


def assigned(db, project, run, items):
    """Only a small visible page of key references is needed to show linked investigations."""
    if not items:
        return
    tokens = {r["k"]: standard_spec.digest([project, run, "results", r["k"]])[:18].upper() for r in items}
    marks = ",".join("?" for _ in tokens)
    active = {
        r["token"]: dict(id=r["id"], state=r["state"], title=r["title"])
        for r in db.execute(
            f"""
        SELECT i.token,d.id,d.state,d.title FROM delta_items i JOIN delta_reports d ON d.id=i.report
         WHERE d.project=? AND i.run=? AND d.state<>'已作废' AND i.token IN ({marks})
    """,
            (project, run, *tokens.values()),
        )
    }
    for r in items:
        if earlier := active.get(tokens[r["k"]]):
            r["study"] = earlier


def aggregate(facts):
    """Fixed categories only. Do not place raw names, rule IDs, explanations or any values in a prompt."""
    counts = Counter()
    for item in facts["items"]:
        for hit in item["quality"]:
            a, b = hit["left"], hit["right"]
            if a["hit"] and b["hit"]:
                key = "双方同值" if hit["same"] else "双方异值"
            elif a["hit"]:
                key = "仅本次" if b["state"] == CLEAN else "基准未检"
            else:
                key = "仅基准" if a["state"] == CLEAN else "本次未检"
            counts[key] += 1
    return dict(counts)


def suggest(facts, add):
    c = Counter(aggregate(facts))
    both = c["双方同值"] + c["双方异值"]
    if both:
        add(
            ["统计口径差异", "源数据质量"],
            f"{both} 项双方命中，同值 {c['双方同值']} 项。先核查规则适用范围、码值表版本和共同来源，再取得独立应报值",
        )
    if c["仅本次"]:
        add(
            ["系统加工逻辑", "源数据质量"],
            f"{c['仅本次']} 项仅本次命中，基准已检查。按原业务键对照抽取、取数条件和加工后样本",
        )
    if c["仅基准"]:
        if facts["run"]["scheme"] == "历史报送":
            add(
                ["历史报送差错", "日期或版本差异"],
                f"{c['仅基准']} 项仅历史命中。先查当时生效的规则、原报送文件和接收回执",
            )
        else:
            add(
                ["统计口径差异", "日期或版本差异"],
                f"{c['仅基准']} 项仅基准命中。先核实基准时点、制度和适用条件",
            )
    if missing := c["基准未检"] + c["本次未检"]:
        add(
            ["统计口径差异", "身份与维度映射"],
            f"{missing} 项一侧没有实际检查，先核对范围、条件、例外和空值处理，再比较结论",
        )
