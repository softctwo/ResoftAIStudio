"""Post-scoring interview sheets. Never infer a new rule from reference frequencies."""

from collections import defaultdict
import re

from server.agent_scoring import signature


def outcome(rows, guesses):
    """One master rule cannot explain distinct values, kinds or physical references."""
    if not all(x["score"] for x in rows):
        return "尚缺依据", "待核"
    expected = sorted(signature(x["ref"]) for x in rows)
    actual = sorted(signature(p) for p in guesses)
    if len({r[1] for r in expected}) > 1:
        label = "取法不同"
    elif len({r[0] for r in expected}) > 1:
        label = "来源不同"
    elif len(set(expected)) > 1:
        label = "参数不同"
    else:
        label = "取法相同"
    return label, "一致" if expected == actual else "不符"


def notation(rule, reference=False):
    if reference and not rule["present"]:
        return "原行空白"
    name = rule.get("kind") or "取法未定"
    if reference and rule["status"] != "明确":
        name = rule["status"]
    details = [".".join(r) for r in rule["refs"]]
    if rule.get("value"):
        details.append(rule["value"])
    return "\n".join([name, *details])


def multi_row(rows):
    result = []
    for r in rows:
        ref = r["ref"]
        link = f"原行 {ref['line']} · " if ref["line"] else ""
        result.append(link + notation(ref, reference=True))
        if not r["branch"]:
            result.append("未覆盖分支")
        else:
            state = (
                "待核"
                if not r["score"]
                else "一致"
                if r["exact"]
                else "不符"
                if r["pred"]["kind"]
                else "未答"
            )
            result.append(f"分支 {r['branch']} · {state}\n" + notation(r["pred"]))
    return result


def matrix(gold, items, predictions, codes, parts):
    selected = [k for k in codes if items[k]["group"] == "multi"]
    if not selected:
        return
    width = max(len(gold[k]["groups"]) for k in selected)
    slots = " ".join(f"原场景{i} 对应初稿{i}" for i in range(1, width + 1))
    rows = []
    for k in selected:
        target = gold[k]
        item = items[k]
        count = 0
        by_field = defaultdict(list)
        for r in item["audit"]:
            by_field[r["fid"]].append(r)
        for fid, field in target["fields"].items():
            evidence = sorted(by_field[fid], key=lambda r: r["group"])
            guesses = (b["rows"][fid] for b in predictions[k]["branches"])
            label, state = outcome(evidence, guesses)
            count += state == "一致"
            rows.append(
                [
                    parts[item["split"]],
                    target["title"],
                    target["table"],
                    field["name"],
                    field["field"],
                    label,
                    state,
                    item["stats"]["extra"],
                    *multi_row(evidence),
                    *([""] * (2 * (width - len(evidence)))),
                    "",
                    "",
                    "",
                    k,
                    fid,
                ]
            )
        if count != item["stats"].get("whole_hit", 0):
            raise ValueError("多场景矩阵与整组计数不一致")
    yield (
        "多场景矩阵",
        "样本 目标表 物理表 中文名 目标字段 跨路差异 整组对照 多出分支 "
        + slots
        + " 复核结论 责任人 依据及例外 目标表标识 字段标识",
        rows,
        [14, 27, 22, 23, 23, 15, 13, 13] + [37, 37] * width + [22, 15, 36, 22, 22],
        "C2",
    )


def interview_topic(name, kind):
    if kind == "置空":
        return "报送业务", "核实不适用范围、依据和生效期，区分空值、空串、占位码和未采集。"
    if re.search("来源|系统|渠道", name):
        return "数据平台与业务", "核对来源码、补录来源、系统迁移和多路同时命中时的优先级。"
    if re.search("机构|部门|网点", name):
        return "报送与组织管理", "区分报送主体与经办单位，确认层级、并表范围、撤并及历史重跑规则。"
    return "报送业务", "确认码值依据、适用机构、产品、有效期、例外和参数维护责任人。"


def interviews(gold, items, codes):
    by_key = defaultdict(list)
    kinds = defaultdict(set)
    for k in codes:
        target = gold[k]
        for row in items[k]["audit"]:
            if not row["score"]:
                continue
            fid = row["fid"]
            field = target["fields"][fid]
            name, key = field["name"].strip(), field["field"].strip()
            # Incomplete target definitions do not justify a cross-table grouping.
            identity = (name, key, () if name and key else (k, fid))
            kind = row["ref"]["kind"]
            kinds[identity].add(kind)
            if kind in ("置空", "常量"):
                by_key[identity, kind].append((k, row))
    if not by_key:
        return

    def held(rows):
        return sum(items[k]["split"] == "holdout" for k, _ in rows)

    topics = []
    cases = []
    ranked = sorted(by_key.items(), key=lambda kv: (-held(kv[1]), -len(kv[1]), kv[0]))
    for n, ((identity, kind), samples) in enumerate(ranked, 1):
        name, key, _ = identity
        code = f"Q-{n:03d}"
        nvalues = len({x["ref"]["value"] for _, x in samples}) if kind == "常量" else 0
        different = "、".join(sorted(kinds[identity] - {kind}))
        who, ask = interview_topic(name, kind)
        if nvalues > 1:
            ask = f"已有 {nvalues} 种常量，核实分组条件。" + ask
        if different:
            ask += " 其他取法单独确认适用范围。"
        topics.append(
            [
                code,
                name,
                key,
                kind,
                held(samples),
                len(samples),
                len({k for k, _ in samples}),
                nvalues or "—",
                different,
                who,
                ask,
                "",
                "",
                "",
            ]
        )
        for k, row in samples:
            ref = row["ref"]
            cases.append(
                [
                    code,
                    "留出" if items[k]["split"] == "holdout" else "开发",
                    gold[k]["title"],
                    row["group"],
                    name,
                    key,
                    kind,
                    ref["value"],
                    notation(row["pred"]) if row["branch"] else "未覆盖分支",
                    ref["sheet"],
                    ref["line"] or "",
                    "",
                    "",
                    "",
                    "",
                    k,
                    row["fid"],
                ]
            )
    yield (
        "口径访谈",
        "编号 中文名 目标字段 原取法 留出项 合计项 目标表数 常量种数 其他取法 建议岗位 访谈要点 负责人 依据 访谈结论",
        topics,
        [12, 24, 22, 13, 12, 12, 12, 12, 17, 18, 55, 15, 34, 36],
        "C2",
    )
    yield (
        "口径适用明细",
        "编号 样本 目标表 原场景 中文名 目标字段 原取法 原参数 初稿建议 原页签 原行号 适用期与范围 依据及例外 责任人 复核结论 目标表标识 字段标识",
        cases,
        [12, 13, 25, 10, 23, 22, 14, 20, 38, 25, 11, 32, 38, 15, 23, 22, 22],
        "C2",
    )


def review_sheets(gold, items, predictions, parts):
    codes = sorted(items, key=lambda k: (items[k]["split"] != "holdout", gold[k]["title"], k))
    yield from matrix(gold, items, predictions, codes, parts)
    yield from interviews(gold, items, codes)
