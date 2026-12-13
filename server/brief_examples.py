"""Find existing work worth consulting for a blank field. A reference never becomes an answer."""

from collections import Counter, defaultdict
from itertools import islice

SINGLE = "同定义单一取法"
MULTI = "同定义多种取法"
DIFFERENT = "目标定义有别"
INCOMPLETE = "目标定义待补"
QUESTIONS = {
    SINGLE: "请用一笔正常和一笔例外交易，独立说明本场应采用的来源、适用范围与预期结果。",
    MULTI: "请指出业务分支的区分条件。各举一笔会命中和不会命中的记录，说明取值顺序和独立预期。",
    DIFFERENT: "先核实目标类型、精度、主键、必填及值域，说明适用边界和不能沿用既有口径的情形。",
    INCOMPLETE: "请先给出本场产品接口的字段定义、是否主键和必填约束，再核对取数与例外。",
}


def definition(row):
    return tuple(row[k] for k in ("dtype", "key", "required", "domain"))


def complete(key):
    return bool(key[0]) and key[1] in ("Y", "N") and key[2] in ("Y", "N", "C")


def guidance(state, row, candidates):
    question = QUESTIONS[state]
    if any(row["source"]):
        question += "请核实本场已有来源，说明仍缺少哪一步加工。"
    if "关联" in candidates:
        question += "请说明关联键、重复匹配与无匹配如何处理。"
    if "默认" in candidates:
        question += "请分别说明空值、未命中和无效值是否允许兜底。"
    if "字典" in candidates:
        question += "请按当期码表说明未知码的处理和复核依据。"
    return question


def annotate(data):
    # Linear even for a common field occurring in thousands of scenes. Do not create a pair matrix.
    total = Counter()
    for tid, items in data.fields.items():
        topic = data.topics[tid]
        waiting = [r for r in items if not r["rule"]]
        if not waiting:
            continue
        total["blank"] += len(waiting)
        examples = [r for r in items if r["rule"]]
        if not examples:
            continue
        variants = {}
        sample_ids = defaultdict(dict)
        options = defaultdict(set)
        for item in examples:
            key = definition(item)
            variant = (key, tuple(item["source"]), item["_config"])
            number = variants.setdefault(variant, len(variants) + 1)
            example = f"R{number:02d}"
            sample_ids[key][example] = True
            options[key].update(
                flag
                for flag, has in [
                    ("关联", any(item["link"])),
                    ("默认", item["defaulted"]),
                    ("字典", item["domainRef"]),
                ]
                if has
            )
            item["exampleId"] = example
        kinds = Counter()
        for row in waiting:
            key = definition(row)
            exact = sample_ids.get(key, {}) if complete(key) else {}
            state = (
                INCOMPLETE
                if not complete(key)
                else DIFFERENT
                if not exact
                else SINGLE
                if len(exact) == 1
                else MULTI
            )
            row["consult"] = dict(
                state=state,
                variants=len(exact),
                examples=list(islice(exact, 4)),
                question=guidance(state, row, options[key] if exact else ()),
            )
            kinds[state] += 1
            total[state] += 1
        topic["consult"] = dict(
            pending=len(waiting),
            examples=len(examples),
            variants=len(variants),
            states=dict(kinds),
            byScene={row["scene"]: row["consult"]["state"] for row in waiting},
        )
        total["topics"] += 1
        total["pending"] += len(waiting)
    data.stats["consult"] = dict(
        blank=total["blank"],
        topics=total["topics"],
        pending=total["pending"],
        states={name: total[name] for name in QUESTIONS},
    )
